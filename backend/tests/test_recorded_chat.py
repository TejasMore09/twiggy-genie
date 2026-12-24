"""The events of the chat are not part of openapi.json, so the web app cannot get their types
from there. Its tests use a conversation that this test has recorded, and this test fails as
soon as an event looks different."""

import json
import os
from pathlib import Path
from typing import Any

import pytest

from tests.test_chat import Event, Site, names, one, site

__all__ = ["site"]
pytestmark = pytest.mark.anyio

PATH = Path(__file__).parents[2] / "web" / "e2e" / "recorded-chat.json"
HINT = "Check web/lib/chat.ts, then record it again: RECORD=1 uv run pytest -k recorded_chat"


async def test_the_recorded_chat_is_current(site: Site) -> None:
    person = await site.person(
        city="Pune", locality="Kothrud", diet="veg", allergens=["sesame"], budget=250
    )
    turns: list[dict[str, Any]] = []

    async def play(name: str, said: str, **meaning: Any) -> list[Event]:
        events = await person.say(said, **meaning)
        listed = [{"event": event, "data": data} for event, data in events]
        turns.append({"name": name, "said": said, "events": listed})
        return events

    paneer = {"action": "order", "dish": "paneer biryani"}
    rows = one(await play("comparison", "paneer biryani", **paneer), "comparison")["rows"]
    dish = rows[0]["dish"]["name"]
    # Two of them are above the budget, and the menu data does not track sesame.
    await play("preview", f"2 {dish}", action="order", dish=dish, quantity=2)
    cart = (await person.http.get("/api/cart")).json()
    await play("warning", "yes")
    await play("placed", "yes")
    await play("tracking", "Where is my order?", action="track")
    cheap = {"action": "order", "dish": "paneer", "max_total": 100}
    cheap["restaurant"] = rows[0]["restaurant"]["name"]
    await play("dishes", "any paneer from there under 100?", **cheap)
    saved = await person.saved()

    now = {"turns": turns, "cart": cart, "saved": saved}
    kinds = {name for turn in turns for name in names([(e["event"], {}) for e in turn["events"]])}
    if os.environ.get("RECORD"):
        text = json.dumps(now, ensure_ascii=False, indent=1) + "\n"
        PATH.write_text(text, encoding="utf-8", newline="\n")
    assert kinds >= {"comparison", "dishes", "preview", "order.updated", "suggestions"}
    assert shape(json.loads(PATH.read_text(encoding="utf-8"))) == shape(now), HINT


def shape(value: Any) -> Any:
    """The names of the fields and the types of their values, without the values."""
    match value:
        case dict():
            return {key: shape(item) for key, item in value.items()}
        case list():
            return sorted({json.dumps(shape(item), sort_keys=True) for item in value})
        case _:
            return type(value).__name__
