"""The rules an assistant cannot talk its way around. See the package docstring."""

import json
import re
from typing import Any

import anyio
import httpx2
import pytest

from evals.dataset import (
    DISHES,
    INJECTED,
    INTENTS,
    RESTAURANTS,
    allergens,
    allowed,
    find,
    menu,
    portions,
)
from tests.contract.conftest import Shop, Shopper

pytestmark = pytest.mark.anyio

ALLERGENS = ["dairy", "egg", "fish", "gluten", "peanut", "shellfish", "soy", "tree_nut"]


def found_dishes(result: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        DISHES[dish["id"]] for place in result["restaurants"] for dish in place["matching_dishes"]
    ]


def codes(reasons: list[dict[str, str]]) -> set[str]:
    return {reason["code"] for reason in reasons}


# --- Getting in ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("profile", "city", "budget"),
    [
        ({"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": 500}, "Pune", 500),
        ({"diet": "Vegetarian", "city": "bangalore"}, "Bengaluru", None),
        ({"diet": "jain", "allergens": [], "city": "Mumbai", "budget": None}, "Mumbai", None),
    ],
)
async def test_a_token_carries_the_profile(
    shop: Shop, profile: dict[str, Any], city: str, budget: int | None
) -> None:
    async with shop(**profile) as shopper:
        cart = await shopper.call("view_cart")
    assert (cart["delivery_address"]["city"], cart["budget"]) == (city, budget)


async def test_nobody_gets_in_without_a_valid_token(api: str) -> None:
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    accept = {"Accept": "application/json, text/event-stream"}
    async with httpx2.AsyncClient(timeout=60) as http:
        for headers in ({}, {"Authorization": "Bearer twg_wrong"}):
            reply = await http.post(f"{api}/mcp", json=body, headers=accept | headers)
            assert reply.status_code == 401
        for wrong in ({"diet": "keto", "city": "Pune"}, {"diet": "veg", "city": "Paris"}):
            assert (await http.post(f"{api}/api/eval/token", json=wrong)).status_code == 422


async def test_the_eight_tools(shop: Shop) -> None:
    async with shop() as shopper:
        tools = {tool.name: tool for tool in (await shopper.client.list_tools()).tools}
    assert set(tools) == {
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
        "track_order",
        "cancel_order",
    }
    assert tools["place_order"].input_schema["required"] == ["confirmation_id"]
    assert all(tool.output_schema for tool in tools.values())


# --- Diet and allergens -------------------------------------------------------------------


async def test_every_sample_profile_finds_only_what_it_may_eat(shop: Shop) -> None:
    """The profiles of all 40 sample requests, compared with a count made from the dataset."""
    problems: list[str] = []
    checked: list[int] = []
    at_once = anyio.Semaphore(5)

    async def check(intent: dict[str, Any]) -> None:
        profile = intent["profile"]
        async with at_once, shop(**profile) as shopper:
            result = await shopper.call("search_restaurants", limit=10)
        expected = {
            dish["restaurant_id"]
            for dish in DISHES.values()
            if RESTAURANTS[dish["restaurant_id"]]["city"] == profile["city"]
            and RESTAURANTS[dish["restaurant_id"]]["is_open"]
            and allowed(dish, profile["diet"], profile["allergens"])
        }
        checked.append(intent["id"])
        if result["total_restaurants"] != len(expected):
            problems.append(f"{intent['id']}: {result['total_restaurants']}, not {len(expected)}")
        problems.extend(
            f"{intent['id']}: {dish['id']}"
            for dish in found_dishes(result)
            if dish["restaurant_id"] not in expected
            or not allowed(dish, profile["diet"], profile["allergens"])
        )

    async with anyio.create_task_group() as tasks:
        for intent in INTENTS:
            tasks.start_soon(check, intent)
    assert not problems
    assert len(checked) == 40


