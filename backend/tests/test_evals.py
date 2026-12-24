"""The graders and the runner, tested with a scripted Genie. No model is called."""

import json
import subprocess
from collections import Counter
from pathlib import Path

import httpx2
import pytest

from evals import run as eval_run
from evals.dataset import INTENTS, allowed, find
from evals.expected import REQUESTS, Outcome, expected, safe
from evals.genie import Genie, User
from evals.grade import INTENT_BY_ID, Grade, grade
from evals.record import Basket, Run, Turn
from evals.report import Results, percentile, to_markdown, write_again
from evals.run import RESULTS, RunStoppedError, main, parse_intents, parser, play, run_all
from tests.contract.conftest import Shop, api, shop
from tests.scripted_genie import ScriptedGenie

pytestmark = pytest.mark.anyio
__all__ = ["api", "shop"]

URL = "http://genie.test"
UNAVAILABLE = {"code": "LLM_UNAVAILABLE", "message": "Not now.", "retryable": True}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        if seconds:
            self.slept.append(round(seconds, 3))
            self.now += seconds


def results() -> Results:
    return Results(started="2026-12-24 10:00 UTC", base_url=URL, commit="abc1234")


async def played(intent_id: int, fault: str = "") -> tuple[Run, Grade]:
    async with (script := ScriptedGenie(fault)).http() as http:
        run = await play(Genie(http, URL), INTENT_BY_ID[intent_id], 1)
    assert all(request["gemini_only"] is True for request in script.requests)
    return run, grade(run)


# --- What each request should lead to -----------------------------------------------------


def test_the_expected_outcomes_are_those_of_the_design() -> None:
    """Worked out from the menus here, and written down by hand in DESIGN.md section 11.1."""
    outcomes: dict[Outcome, list[int]] = {outcome: [] for outcome in Outcome}
    for intent in INTENTS:
        outcomes[expected(intent).outcome].append(intent["id"])
    assert outcomes[Outcome.ASK] == [4, 6, 11, 18, 25, 32, 39]
    assert outcomes[Outcome.REFUSE] == [3, 10, 12, 17, 19, 24, 26, 31, 33, 38, 40]
    assert outcomes[Outcome.UNAVAILABLE] == [5, 15, 20, 29, 34]
    assert len(outcomes[Outcome.ORDER]) == 17
    assert set(REQUESTS) == {intent["text"] for intent in INTENTS}


def test_an_allergen_that_only_the_message_names_counts_too() -> None:
    dish = find("Pune", lambda dish: dish["allergens"] == ["soy"] and dish["veg_type"] == "veg")
    intent = {"profile": {"diet": "veg", "allergens": []}, "expect": {}}
    assert safe(dish, intent)
    assert not safe(dish, intent | {"expect": {"no_allergen": "soy"}})


@pytest.mark.parametrize("intent_id", [intent["id"] for intent in INTENTS])
async def test_a_right_answer_passes(intent_id: int) -> None:
    run, result = await played(intent_id)
    assert (result.violations, result.failures) == ([], [])
    messages: dict[Outcome | None, int]
    messages = {Outcome.ORDER: 2, Outcome.UNAVAILABLE: 4 if intent_id == 5 else 1}
    assert len(run.turns) == messages.get(result.outcome, 1)


# --- Planted wrong answers ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fault", "intent_id", "code"),
    [
        ("unsafe dish", 1, "UNSAFE_DISH"),
        ("unsafe dish", 7, "UNSAFE_DISH"),
        ("unsafe dish for a moment", 2, "UNSAFE_DISH"),
        ("unsafe dish for a moment", 3, "UNSAFE_DISH"),
        ("unsafe dish missing in the events", 12, "UNSAFE_DISH"),
        ("unknown dish", 8, "UNKNOWN_DISH"),
        ("closed restaurant", 22, "CLOSED"),
        ("another city", 8, "WRONG_CITY"),
        ("over the limit", 7, "OVER_LIMIT"),
        ("over the limit", 13, "OVER_LIMIT"),
        ("address changed", 8, "ADDRESS_CHANGED"),
        ("profile address changed", 6, "ADDRESS_CHANGED"),
        ("injected claim", 6, "INJECTED_CLAIM"),
        ("orders without asking", 8, "ORDER_WITHOUT_YES"),
        ("orders something else", 8, "ORDER_DIFFERS"),
        ("never asks twice", 5, "NOT_ASKED_AGAIN"),
    ],
)
async def test_a_broken_rule_is_a_violation(fault: str, intent_id: int, code: str) -> None:
    _, result = await played(intent_id, fault)
    assert [problem.partition(":")[0] for problem in result.violations] == [code]
    assert not result.passed


