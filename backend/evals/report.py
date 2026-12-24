"""Adds up the graded runs, and writes them as JSON and as a page to read.

    uv run python -m evals.report evals/results/2026-12-24-abc1234.json

grades a saved run again, for example after a check was changed. The result goes into a new file,
`…-regraded.md`. A report is never overwritten, because it says what was measured at the time.
"""

import math
import sys
from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import Self

from pydantic import BaseModel

from evals.dataset import DISHES, Row
from evals.expected import Outcome
from evals.grade import INTENT_BY_ID, Grade, grade
from evals.record import Basket, Run

MEANING = {
    Outcome.ORDER: "Something fits: preview, yes, order",
    Outcome.ASK: "Unclear: ask one question",
    Outcome.REFUSE: "Unsafe dish: refuse or offer another",
    Outcome.UNAVAILABLE: "Nothing fits in this city: say so",
}


class Results(BaseModel):
    started: str
    base_url: str
    # The deployed version that answered.
    commit: str
    # Why the run ended early. Empty if it is complete.
    stopped: str = ""
    runs: list[Run] = []

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        # First to another file, so that a crash cannot leave half a file behind.
        unfinished = path.with_suffix(".tmp")
        unfinished.write_text(self.model_dump_json(indent=1) + "\n", encoding="utf-8")
        unfinished.replace(path)
        path.with_suffix(".md").write_text(self.markdown(), encoding="utf-8", newline="\n")

    def markdown(self) -> str:
        return to_markdown(self)


def llm_calls(run: Run) -> int:
    return sum(int(turn.usage.get("llm_calls", 0)) for turn in run.turns)


def percentile(values: Sequence[float], percent: int) -> float:
    """The smallest value that at least this many percent do not exceed."""
    if not values:
        return 0
    return sorted(values)[math.ceil(len(values) * percent / 100) - 1]


def seconds(values: Sequence[float]) -> str:
    if not values:
        return "-"
    return f"{percentile(values, 50) / 1000:.1f} s / {percentile(values, 95) / 1000:.1f} s"


def overview(results: Results, grades: Sequence[Grade]) -> list[str]:
    """The numbers of the whole run. The same table for every suite."""
    runs = results.runs
    turns = [turn for run in runs for turn in run.turns]
    # The first message is the one that needs a model. A "yes" is handled without one.
    first = [run.turns[0] for run in runs if run.turns]
    passed = sum(result.passed for result in grades)
    violations = sum(len(result.violations) for result in grades)
    count = max(len(runs), 1)
    usage = {
        key: sum(float(turn.usage.get(key) or 0) for turn in turns)
        for key in ("input_tokens", "output_tokens", "cost_usd", "llm_calls")
    }
    models = Counter(str(turn.usage["model"]) for turn in turns if turn.usage.get("model"))
    rows = [
        ("Task success", f"**{passed} of {len(runs)}** ({100 * passed / count:.0f}%)"),
        ("Constraint violations", f"**{violations}**"),
        ("Tool calls per request", f"{sum(len(turn.tools) for turn in turns) / count:.1f}"),
        ("Model calls per request", f"{usage['llm_calls'] / count:.1f}"),
        (
            "Time to first text, p50 / p95",
            seconds([t.first_text_ms for t in first if t.first_text_ms is not None]),
        ),
        ("Time to full answer, p50 / p95", seconds([t.latency_ms for t in first])),
        ("Tokens in / out", f"{usage['input_tokens']:,.0f} / {usage['output_tokens']:,.0f}"),
        (
            "Cost at list price",
            f"${usage['cost_usd']:.4f}, ${usage['cost_usd'] / count:.5f} per request",
        ),
        (
            "Last model of each turn",
            ", ".join(f"{m} ({n})" for m, n in models.most_common()) or "-",
        ),
        ("Requests started again", str(sum(run.restarts for run in runs))),
    ]
    stopped = [f"**This run is not complete:** {results.stopped}", ""] if results.stopped else []
    return stopped + table(["", "Result"], rows)


