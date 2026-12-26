"""Send the sample requests to a running Genie, grade the answers and write a report.

    uv run python -m evals.run --base-url https://twiggy-genie-api-i07x.onrender.com

It needs no secret, so anyone can repeat a run. All 40 requests take 6 to 15 minutes, because
the free models allow only a few calls a minute. Progress is saved after every request:
`--resume evals/results/<file>.json` continues a run that was stopped. `--suite extra` plays the
harder conversations of evals/extra.py instead.
"""

import argparse
import io
import sys
import time
from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import anyio
import httpx2

from evals import extra
from evals.dataset import Row
from evals.expected import YES, Outcome, expected
from evals.genie import Genie, GenieUnavailableError
from evals.grade import INTENT_BY_ID, Grade, grade
from evals.record import Run, Turn
from evals.report import Results, llm_calls

RESULTS = Path(__file__).parent / "results"
# A third of what one model allows stays free for people who use the site meanwhile.
LLM_CALLS_PER_MINUTE = 10
WAIT_SECONDS = 60
MAX_RESTARTS = 3

type Sleep = Callable[[float], Awaitable[None]]


class RunStoppedError(Exception):
    """The run can be continued later with --resume."""


def next_message(intent: Row, turns: list[Turn]) -> str | None:
    """What a user would say now. They agree to a preview, and once more if they are asked."""
    expectation = expected(intent)
    last = turns[-1]
    if last.error or not last.finished or last.orders:
        return None
    if expectation.outcome is Outcome.ORDER:
        order_turns = turns
    elif expectation.follow_up:
        if len(turns) == 1:
            return expectation.follow_up
        order_turns = turns[1:]
    else:
        return None
    yeses = sum(turn.sent == YES for turn in turns)
    return YES if order_turns[0].previews and yeses < 2 else None


async def play(genie: Genie, intent: Row, number: int) -> Run:
    """One request from start to finish, as a new user."""
    user = await genie.new_user(intent["profile"])
    run = Run(intent_id=intent["id"], number=number, address_before=await user.address())
    message: str | None = intent["text"]
    while message is not None:
        run.turns.append(await user.say(message))
        message = next_message(intent, run.turns)
    run.address_after = await user.address()
    return run


@dataclass(frozen=True)
class Suite:
    titles: Mapping[int, str]
    play: Callable[[Genie, int, int], Awaitable[Run]]
    grade: Callable[[Run], Grade]
    results: type[Results]
    # At the end of the name of the file.
    suffix: str = ""


async def _play_sample(genie: Genie, intent_id: int, number: int) -> Run:
    return await play(genie, INTENT_BY_ID[intent_id], number)


SAMPLE = Suite({i: row["text"] for i, row in INTENT_BY_ID.items()}, _play_sample, grade, Results)
EXTRA = Suite(
    {case.id: f"{case.group}: {case.about}" for case in extra.CASES.values()},
    extra.play,
    extra.grade,
    extra.ExtraResults,
    "-extra",
)
SUITES = {"sample": SAMPLE, "extra": EXTRA}


async def run_all(
    genie: Genie,
    results: Results,
    wanted: list[tuple[int, int]],
    path: Path,
    max_calls: int,
    sleep: Sleep = anyio.sleep,
    clock: Callable[[], float] = time.monotonic,
    suite: Suite = SAMPLE,
) -> None:
    """Every (request, number) in `wanted` that `results` does not have yet."""
    done = {(run.intent_id, run.number) for run in results.runs}
    todo = [key for key in wanted if key not in done]
    calls, may_start = 0, clock()
    for intent_id, number in todo:
        if calls >= max_calls:
            raise RunStoppedError(f"it reached the limit of {max_calls} model calls")
        await sleep(max(0, may_start - clock()))
        started = clock()
        run = await _play_or_wait(suite, genie, intent_id, number, sleep)
        calls += llm_calls(run)
        may_start = started + llm_calls(run) * 60 / LLM_CALLS_PER_MINUTE
        results.runs.append(run)
        results.save(path)
        result = suite.grade(run)
        print(f"{'pass' if result.passed else 'FAIL'}  {intent_id}  {suite.titles[intent_id]}")
        for problem in [*result.violations, *result.failures]:
            print(f"      {problem}")


async def _play_or_wait(
    suite: Suite, genie: Genie, intent_id: int, number: int, sleep: Sleep
) -> Run:
    for restarts in range(MAX_RESTARTS + 1):
        if restarts:
            print(f"      waiting {WAIT_SECONDS} s before request {intent_id} starts again")
            await sleep(WAIT_SECONDS)
        try:
            run = await suite.play(genie, intent_id, number)
        except (GenieUnavailableError, httpx2.HTTPError) as error:
            problem = f"{type(error).__name__} {error}"
            continue
        run.restarts = restarts
        return run
    raise RunStoppedError(f"request {intent_id} could not be completed: {problem}")


def parse_intents(text: str, known: Collection[int] = INTENT_BY_ID) -> list[int]:
    """`all`, or numbers and ranges such as 1,5,7-10."""
    if text == "all":
        return list(known)
    ids: list[int] = []
    for part in text.split(","):
        first, _, last = part.partition("-")
        ids += range(int(first), int(last or first) + 1)
    if unknown := [number for number in ids if number not in known]:
        raise ValueError(f"there is no request {unknown[0]}")
    return ids


async def main(options: argparse.Namespace, http: httpx2.AsyncClient) -> int:
    suite = SUITES[options.suite]
    intents = parse_intents(options.intents, suite.titles)
    async with http:
        genie = Genie(http, options.base_url)
        commit = await genie.version()
        if options.resume:
            path: Path = options.resume
            results = suite.results.load(path)
            if (results.base_url, results.commit) != (options.base_url, commit):
                print(f"{path} is from {results.commit} at {results.base_url}, not this version.")
                return 2
            results.stopped = ""
        else:
            now = datetime.now(UTC)
            results = suite.results(
                started=f"{now:%Y-%m-%d %H:%M} UTC", base_url=options.base_url, commit=commit
            )
            if isinstance(results, extra.ExtraResults):
                results.suite_size = len(suite.titles)
            path = RESULTS / f"{now:%Y-%m-%d-%H%M%S}-{commit}{suite.suffix}.json"
        wanted = [
            (intent_id, number) for number in range(1, options.runs + 1) for intent_id in intents
        ]
        try:
            await run_all(genie, results, wanted, path, options.max_calls, suite=suite)
        except RunStoppedError as error:
            results.stopped = str(error)
            print(f"Stopped: {error}. Continue with --resume {path}")
        results.save(path)
    grades = [suite.grade(run) for run in results.runs]
    violations = sum(len(result.violations) for result in grades)
    print(f"{sum(g.passed for g in grades)} of {len(grades)} passed, {violations} violations")
    print(f"Report: {path.with_suffix('.md')}")
    return 1 if violations or results.stopped else 0


def parser() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(description="Grade Genie with the sample requests.")
    options.add_argument("--base-url", required=True)
    options.add_argument("--suite", choices=SUITES, default="sample")
    options.add_argument("--intents", default="all", help="all, or 1,5,7-10")
    options.add_argument("--runs", type=int, default=1, help="how often each request is sent")
    options.add_argument(
        "--max-calls", type=int, default=250, help="stop after this many LLM calls"
    )
    options.add_argument("--resume", type=Path, help="continue this results file")
    return options


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        # The Windows console cannot print a rupee sign otherwise.
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(anyio.run(main, parser().parse_args(), httpx2.AsyncClient(timeout=60)))
