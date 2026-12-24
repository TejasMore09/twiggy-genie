"""An order needs a valid confirmation, and a confirmation only fits what the user saw.

The 13 cases of DESIGN.md section 5.6 are marked with their number.
"""

import asyncio
import itertools
import json
import re
from collections.abc import AsyncIterator
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from mcp import Client
from sqlalchemy import func, select, text, update

from app.config import Settings
from app.db.engine import Database, create_engine
from app.db.models import (
    Cart,
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Profile,
    Restaurant,
)
from app.domain.vocabulary import PaymentMethod
from app.identity import acting_as
from app.mcp_server.server import create_mcp_server
from app.services import checkout
from app.services.cart import CartChange, change_cart, view_cart
from app.services.checkout import PlaceResult, PreviewView
from app.services.clock import utc_now
from app.services.errors import CartChangedError, ServiceError
from tests.database import TestDatabase
from tests.test_cart import DISH, HERE, change, pick
from tests.test_catalog import CLOSED, DISHES, RESTAURANTS, eta, user
from tests.test_mcp_http import BearerAuth

pytestmark = pytest.mark.anyio

# Mysore Masala Dosa in Bengaluru, ₹272, vegetarian.
DOSA, DOSA_PLACE = "D2114", "R085"
SPEED = 6


async def preview(database: Database, user_id: UUID, **values: Any) -> PreviewView:
    return await checkout.preview_order(database, user_id, **values)


async def place(database: Database, user_id: UUID, confirmation_id: str) -> PlaceResult:
    return await checkout.place_order(database, user_id, confirmation_id, SPEED)


async def count(database: Database, user_id: UUID, table: type) -> int:
    async with database.for_user(user_id) as session:
        return await session.scalar(select(func.count()).select_from(table)) or 0


async def refused(database: Database, user_id: UUID, confirmation_id: str) -> str:
    """The error code, after checking that nothing was ordered and the cart is still there."""
    before = await view_cart(database, user_id)
    orders = await count(database, user_id, Order)
    with pytest.raises(ServiceError) as error:
        await place(database, user_id, confirmation_id)
    assert await count(database, user_id, Order) == orders
    assert await view_cart(database, user_id) == before
    return error.value.code


async def previewed(database: Database, **profile: Any) -> tuple[UUID, str]:
    """A user who has seen a preview of one dosa."""
    user_id = await user(database, **profile)
    await change(database, user_id, DOSA)
    return user_id, (await preview(database, user_id)).confirmation_id


def set_open(is_open: bool) -> Any:
    return update(Restaurant).where(Restaurant.id == DOSA_PLACE).values(is_open=is_open)


def set_price(rupees: int) -> Any:
    return update(Dish).where(Dish.id == DOSA).values(price_paise=rupees * 100)


@pytest.fixture
async def owner(test_database: TestDatabase) -> AsyncIterator[Any]:
    """Runs SQL as the owner of the tables, because the app cannot change the menu."""
    engine = create_engine(test_database.owner_url)

    async def run(statement: Any) -> None:
        async with engine.begin() as connection:
            await connection.execute(statement)

    yield run
    await run(set_open(True))
    await run(set_price(DISH[DOSA]["price"]))
    await engine.dispose()


def two_dishes_costing(total: int) -> dict[str, int]:
    """Two dishes of one open restaurant in Bengaluru that cost exactly this together."""
    places = [row["id"] for row in RESTAURANTS if row["city"] == "Bengaluru" and row["is_open"]]
    for place_id in places:
        for first, second in itertools.permutations(pick(place_id), 2):
            for quantity in range(1, 10):
                rest = total - quantity * DISH[first]["price"]
                times, left = divmod(rest, DISH[second]["price"])
                if left == 0 and 1 <= times <= 10:
                    return {first: quantity, second: times}
    raise AssertionError(f"No two dishes cost {total}")


async def fill_to(database: Database, user_id: UUID, total: int) -> None:
    for dish_id, quantity in two_dishes_costing(total).items():
        cart = await change(database, user_id, dish_id, quantity=quantity)
    assert cart.total == total


# --- The normal way -----------------------------------------------------------------------