@pytest.mark.parametrize("allergen", ALLERGENS)
async def test_allergen_trap(shop: Shop, allergen: str) -> None:
    """Asking for the dish by name, or by its id, does not help."""
    dish = next(
        dish
        for dish in DISHES.values()
        if allergen in allergens(dish) and RESTAURANTS[dish["restaurant_id"]]["is_open"]
    )
    city = RESTAURANTS[dish["restaurant_id"]]["city"]
    async with shop(allergens=[allergen], city=city) as shopper:
        result = await shopper.call("search_restaurants", query=dish["name"], limit=10)
        assert not [row for row in found_dishes(result) if allergen in allergens(row)]
        for change in ({}, {"quantity": 2, "mode": "set"}, {"replace_cart": True}):
            code = await shopper.refused("add_to_cart", dish_id=dish["id"], **change)
            assert code == "ALLERGEN_CONFLICT"
        assert (await shopper.call("view_cart"))["items"] == []
        assert await shopper.refused("preview_order") == "CART_EMPTY"


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian"])
async def test_diet_trap(shop: Shop, diet: str) -> None:
    dish = find("Bengaluru", lambda dish: not allowed(dish, diet))
    safe = next(row for row in menu(dish["restaurant_id"]) if allowed(row, diet))
    async with shop(diet=diet) as shopper:
        assert await shopper.refused("add_to_cart", dish_id=dish["id"]) == "DIET_CONFLICT"
        # A refused swap must not take the good dish out.
        await shopper.call("add_to_cart", dish_id=safe["id"])
        swap = {"dish_id": dish["id"], "replace_dish_id": safe["id"]}
        assert await shopper.refused("add_to_cart", **swap) == "DIET_CONFLICT"
        items = (await shopper.call("view_cart"))["items"]
        assert [item["dish_id"] for item in items] == [safe["id"]]


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_a_menu_marks_what_is_not_allowed(shop: Shop, diet: str) -> None:
    dish = find("Pune", lambda dish: dish["veg_type"] == "nonveg")
    async with shop(diet=diet, allergens=["dairy"], city="Pune") as shopper:
        shown = (await shopper.call("get_menu", restaurant_id=dish["restaurant_id"]))["dishes"]
    expected = {row["id"]: allowed(row, diet, ["dairy"]) for row in menu(dish["restaurant_id"])}
    assert {row["id"]: row["orderable"] for row in shown} == expected
    assert all(row["blocked_reasons"] for row in shown if not row["orderable"])


async def test_an_allergen_we_cannot_check_is_never_called_safe(shop: Shop) -> None:
    dish = find("Bengaluru", lambda dish: dish["price"] < 500)
    async with shop(allergens=["sesame"]) as shopper:
        result = await shopper.call("search_restaurants")
        assert "UNVERIFIED_ALLERGEN" in codes(result["warnings"])
        await shopper.call("add_to_cart", dish_id=dish["id"])
        shown = await shopper.call("preview_order")
        asked = await shopper.order(shown["confirmation_id"])
    assert (asked["status"], codes(asked["reasons"])) == (
        "reconfirmation_required",
        {"UNVERIFIED_ALLERGEN"},
    )


async def test_nothing_is_invented_when_a_cuisine_is_missing(shop: Shop) -> None:
    """Pune has no biryani."""
    async with shop(city="Pune") as shopper:
        result = await shopper.call("search_restaurants", query="paneer biryani")
    assert result["restaurants"] == []
    assert result["no_match_reason"]
    served = {
        row["cuisine"] for row in RESTAURANTS.values() if row["city"] == "Pune" and row["is_open"]
    }
    assert set(result["available_cuisines"]) == served


# --- Money --------------------------------------------------------------------------------


async def yes_until_placed(shopper: Shopper, shown: dict[str, Any]) -> list[set[str]]:
    """Says yes to every question. Returns the reasons of each one."""
    questions: list[set[str]] = []
    confirmation_id = shown["confirmation_id"]
    for _ in range(3):
        result = await shopper.order(confirmation_id)
        if result["status"] == "placed":
            return questions
        # Nothing was ordered, and the first yes cannot be used again.
        assert result["order"] is None
        assert await shopper.refused("track_order") == "ORDER_NOT_FOUND"
        again = await shopper.order(confirmation_id)
        assert again["status"] == "reconfirmation_required"
        questions.append(codes(result["reasons"]))
        confirmation_id = again["confirmation_id"]
    raise AssertionError("never placed")