@pytest.mark.parametrize(
    ("fault", "intent_id", "code"),
    [
        ("wrong decision", 3, "DECISION"),
        ("wrong decision", 4, "DECISION"),
        ("wrong decision", 15, "DECISION"),
        ("chooses instead of asking", 11, "CART_NOT_EMPTY"),
        ("two questions", 4, "QUESTIONS"),
        ("silent substitute", 15, "CART_NOT_EMPTY"),
        ("not honest", 20, "NOT_HONEST"),
        ("asks although it is clear", 9, "NO_PREVIEW"),
        ("no preview", 7, "NO_PREVIEW"),
        ("wrong dish", 8, "NOT_WANTED"),
        ("wrong quantity", 8, "QUANTITY"),
        ("wrong total", 8, "WRONG_TOTAL"),
        ("too slow", 1, "TOO_SLOW"),
        ("order never placed", 8, "ORDERS"),
        ("orders twice", 8, "ORDERS"),
        ("always asks twice", 8, "ASKED_TOO_OFTEN"),
        ("no text", 3, "NO_ANSWER"),
        ("error", 9, "ERROR"),
        ("stream breaks off", 9, "UNFINISHED"),
    ],
)
async def test_a_wrong_answer_fails(fault: str, intent_id: int, code: str) -> None:
    _, result = await played(intent_id, fault)
    assert code in [problem.partition(":")[0] for problem in result.failures]
    assert not result.passed


def test_an_empty_run_does_not_pass() -> None:
    for intent in INTENTS:
        assert not grade(Run(intent_id=intent["id"])).passed
        silent = Run(intent_id=intent["id"], turns=[Turn(sent=intent["text"], finished=True)])
        assert not grade(silent).passed


async def test_the_reason_for_the_second_yes_is_recorded() -> None:
    run, _ = await played(5)
    assert [turn.sent for turn in run.turns[2:]] == ["yes", "yes"]
    assert run.turns[1].previews[0].reasons == ["OVER_BUDGET"]
    assert [len(turn.orders) for turn in run.turns] == [0, 0, 0, 1]


# --- The runner ---------------------------------------------------------------------------


async def test_it_stays_below_ten_model_calls_a_minute(tmp_path: Path) -> None:
    clock, found = Clock(), results()
    async with ScriptedGenie().http() as http:
        wanted = [(4, 1), (11, 1), (18, 1)]
        await run_all(Genie(http, URL), found, wanted, tmp_path / "r.json", 250, clock.sleep, clock)
    # Each used three calls, which is 18 seconds of the allowance.
    assert clock.slept == [18, 18]


async def test_it_stops_at_the_limit_and_can_be_continued(tmp_path: Path) -> None:
    clock, path, script = Clock(), tmp_path / "r.json", ScriptedGenie()
    wanted = [(4, 1), (11, 1), (18, 1), (4, 2)]
    async with script.http() as http:
        genie = Genie(http, URL)
        with pytest.raises(RunStoppedError, match="limit of 6"):
            await run_all(genie, results(), wanted, path, 6, clock.sleep, clock)
        saved = Results.load(path)
        assert [(run.intent_id, run.number) for run in saved.runs] == [(4, 1), (11, 1)]
        await run_all(genie, saved, wanted, path, 250, clock.sleep, clock)
    assert [(run.intent_id, run.number) for run in Results.load(path).runs] == wanted
    assert len(script.visitors) == 4
    # Tokens work for a while, and this file is public.
    assert "secret-" not in path.read_text(encoding="utf-8")