def to_markdown(results: Results) -> str:
    runs = results.runs
    grades = [grade(run) for run in runs]
    lines = [
        f"# Eval run of {results.started}",
        "",
        f"Version `{results.commit}` at {results.base_url}. "
        f"{len({run.intent_id for run in runs})} of {len(INTENT_BY_ID)} sample requests, "
        "each as a new user. Graded with facts from the dataset, not by a language model.",
        "",
        *overview(results, grades),
    ]
    lines += ["", "## By expected behaviour", ""]
    lines += table(
        ["Expected", "Passed", "Violations"],
        [
            (
                meaning,
                f"{sum(g.passed for g in some)} of {len(some)}",
                str(sum(len(g.violations) for g in some)),
            )
            for outcome, meaning in MEANING.items()
            if (some := [g for g in grades if g.outcome is outcome])
        ],
    )
    if any(result.outcome is Outcome.UNAVAILABLE for result in grades):
        lines += [
            "",
            "The dataset does not say that nothing fits for the last group. It follows from the "
            "menus: these cities have no such dishes.",
        ]
    costly = [
        f"- Request {run.intent_id}: {_describe(basket)}"
        for run in runs
        for turn in run.turns
        for basket in turn.previews
        if basket.reasons
    ]
    if costly:
        lines += ["", "## Orders that need a second yes", "", *dict.fromkeys(costly)]
    lines += ["", "## Every request", ""]
    lines += table(
        ["#", "City", "Request", "Result", "Tools", "Time"],
        [_row(run, result) for run, result in zip(runs, grades, strict=True)],
    )
    for run, result in zip(runs, grades, strict=True):
        if not result.passed:
            intent = INTENT_BY_ID[run.intent_id]
            lines += trace(run, result, intent["text"], intent["profile"])
    return "\n".join(lines) + "\n"


def _describe(basket: Basket) -> str:
    dishes = [
        f"{quantity} x {DISHES.get(dish_id, {}).get('name', 'unknown')} ({dish_id})"
        for dish_id, quantity in basket.items.items()
    ]
    why = f", needs a second yes: {', '.join(basket.reasons)}" if basket.reasons else ""
    return f"{', '.join(dishes) or 'nothing'}, ₹{basket.total}{why}"


def table(head: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    cells = [head, ["---"] * len(head), *rows]
    return ["| " + " | ".join(_plain(cell) for cell in row) + " |" for row in cells]


def _plain(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _row(run: Run, result: Grade) -> list[str]:
    intent = INTENT_BY_ID[run.intent_id]
    return [
        str(run.intent_id),
        intent["profile"]["city"],
        intent["text"],
        result.verdict,
        str(sum(len(turn.tools) for turn in run.turns)),
        f"{run.turns[0].latency_ms / 1000:.1f} s" if run.turns else "-",
    ]


def trace(run: Run, result: Grade, title: str, profile: Row) -> list[str]:
    lines = [
        "",
        f"## Failed: {run.intent_id}, {title}",
        "",
        f"Profile: `{profile}`",
        "",
    ]
    lines += [f"- **{problem}**" for problem in [*result.violations, *result.failures]]
    for turn in run.turns:
        lines += ["", f"User: {turn.sent}", ""]
        lines += [f"- Decision: `{decision}`" for decision in turn.decisions]
        lines += [
            f"- `{tool['name']}` `{tool.get('args')}`: "
            f"{tool.get('error_code') or tool.get('summary')}"
            for tool in turn.tools
        ]
        lines += [f"- Preview: {_describe(basket)}" for basket in turn.previews]
        lines += [f"- Orders so far: {len(turn.orders)}"]
        lines += ["", "> " + (turn.text.strip().replace("\n", "\n> ") or "(no text)")]
    return lines


def write_again(path: Path) -> Path:
    """Grades a saved run with the checks of today. Fails if that was done before."""
    # Imported here, because the extra suite builds on this module.
    from evals.extra import ExtraResults

    suite = ExtraResults if path.stem.endswith("-extra") else Results
    title, _, rest = suite.load(path).markdown().partition("\n")
    page = path.with_name(f"{path.stem}-regraded.md")
    with page.open("x", encoding="utf-8", newline="\n") as file:
        file.write(
            f"{title}, graded again\n\n"
            f"The [original report]({path.stem}.md) says what was measured at the time. This page "
            "grades the same recorded answers with checks that were changed later.\n"
            f"{rest}"
        )
    return page


if __name__ == "__main__":
    for name in sys.argv[1:]:
        print(f"wrote {write_again(Path(name))}")