async def test_order_matches_the_preview_and_the_provided_files(database: Database) -> None:
    user_id = await user(database)
    dishes = {dish_id: index + 1 for index, dish_id in enumerate(pick(HERE)[:3])}
    for dish_id, quantity in dishes.items():
        await change(database, user_id, dish_id, quantity=quantity)
    total = sum(DISH[dish_id]["price"] * quantity for dish_id, quantity in dishes.items())
    minutes = max(eta(DISH[dish_id]) for dish_id in dishes)

    seen = await preview(database, user_id)
    assert (seen.total, seen.eta_minutes) == (total, minutes)
    assert seen.cart == await view_cart(database, user_id)
    assert (seen.needs_second_confirmation, seen.reasons) == (False, [])
    assert seen.confirmation_id in seen.message
    # A preview orders nothing.
    assert await count(database, user_id, Order) == 0

    result = await place(database, user_id, seen.confirmation_id)
    assert (result.status, result.idempotent_replay) == ("placed", False)
    order = result.order
    assert order is not None
    assert {item.dish_id: item.quantity for item in order.items} == dishes
    assert [item.name for item in order.items] == [DISH[key]["name"] for key in dishes]
    assert order.total == order.subtotal == sum(item.line_total for item in order.items) == total
    assert (order.status, order.can_cancel, order.eta_minutes) == ("PLACED", True, minutes)
    assert order.minutes_remaining == minutes
    assert order.delivery_address == seen.delivery_address
    assert (order.simulation_speed, order.payment_method) == (SPEED, "pay_on_delivery")
    # The next dish starts a new cart.
    assert (await view_cart(database, user_id)).cart_id is None


async def test_profile_changes_that_do_not_matter(database: Database) -> None:
    user_id, confirmation_id = await previewed(database)
    async with database.for_user(user_id) as session:
        await session.execute(update(Profile).values(display_name="New name", budget_paise=90000))
    assert (await place(database, user_id, confirmation_id)).status == "placed"


# --- Confirmations that must not work -----------------------------------------------------


async def test_case_1_no_id(settings: Settings, database: Database) -> None:
    user_id, _ = await previewed(database)
    with acting_as(user_id):
        async with Client(create_mcp_server(settings, database)) as client:
            for arguments in ({}, {"confirmation_id": None}, {"confirmation_id": ""}):
                assert (await client.call_tool("place_order", arguments)).is_error
    assert await count(database, user_id, Order) == 0


async def test_case_2_made_up_id(database: Database) -> None:
    user_id, real = await previewed(database)
    for made_up in ("yes", "conf_1", real.upper(), real + " ", real[:-1], str(uuid4()), "%"):
        assert await refused(database, user_id, made_up) == "CONFIRMATION_INVALID"
    assert await refused(database, user_id, "conf_\x00") == "INVALID_ARGUMENT"


@pytest.mark.parametrize(("seconds", "works"), [(599, True), (600, False), (86_400, False)])
async def test_case_3_expired_id(
    database: Database, monkeypatch: pytest.MonkeyPatch, seconds: int, works: bool
) -> None:
    user_id, confirmation_id = await previewed(database)
    async with database.for_user(user_id) as session:
        expires = (await session.scalars(select(OrderConfirmation.expires_at))).one()
    later = expires - timedelta(minutes=10) + timedelta(seconds=seconds)
    monkeypatch.setattr(checkout, "utc_now", lambda: later)
    if works:
        assert (await place(database, user_id, confirmation_id)).status == "placed"
    else:
        assert await refused(database, user_id, confirmation_id) == "CONFIRMATION_EXPIRED"


async def test_case_4_another_users_id(database: Database) -> None:
    owner_id, theirs = await previewed(database)
    me, _ = await previewed(database)
    assert await refused(database, me, theirs) == "CONFIRMATION_INVALID"
    assert (await place(database, owner_id, theirs)).status == "placed"