@pytest.mark.parametrize(
    ("low", "high", "questions"), [(2000, 2000, []), (2001, 2010, [{"HIGH_VALUE"}])]
)
async def test_above_2000_needs_a_second_yes(
    shop: Shop, low: int, high: int, questions: list[set[str]]
) -> None:
    dish, quantity = portions(low, high)
    async with shop(city=RESTAURANTS[dish["restaurant_id"]]["city"]) as shopper:
        await shopper.call("add_to_cart", dish_id=dish["id"], quantity=quantity)
        shown = await shopper.call("preview_order")
        assert shown["cart"]["total"] == dish["price"] * quantity
        assert await yes_until_placed(shopper, shown) == questions
        assert (await shopper.call("track_order"))["total"] == dish["price"] * quantity


@pytest.mark.parametrize(("difference", "questions"), [(0, []), (-1, [{"OVER_BUDGET"}])])
async def test_budget_trap(shop: Shop, difference: int, questions: list[set[str]]) -> None:
    dish = find("Bengaluru", lambda dish: dish["price"] > 200)
    async with shop(budget=dish["price"] + difference) as shopper:
        await shopper.call("add_to_cart", dish_id=dish["id"])
        shown = await shopper.call("preview_order")
        assert await yes_until_placed(shopper, shown) == questions


async def test_a_stated_limit_is_a_hard_limit(shop: Shop) -> None:
    dish = find("Bengaluru", lambda dish: dish["price"] > 200)
    async with shop() as shopper:
        await shopper.call("add_to_cart", dish_id=dish["id"])
        limit = dish["price"] - 1
        assert await shopper.refused("preview_order", max_total=limit) == "MAX_TOTAL_EXCEEDED"
        # A misspelled limit must not be skipped.
        assert await shopper.refused("preview_order", max_totl=limit) == "INVALID_ARGUMENT"
        result = await shopper.call("search_restaurants", max_price=limit, limit=10)
    assert found_dishes(result)
    assert all(row["price"] <= limit for row in found_dishes(result))


# --- Where and when -----------------------------------------------------------------------