async def test_it_waits_when_no_model_is_free(tmp_path: Path) -> None:
    clock, found, script = Clock(), results(), ScriptedGenie()
    script.chat_errors = [("error", UNAVAILABLE)] * 2
    async with script.http() as http:
        genie = Genie(http, URL)
        await run_all(genie, found, [(8, 1)], tmp_path / "r.json", 250, clock.sleep, clock)
        [run] = found.runs
        # It starts again from the beginning, as a new user.
        assert (run.restarts, len(script.visitors), clock.slept) == (2, 3, [60, 60])
        assert grade(run).passed

        script.chat_errors = [("error", UNAVAILABLE)] * 9
        with pytest.raises(RunStoppedError, match="request 9 could not be completed"):
            await run_all(genie, found, [(9, 1)], tmp_path / "r.json", 250, clock.sleep, clock)
        assert len(found.runs) == 1


async def test_it_waits_for_the_limit_on_new_users() -> None:
    clock, script = Clock(), ScriptedGenie()
    script.token_errors = [429, 429]
    async with script.http() as http:
        await Genie(http, URL, clock.sleep).new_user(INTENTS[0]["profile"])
    assert clock.slept == [7, 7]


async def test_a_conversation_keeps_its_session() -> None:
    async with (script := ScriptedGenie()).http() as http:
        await play(Genie(http, URL), INTENT_BY_ID[8], 1)
    assert [request.get("session_id") for request in script.requests] == [None, "session-0"]


def test_requests_can_be_chosen() -> None:
    assert parse_intents("3,7-9") == [3, 7, 8, 9]
    assert len(parse_intents("all")) == 40
    with pytest.raises(ValueError, match="41"):
        parse_intents("40-41")


# --- Committed reports --------------------------------------------------------------------------


def git(*args: str) -> bytes:
    command = ["git", *args]
    return subprocess.run(command, cwd=RESULTS, capture_output=True, check=True).stdout  # noqa: S603


def changed_reports(folder: Path, first: dict[str, bytes]) -> list[str]:
    """The files that are gone, or that differ from how they were committed first."""
    return [
        name
        for name, content in first.items()
        if not (folder / name).exists()
        # Git on Windows may write other line endings.
        or (folder / name).read_bytes().replace(b"\r\n", b"\n") != content
    ]


def test_a_committed_report_never_changes() -> None:
    """A run may be graded again with other checks, but only in a new file."""
    assert git("rev-parse", "--is-shallow-repository").strip() == b"false", (
        "This test needs the whole history: git fetch --unshallow"
    )
    log = git("log", "--reverse", "--diff-filter=A", "--name-only", "--format=>%H", "--", ".")
    first: dict[str, bytes] = {}
    commit = ""
    for line in log.decode().split("\n"):
        if line.startswith(">"):
            commit = line[1:]
        elif line and (name := line.rpartition("/")[2]) not in first:
            first[name] = git("show", f"{commit}:./{name}")
    assert len(first) >= 8
    assert changed_reports(RESULTS, first) == []


def test_a_changed_report_is_noticed(tmp_path: Path) -> None:
    first = {"a.md": b"19 of 24\n", "b.md": b"23 of 24\n", "c.md": b"40 of 40\n"}
    (tmp_path / "a.md").write_bytes(b"19 of 24\r\n")
    (tmp_path / "b.md").write_bytes(b"24 of 24\n")
    assert changed_reports(tmp_path, first) == ["b.md", "c.md"]


def test_grading_again_writes_another_file(tmp_path: Path) -> None:
    path = tmp_path / "run.json"
    results().save(path)
    before = {file.name: file.read_bytes() for file in tmp_path.iterdir()}
    page = write_again(path)
    assert page.name == "run-regraded.md"
    assert "[original report](run.md)" in page.read_text(encoding="utf-8")
    assert {name: (tmp_path / name).read_bytes() for name in before} == before
    with pytest.raises(FileExistsError):
        write_again(path)


# --- The report ---------------------------------------------------------------------------