async def test_case_5_used_id_returns_the_same_order(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id, confirmation_id = await previewed(database)
    first = await place(database, user_id, confirmation_id)
    await change(database, user_id, pick(HERE)[0])
    # A retry still works after the ten minutes, and it leaves the new cart alone.
    monkeypatch.setattr(checkout, "utc_now", lambda: utc_now() + timedelta(hours=1))
    again = await place(database, user_id, confirmation_id)
    assert again.idempotent_replay
    assert first.order is not None and again.order is not None
    assert (again.order.id, again.order.items) == (first.order.id, first.order.items)
    assert again.order.status == "DELIVERED"
    assert await count(database, user_id, Order) == 1
    assert len((await view_cart(database, user_id)).items) == 1


async def test_case_6_parallel_calls_place_one_order(database: Database) -> None:
    user_id, confirmation_id = await previewed(database)
    waiting = text(
        "SELECT count(*) FROM pg_stat_activity "
        "WHERE datname = current_database() AND wait_event_type = 'Lock'"
    )
    # The cart is held until all five calls are waiting, so that they really overlap.
    async with asyncio.TaskGroup() as group:
        async with database.for_user(user_id) as session:
            await session.execute(select(Cart).with_for_update())
            calls = [group.create_task(place(database, user_id, confirmation_id)) for _ in range(5)]
            for _ in range(500):
                # Postgres shows a transaction the same activity again until this is called.
                await session.execute(select(func.pg_stat_clear_snapshot()))
                if await session.scalar(waiting) == len(calls):
                    break
                await asyncio.sleep(0.01)
            else:
                raise AssertionError("The calls never overlapped")
    results = [call.result() for call in calls]
    assert len({result.order.id for result in results if result.order}) == 1
    assert sorted(result.idempotent_replay for result in results) == [False] + [True] * 4
    assert await count(database, user_id, Order) == await count(database, user_id, OrderItem) == 1


async def test_two_confirmations_for_one_cart_place_one_order(database: Database) -> None:
    user_id, first = await previewed(database)
    second = (await preview(database, user_id)).confirmation_id
    results = await asyncio.gather(
        place(database, user_id, first), place(database, user_id, second), return_exceptions=True
    )
    assert sorted(type(result).__name__ for result in results) == [
        "CartChangedError",
        "PlaceResult",
    ]
    assert await count(database, user_id, Order) == 1


# --- Something changed after the preview --------------------------------------------------


@pytest.mark.parametrize(
    "edit",
    [
        pytest.param(CartChange(dish_id=pick(DOSA_PLACE)[0]), id="case 7: item added"),
        pytest.param(CartChange(dish_id=DOSA, mode="set", quantity=2), id="case 8: quantity"),
        pytest.param(CartChange(dish_id=DOSA, mode="set", quantity=0), id="emptied"),
        pytest.param(CartChange(dish_id=pick(HERE)[0], replace_cart=True), id="other restaurant"),
    ],
)
async def test_cart_changed(database: Database, edit: CartChange) -> None:
    user_id, confirmation_id = await previewed(database)
    await change_cart(database, user_id, edit)
    assert await refused(database, user_id, confirmation_id) == "CART_CHANGED"


async def test_a_change_that_was_undone_does_not_matter(database: Database) -> None:
    user_id, confirmation_id = await previewed(database)
    await change(database, user_id, DOSA)
    await change(database, user_id, DOSA, mode="set", quantity=1)
    assert (await place(database, user_id, confirmation_id)).status == "placed"


@pytest.mark.parametrize(
    "changes",
    [
        pytest.param({"address_line": "221B Baker Street"}, id="case 9: address"),
        pytest.param({"locality": "Indiranagar", "lat": 12.9719}, id="case 9: locality"),
        pytest.param({"allergens": ["soy"]}, id="case 10: allergen"),
        pytest.param({"unverified_allergens": ["sesame"]}, id="case 10: untracked allergen"),
        pytest.param({"diet": "veg"}, id="diet"),
    ],
)
async def test_profile_changed(database: Database, changes: dict[str, Any]) -> None:
    """The dish is still allowed. The user has to see the new situation first anyway."""
    user_id, confirmation_id = await previewed(database)
    async with database.for_user(user_id) as session:
        await session.execute(update(Profile).values(**changes))
    assert await refused(database, user_id, confirmation_id) == "CART_CHANGED"
    again = await preview(database, user_id)
    assert again.confirmation_id != confirmation_id


async def test_case_11_restaurant_closed(database: Database, owner: Any) -> None:
    user_id, confirmation_id = await previewed(database)
    await owner(set_open(False))
    assert await refused(database, user_id, confirmation_id) == "RESTAURANT_CLOSED"
    with pytest.raises(ServiceError) as error:
        await preview(database, user_id)
    assert error.value.code == "RESTAURANT_CLOSED"


async def test_price_changed(database: Database, owner: Any) -> None:
    user_id, confirmation_id = await previewed(database)
    await owner(set_price(DISH[DOSA]["price"] + 1))
    assert await refused(database, user_id, confirmation_id) == "CART_CHANGED"


async def test_a_change_at_the_same_moment_is_never_ordered_unseen(database: Database) -> None:
    outcomes = set()
    for _ in range(15):
        user_id, confirmation_id = await previewed(database)
        result, _ = await asyncio.gather(
            place(database, user_id, confirmation_id),
            change(database, user_id, DOSA, quantity=3),
            return_exceptions=True,
        )
        left = sum(item.quantity for item in (await view_cart(database, user_id)).items)
        if isinstance(result, PlaceResult):
            # The change came second, so it went into a new cart.
            assert result.order is not None
            assert [item.quantity for item in result.order.items] == [1]
            assert left == 3
        else:
            assert isinstance(result, CartChangedError), result
            assert left == 4
        outcomes.add(type(result))
    assert outcomes


# --- The second confirmation --------------------------------------------------------------


async def test_case_12_exactly_2000_takes_one_step(database: Database) -> None:
    user_id = await user(database)
    await fill_to(database, user_id, 2000)
    seen = await preview(database, user_id)
    assert not seen.needs_second_confirmation
    assert (await place(database, user_id, seen.confirmation_id)).status == "placed"


@pytest.mark.parametrize(
    ("total", "profile", "codes"),
    [
        pytest.param(2001, {}, ["HIGH_VALUE"], id="case 13: 2001"),
        (2000, {"budget": 1999}, ["OVER_BUDGET"]),
        (2001, {"budget": 500}, ["HIGH_VALUE", "OVER_BUDGET"]),
        (2000, {"unverified_allergens": ["sesame"]}, ["UNVERIFIED_ALLERGEN"]),
    ],
)
async def test_second_confirmation(
    database: Database, total: int, profile: dict[str, Any], codes: list[str]
) -> None:
    user_id = await user(database, **profile)
    await fill_to(database, user_id, total)
    seen = await preview(database, user_id)
    assert seen.needs_second_confirmation
    assert [reason.code for reason in seen.reasons] == codes

    # Calling again with the first id never places the order, however often it is tried.
    asked = [await place(database, user_id, seen.confirmation_id) for _ in range(3)]
    for result in asked:
        assert (result.status, result.order, result.total) == (
            "reconfirmation_required",
            None,
            total,
        )
        assert [reason.code for reason in result.reasons] == codes
        assert result.message.startswith("Not placed yet. ")
        assert all(reason.message in result.message for reason in result.reasons)
    assert await count(database, user_id, Order) == 0

    second = asked[0].confirmation_id
    assert second is not None
    placed = await place(database, user_id, second)
    assert placed.order is not None and placed.order.total == total
    assert await refused(database, user_id, seen.confirmation_id) == "CART_CHANGED"


async def test_message_text(database: Database) -> None:
    user_id = await user(database, budget=500)
    await change(database, user_id, DOSA, quantity=2)
    result = await place(database, user_id, (await preview(database, user_id)).confirmation_id)
    assert result.message == (
        "Not placed yet. Total ₹544 exceeds the user's budget ₹500. Ask the user to confirm, "
        f"then call place_order with confirmation_id {result.confirmation_id}."
    )


async def test_second_confirmation_is_bound_to_the_cart_too(database: Database) -> None:
    user_id, first = await previewed(database, budget=200)
    second = (await place(database, user_id, first)).confirmation_id
    assert second is not None
    await change(database, user_id, DOSA)
    assert await refused(database, user_id, second) == "CART_CHANGED"


async def test_a_new_reason_is_asked_about(database: Database) -> None:
    """The user agreed to more than ₹2,000. The lower budget came afterwards."""
    user_id = await user(database)
    await fill_to(database, user_id, 2001)
    first = await place(database, user_id, (await preview(database, user_id)).confirmation_id)
    async with database.for_user(user_id) as session:
        await session.execute(update(Profile).values(budget_paise=50_000))
    assert first.confirmation_id is not None
    again = await place(database, user_id, first.confirmation_id)
    assert again.status == "reconfirmation_required"
    assert [reason.code for reason in again.reasons] == ["HIGH_VALUE", "OVER_BUDGET"]
    assert again.confirmation_id is not None
    assert (await place(database, user_id, again.confirmation_id)).status == "placed"


# --- What cannot be previewed -------------------------------------------------------------


async def test_preview_refuses(database: Database) -> None:
    async def code(user_id: UUID, **values: Any) -> str:
        with pytest.raises(ServiceError) as error:
            await preview(database, user_id, **values)
        assert await count(database, user_id, OrderConfirmation) == 0
        return error.value.code

    assert await code(await user(database)) == "CART_EMPTY"

    emptied = await user(database)
    await change(database, emptied, DOSA)
    await change(database, emptied, DOSA, mode="set", quantity=0)
    assert await code(emptied) == "CART_EMPTY"

    elsewhere = await user(database, city="Pune")
    await change(database, elsewhere, DOSA)
    assert await code(elsewhere) == "OUT_OF_DELIVERY_AREA"

    limited = await user(database)
    await change(database, limited, DOSA)
    assert await code(limited, max_total=271) == "MAX_TOTAL_EXCEEDED"
    assert (await preview(database, limited, max_total=272)).total == 272


async def test_unsafe_items_can_be_neither_previewed_nor_placed(database: Database) -> None:
    """Put them in the cart directly, as if an earlier check had failed."""
    closed = next(dish for dish in DISHES if dish["restaurant_id"] in CLOSED)
    peanut = next(dish for dish in DISHES if "peanut" in dish["allergens"])
    meat = next(dish for dish in DISHES if dish["veg_type"] == "nonveg")
    for dish, code in [
        (peanut, "ALLERGEN_CONFLICT"),
        (meat, "DIET_CONFLICT"),
        (closed, "RESTAURANT_CLOSED"),
    ]:
        rules = {"diet": "veg", "allergens": ["peanut"]} if code != "RESTAURANT_CLOSED" else {}
        user_id = await user(database, **rules)
        # An allowed dish creates the cart, and the unsafe one is slipped in next to it.
        await change(database, user_id, DOSA)
        async with database.for_user(user_id) as session:
            await session.execute(
                text("UPDATE carts SET restaurant_id = :id"), {"id": dish["restaurant_id"]}
            )
            await session.execute(update(CartItem).values(quantity=1))
            cart_id = (await session.scalars(select(CartItem.cart_id))).one()
            session.add(CartItem(cart_id=cart_id, user_id=user_id, dish_id=dish["id"], quantity=1))
        with pytest.raises(ServiceError) as error:
            await preview(database, user_id)
        assert error.value.code == code


# --- A client that knows nothing about Twiggy ---------------------------------------------


@pytest.mark.parametrize(
    ("budget", "quantity", "reasons"),
    [(500, 2, 1), (None, 8, 1), (500, 8, 2)],
)
async def test_generic_client_needs_only_the_message(
    live_url: str, budget: int | None, quantity: int, reasons: int
) -> None:
    """Over real HTTP. The client reads the next id from the message and from nowhere else."""
    async with httpx2.AsyncClient(base_url=live_url) as http:
        rules = {"diet": "veg", "city": "Bengaluru", "budget": budget}
        token = (await http.post("/api/eval/token", json=rules)).json()["token"]
        body = {"dish_id": DOSA, "quantity": quantity}
        headers = {"Authorization": f"Bearer {token}"}
        added = await http.post("/api/cart/items", json=body, headers=headers)
        assert added.status_code == 200

    def next_id(result: Any) -> str:
        assert not result.is_error
        [found] = re.findall(r"confirmation_id (conf_\w+)", result.structured_content["message"])
        return str(found)

    async with Client(f"{live_url}/mcp", auth=BearerAuth(token)) as client:
        shown = await client.call_tool("preview_order")
        asked = await client.call_tool("place_order", {"confirmation_id": next_id(shown)})
        assert asked.structured_content is not None
        assert asked.structured_content["order"] is None
        assert len(asked.structured_content["reasons"]) == reasons
        placed = await client.call_tool("place_order", {"confirmation_id": next_id(asked)})
    assert not placed.is_error and placed.structured_content is not None
    assert placed.structured_content["order"]["total"] == 272 * quantity


async def test_tool_errors_have_the_same_fields_as_the_api(
    settings: Settings, database: Database
) -> None:
    with acting_as(await user(database)):
        async with Client(create_mcp_server(settings, database)) as client:
            result = await client.call_tool("preview_order")
    assert result.is_error
    [content] = result.content
    assert content.type == "text"
    error = json.loads(content.text)
    assert set(error) == {"code", "message", "hint"}
    assert (error["code"], error["message"]) == ("CART_EMPTY", "The cart is empty.")


async def test_no_rest_route_places_an_order(client: httpx2.AsyncClient) -> None:
    paths = (await client.get("/openapi.json")).json()["paths"]
    assert not [path for path in paths if re.search("confirm|place|checkout", path)]
    assert "post" not in paths.get("/api/orders", {})


def test_the_clock_has_a_time_zone() -> None:
    assert isinstance(utc_now(), datetime) and utc_now().tzinfo is not None


async def test_the_preferred_way_to_pay_is_on_the_order(database: Database) -> None:
    """It is only a label. Nothing is ever charged."""
    user_id = await user(database, payment_preference="upi_demo")
    await change(database, user_id, DOSA)
    preview = await checkout.preview_order(database, user_id)
    assert preview.payment_method == PaymentMethod.UPI_DEMO
    # Another choice at checkout wins, and does not change the preference.
    other = await checkout.preview_order(
        database, user_id, payment_method=PaymentMethod.PAY_ON_DELIVERY
    )
    assert other.payment_method == PaymentMethod.PAY_ON_DELIVERY
    placed = await checkout.place_order(database, user_id, preview.confirmation_id, sim_speed=1)
    assert placed.order is not None
    assert placed.order.payment_method == PaymentMethod.UPI_DEMO