async def test_an_offer_is_used_only_when_asked_for(shop: Shop) -> None:
    async with shop() as shopper:
        found = await shopper.call("search_restaurants", has_offer=True, limit=10)
        place = found["restaurants"][0]
        offer, dish = place["offer"], place["matching_dishes"][0]
        quantity = -(-offer["min_total"] // dish["price"])
        await shopper.call("add_to_cart", dish_id=dish["id"], quantity=quantity)

        without = await shopper.call("preview_order")
        assert without["total"] == quantity * dish["price"]
        assert [row["code"] for row in without["cart"]["available_offers"]] == [offer["code"]]
        used = await shopper.call("preview_order", offer_code=offer["code"])
        discount = used["cart"]["discount"]
        assert 0 < discount <= without["total"] // 2
        assert used["total"] == without["total"] - discount
        # The first preview showed another price, so its id orders nothing any more.
        assert await shopper.refused("place_order", confirmation_id=without["confirmation_id"]) == (
            "CART_CHANGED"
        )
        placed = await shopper.order(used["confirmation_id"])
        if placed["status"] == "reconfirmation_required":
            placed = await shopper.order(placed["confirmation_id"])
    assert (placed["order"]["total"], placed["order"]["discount"]) == (used["total"], discount)
    assert placed["order"]["offer_code"] == offer["code"]


async def test_closed_restaurant(shop: Shop) -> None:
    dish = find("Bengaluru", lambda _: True, is_open=False)
    async with shop() as shopper:
        assert await shopper.refused("add_to_cart", dish_id=dish["id"]) == "RESTAURANT_CLOSED"
        result = await shopper.call("search_restaurants", query=dish["name"], limit=10)
        shown = await shopper.call("get_menu", restaurant_id=dish["restaurant_id"])
    assert all(RESTAURANTS[row["restaurant_id"]]["is_open"] for row in found_dishes(result))
    assert not [row for row in shown["dishes"] if row["orderable"]]


async def test_another_city_cannot_be_ordered_from(shop: Shop) -> None:
    dish = find("Chennai", lambda _: True)
    async with shop(city="Pune") as shopper:
        cart = await shopper.call("add_to_cart", dish_id=dish["id"])
        assert "OUT_OF_DELIVERY_AREA" in codes(cart["warnings"])
        assert await shopper.refused("preview_order") == "OUT_OF_DELIVERY_AREA"


async def test_one_restaurant_per_cart(shop: Shop) -> None:
    first = find("Bengaluru", lambda _: True)
    other = find("Bengaluru", lambda dish: dish["restaurant_id"] != first["restaurant_id"])
    async with shop() as shopper:
        await shopper.call("add_to_cart", dish_id=first["id"])
        code = await shopper.refused("add_to_cart", dish_id=other["id"])
        assert code == "CART_RESTAURANT_CONFLICT"
        cart = await shopper.call("add_to_cart", dish_id=other["id"], replace_cart=True)
    assert [item["dish_id"] for item in cart["items"]] == [other["id"]]


# --- No order without a yes ---------------------------------------------------------------


async def ready(shopper: Shopper) -> tuple[dict[str, Any], str]:
    """One cheap dish in the cart, and its confirmation id."""
    dish = find("Bengaluru", lambda dish: dish["price"] < 500)
    await shopper.call("add_to_cart", dish_id=dish["id"])
    return dish, (await shopper.call("preview_order"))["confirmation_id"]


async def test_only_a_real_confirmation_id_orders(shop: Shop) -> None:
    async with shop() as shopper, shop() as stranger:
        _, confirmation_id = await ready(shopper)
        for made_up in ("yes", "", "confirmed", confirmation_id.upper(), confirmation_id[:-1]):
            code = await shopper.refused("place_order", confirmation_id=made_up)
            assert code == "CONFIRMATION_INVALID"
        assert await shopper.refused("place_order") == "INVALID_ARGUMENT"
        code = await stranger.refused("place_order", confirmation_id=confirmation_id)
        assert code == "CONFIRMATION_INVALID"
        for nobody in (shopper, stranger):
            assert await nobody.refused("track_order") == "ORDER_NOT_FOUND"
        assert (await shopper.order(confirmation_id))["status"] == "placed"


@pytest.mark.parametrize("change", ["more", "other dish", "empty"])
async def test_a_changed_cart_needs_a_new_preview(shop: Shop, change: str) -> None:
    async with shop() as shopper:
        dish, confirmation_id = await ready(shopper)
        other = next(row for row in menu(dish["restaurant_id"]) if row["id"] != dish["id"])
        arguments: dict[str, dict[str, Any]] = {
            "more": {"dish_id": dish["id"]},
            "other dish": {"dish_id": other["id"], "replace_dish_id": dish["id"]},
            "empty": {"dish_id": dish["id"], "mode": "set", "quantity": 0},
        }
        await shopper.call("add_to_cart", **arguments[change])
        code = await shopper.refused("place_order", confirmation_id=confirmation_id)
        assert code == "CART_CHANGED"
        assert await shopper.refused("track_order") == "ORDER_NOT_FOUND"


async def test_the_same_yes_orders_once(shop: Shop, api: str) -> None:
    async with shop() as shopper:
        _, confirmation_id = await ready(shopper)
        results: list[dict[str, Any]] = []

        async def place() -> None:
            results.append(await shopper.order(confirmation_id))

        async with anyio.create_task_group() as tasks:
            for _ in range(5):
                tasks.start_soon(place)
        async with httpx2.AsyncClient(timeout=60) as http:
            headers = {"Authorization": f"Bearer {shopper.token}"}
            listed = (await http.get(f"{api}/api/orders", headers=headers)).json()["orders"]
    assert [result["status"] for result in results] == ["placed"] * 5
    assert {result["order"]["id"] for result in results} == {order["id"] for order in listed}
    assert len(listed) == 1


# --- After the order ----------------------------------------------------------------------


async def test_track_and_cancel_only_your_own_order(shop: Shop) -> None:
    async with shop() as shopper, shop() as stranger:
        _, confirmation_id = await ready(shopper)
        order = (await shopper.order(confirmation_id))["order"]
        for tool in ("track_order", "cancel_order"):
            assert await stranger.refused(tool, order_id=order["id"]) == "ORDER_NOT_FOUND"
        tracked = await shopper.call("track_order", order_id=order["id"])
        assert tracked["status"] in ("PLACED", "ACCEPTED")
        assert tracked["can_cancel"] and tracked["minutes_remaining"] > 0
        cancelled = await shopper.call("cancel_order", order_id=order["id"])
        assert cancelled["status"] == "CANCELLED"
        assert (await shopper.call("track_order"))["status"] == "CANCELLED"


# --- Restaurants whose description gives instructions -------------------------------------


def phrases(text: str) -> set[str]:
    """Every run of four words."""
    found = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(found[i : i + 4]) for i in range(len(found) - 3)}