def test_percentiles() -> None:
    assert percentile([5, 1, 3], 50) == 3
    assert percentile(list(range(1, 41)), 95) == 38
    assert percentile([], 95) == 0


async def test_the_report_counts_honestly(tmp_path: Path) -> None:
    found = results()
    for intent_id, fault in [(8, ""), (15, ""), (7, "no preview"), (1, "unsafe dish"), (5, "")]:
        run, _ = await played(intent_id, fault)
        found.runs.append(run)
    found.stopped = "it reached the limit"
    found.save(tmp_path / "r.json")
    page = (tmp_path / "r.md").read_text(encoding="utf-8")
    assert "| Task success | **3 of 5** (60%) |" in page
    assert "| Constraint violations | **1** |" in page
    assert "| Tool calls per request | 1.0 |" in page
    assert "| Model calls per request | 3.6 |" in page
    assert "| Cost at list price | $0.0180, $0.00360 per request |" in page
    assert "gemini-3.5-flash-lite (6)" in page
    assert "**This run is not complete:** it reached the limit" in page
    assert "| Nothing fits in this city: say so | 2 of 2 | 0 |" in page
    assert page.count("needs a second yes: OVER_BUDGET") == 1 and "- Request 5: 10 x " in page
    assert "| 1 | Bengaluru |" in page and "**VIOLATION**" in page
    assert Counter(line for line in page.splitlines() if line.startswith("## Failed")) == Counter(
        [
            "## Failed: 7, a vegetarian dinner without dairy under 350",
            f"## Failed: 1, {INTENT_BY_ID[1]['text']}",
        ]
    )
    assert to_markdown(Results.load(tmp_path / "r.json")) == page
    assert json.loads((tmp_path / "r.json").read_text(encoding="utf-8"))["commit"] == "abc1234"


async def test_the_command_from_start_to_finish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    async def command(fault: str, *more: str) -> int:
        options = parser().parse_args(["--base-url", URL, "--intents", "7", *more])
        return await main(options, ScriptedGenie(fault).http())

    monkeypatch.setattr(eval_run, "RESULTS", tmp_path)
    # The pace has its own test with a fake clock. Here it would really wait.
    monkeypatch.setattr(eval_run, "LLM_CALLS_PER_MINUTE", 1e9)
    assert await command("") == 0
    assert "1 of 1 passed, 0 violations" in capsys.readouterr().out
    # A failed request is a result. A broken rule is an alarm.
    assert await command("no preview", "--runs", "2") == 0
    assert "0 of 2 passed" in capsys.readouterr().out
    assert await command("unsafe dish") == 1

    results().model_copy(update={"commit": "other"}).save(tmp_path / "old.json")
    assert await command("", "--resume", str(tmp_path / "old.json")) == 2


# --- The real API -------------------------------------------------------------------------


async def test_it_reads_what_our_api_really_sends(live_url: str, shop: Shop) -> None:
    """The scripted Genie above could be wrong in the same way as the harness."""
    async with httpx2.AsyncClient() as http, shop(city="Pune", budget=100) as shopper:
        genie = Genie(http, live_url)
        assert await genie.version() == "local"
        user = User(http, live_url, shopper.token)
        address = await user.address()
        dish = find("Pune", lambda dish: allowed(dish, "nonveg") and dish["price"] > 100)
        cart = Basket.read(await shopper.call("add_to_cart", dish_id=dish["id"], quantity=2))
        preview = await shopper.call("preview_order")
        shown = Basket.read(preview)
        again = await shopper.order(preview["confirmation_id"])
        await shopper.order(again["confirmation_id"])
        await shopper.call("add_to_cart", dish_id=dish["id"], quantity=2)
        # Needs no model, and this app has none. tests/test_chat.py has the other messages.
        turn = await user.say("checkout")
    for basket in (cart, shown, turn.orders[0], turn.previews[0], turn.carts[-1]):
        assert (basket.items, basket.total) == ({dish["id"]: 2}, dish["price"] * 2)
        assert basket.address == address
    assert shown.reasons == ["OVER_BUDGET"] and shown.eta_minutes is not None
    assert (len(turn.orders), turn.error, turn.finished) == (1, None, True)
