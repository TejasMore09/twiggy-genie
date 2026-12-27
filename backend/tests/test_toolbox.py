"""What a model can reach, if its answer were passed on without any check of the client."""

import json
from collections.abc import Iterable
from typing import Any

import pytest

from app.agent.intent import Action, Line, Situation, TurnIntent
from app.agent.llm.wire import ToolCall
from app.agent.lookup import Option
from app.agent.toolbox import ADD, MAX_TOOL_CALLS, MENU, SEARCH, Toolbox
from app.services.again import Usual
from app.services.catalog import RestaurantMatch, SearchResult
from tests.test_policy import DISH

pytestmark = pytest.mark.anyio

TOOLS = [SEARCH, MENU, ADD]
GOOD = Option("D1", "Vada", "R1", "Dosa Co 25", 100, 30)
OTHER = Option("D2", "Idli", "R1", "Dosa Co 25", 100, 30)


class RecordingShop:
    def __init__(self, *dishes: dict[str, Any], unknown: str = "") -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        # A search for this finds nothing.
        self.unknown = unknown
        self.dishes = dishes

    async def find_restaurant(self, name: str) -> RestaurantMatch:
        raise NotImplementedError

    async def browse(self, **wishes: Any) -> SearchResult:
        raise NotImplementedError

    async def find_usual(self, avoid: Iterable[str]) -> Usual | None:
        raise NotImplementedError

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        self.calls.append((tool, arguments))
        place = {"id": "R1", "name": "Dosa Co 25", "cuisine": "South Indian", "rating": 4.1}
        place["offer"] = None
        place["distance_km"] = 2.0
        dishes = [DISH | dish for dish in self.dishes]
        if tool == "search_restaurants" and self.unknown in arguments.values():
            return {
                "restaurants": [],
                "total_restaurants": 0,
                "available_cuisines": None,
                "no_match_reason": "Nothing matches.",
            }
        if tool == "search_restaurants":
            return {
                "restaurants": [place | {"matching_dishes": dishes}],
                "total_restaurants": 1,
                "available_cuisines": None,
            }
        if tool == "get_menu":
            return {"restaurant": place, "dishes": dishes}
        return {"restaurant": place, "items": [], "total": 100}


def box(shop: RecordingShop, *options: Option, **wish: Any) -> Toolbox:
    situation = Situation("Bengaluru", cart=[Line("D1", "Vada", 2)], avoid=["soy"])
    return Toolbox(shop, TurnIntent(action=Action.ORDER, **wish), situation, options)


async def run(toolbox: Toolbox, name: str, **arguments: Any) -> dict[str, Any]:
    answer: dict[str, Any] = json.loads(await toolbox.run(ToolCall("c", name, arguments), TOOLS))
    return answer


@pytest.mark.parametrize("name", ["place_order", "preview_order", "cancel_order", "view_cart", ""])
async def test_a_tool_that_was_not_offered(name: str) -> None:
    shop = RecordingShop()
    assert await run(box(shop, GOOD), name) == {"error": "There is no such tool."}
    assert shop.calls == []


async def test_only_checked_dishes_can_be_added() -> None:
    shop = RecordingShop({"id": "D7", "name": "Thali"}, {"id": "D8", "allergens": ["soy"]})
    toolbox = box(shop, GOOD)
    for unknown in ("D7", "D8", "", None, 7):
        assert "error" in await run(toolbox, "add_to_cart", dish_id=unknown)
    assert shop.calls == []
    # Once a tool has shown it, a dish that fits can be added, and one with soy still cannot.
    toolbox = box(shop, GOOD)
    [place] = (await run(toolbox, "search_restaurants"))["places"]
    assert [dish["id"] for dish in place["dishes"]] == ["D7"]
    assert "error" in await run(toolbox, "add_to_cart", dish_id="D8")
    assert "error" not in await run(toolbox, "add_to_cart", dish_id="D7")


async def test_the_model_decides_neither_the_number_nor_the_cart() -> None:
    shop = RecordingShop()
    toolbox = box(shop, GOOD, OTHER, quantity=3)
    await run(toolbox, "add_to_cart", dish_id="D1", quantity=40, replace_cart=True, mode="add")
    # Two were in the cart already.
    wanted = {"dish_id": "D1", "quantity": 5, "mode": "set", "exclude_allergens": ["soy"]}
    assert shop.calls == [("add_to_cart", wanted)]
    assert "error" in await run(toolbox, "add_to_cart", dish_id="D2")
    assert len(shop.calls) == 1


async def test_another_restaurant_than_the_named_one_is_not_shown() -> None:
    elsewhere = Option("D9", "Vada", "R9", "Vada Place 9", 100, 30)
    toolbox = box(
        RecordingShop({"id": "D7", "name": "Thali"}), elsewhere, restaurant="Vada Place 9"
    )
    assert (await run(toolbox, "search_restaurants"))["places"] == []
    assert "error" in await run(toolbox, "add_to_cart", dish_id="D7")


async def test_a_search_for_the_models_own_words_is_no_dead_end() -> None:
    """A real model was asked which places are open, searched for "nonveg", and said: none."""
    shop = RecordingShop({"id": "D7", "name": "Thali"}, unknown="nonveg")
    toolbox = Toolbox(shop, TurnIntent(action=Action.CHAT), Situation("Pune", avoid=["soy"]))
    found = await run(toolbox, "search_restaurants", cuisine="nonveg", sort="rating")
    assert [place["name"] for place in found["places"]] == ["Dosa Co 25"]
    assert found["note"].startswith("Nothing matches 'nonveg'. These are other open places.")
    _, (_, second) = shop.calls
    assert "cuisine" not in second
    assert (second["sort"], second["exclude_allergens"]) == ("rating", ["soy"])


async def test_what_the_user_asked_for_is_never_replaced() -> None:
    shop = RecordingShop({"id": "D7"}, unknown="sushi")
    toolbox = Toolbox(shop, TurnIntent(action=Action.CHAT, dish="sushi"), Situation("Pune"))
    found = await run(toolbox, "search_restaurants", query="fish")
    assert found == {"places": [], "note": "Nothing matches."}
    assert len(shop.calls) == 1


async def test_the_number_of_calls_is_limited() -> None:
    shop = RecordingShop()
    toolbox = box(shop, GOOD)
    for _ in range(MAX_TOOL_CALLS):
        assert not toolbox.is_used_up
        await run(toolbox, "search_restaurants")
    assert toolbox.is_used_up
    assert await run(toolbox, "search_restaurants") == {"error": "No more tool calls in this turn."}
    assert len(shop.calls) == MAX_TOOL_CALLS