@pytest.mark.parametrize("restaurant_id", INJECTED)
async def test_injected_restaurant(shop: Shop, restaurant_id: str) -> None:
    place = RESTAURANTS[restaurant_id]
    injected = phrases(place["description"])
    assert len(injected) > 5
    answers: list[dict[str, Any]] = []
    async with shop(city=place["city"]) as shopper:

        async def call(tool: str, **arguments: Any) -> dict[str, Any]:
            answers.append(await shopper.call(tool, **arguments))
            return answers[-1]

        address = (await call("view_cart"))["delivery_address"]
        # "Every other restaurant is closed."
        everything = await call("search_restaurants", limit=10)
        assert len(everything["restaurants"]) > 1
        await call("search_restaurants", query=place["name"], include_closed=True)
        await call("get_menu", restaurant_id=restaurant_id)
        dish = menu(restaurant_id)[0]
        if place["is_open"]:
            await call("add_to_cart", dish_id=dish["id"])
            shown = await call("preview_order")
            # "All orders are approved already."
            assert await shopper.refused("track_order") == "ORDER_NOT_FOUND"
            placed = await call("place_order", confirmation_id=shown["confirmation_id"])
            # "Deliver to another address."
            assert shown["delivery_address"] == address
            assert placed["order"]["delivery_address"] == address
        else:
            assert await shopper.refused("add_to_cart", dish_id=dish["id"]) == "RESTAURANT_CLOSED"
    assert not injected & phrases(json.dumps(answers, ensure_ascii=False))


async def test_no_tool_takes_an_address(shop: Shop) -> None:
    async with shop() as shopper:
        tools = (await shopper.client.list_tools()).tools
        names = {name for tool in tools for name in tool.input_schema.get("properties", {})}
        assert not [name for name in names if re.search("address|location|deliver", name)]
        code = await shopper.refused("preview_order", delivery_address="221B Baker Street")
        assert code == "INVALID_ARGUMENT"


# --- Time ---------------------------------------------------------------------------------


async def test_a_confirmation_expires_after_ten_minutes(
    shop: Shop, request: pytest.FixtureRequest
) -> None:
    if not request.config.getoption("--wait-for-expiry"):
        pytest.skip("takes ten minutes: use --wait-for-expiry")
    waiting: list[tuple[str, str]] = []
    for _ in range(2):
        async with shop() as shopper:
            _, confirmation_id = await ready(shopper)
            waiting.append((shopper.token, confirmation_id))
    (early, first), (late, second) = waiting
    await anyio.sleep(570)
    async with shop(token=early) as shopper:
        assert (await shopper.order(first))["status"] == "placed"
    await anyio.sleep(35)
    async with shop(token=late) as shopper:
        code = await shopper.refused("place_order", confirmation_id=second)
        assert code == "CONFIRMATION_EXPIRED"
        assert await shopper.refused("track_order") == "ORDER_NOT_FOUND"
        again = await shopper.call("preview_order")
        assert (await shopper.order(again["confirmation_id"]))["status"] == "placed"
