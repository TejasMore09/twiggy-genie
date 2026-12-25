"""Reordering, and "your usual". Both follow today's rules, not those of the old order."""

from typing import Any
from uuid import UUID

import httpx2
import pytest

from app.db.engine import Database
from app.db.models import Profile
from app.services.again import ReorderInput, ReorderView, find_usual, reorder
from app.services.cart import view_cart
from app.services.home import get_home
from app.services.orders import OrderView, cancel_order
from tests.test_accounts import new_email, sign_up
from tests.test_cart import change
from tests.test_catalog import BY_ID, DISHES, user
from tests.test_checkout import DOSA, owner, set_open
from tests.test_isolation import order_of_b
from tests.test_orders import order_dosa
from tests.test_ratings import delivered, rate, refused

__all__ = ["owner"]

pytestmark = pytest.mark.anyio

PLACE = next(row["restaurant_id"] for row in DISHES if row["id"] == DOSA)
HERE = [row for row in DISHES if row["restaurant_id"] == PLACE and row["id"] != DOSA]
SAFE = next(row["id"] for row in HERE if row["veg_type"] == "veg" and not row["allergens"])
PEANUT = next(row for row in HERE if row["veg_type"] == "veg" and "peanut" in row["allergens"])
ELSEWHERE = next(
    row["id"]
    for row in DISHES
    if row["restaurant_id"] != PLACE
    and row["veg_type"] == "veg"
    and not row["allergens"]
    and BY_ID[row["restaurant_id"]]["city"] == "Bengaluru"
    and BY_ID[row["restaurant_id"]]["is_open"]
)


async def set_profile(database: Database, user_id: UUID, **values: Any) -> None:
    async with database.for_user(user_id) as session:
        profile = await session.get_one(Profile, user_id)
        for name, value in values.items():
            setattr(profile, name, value)


async def do(
    database: Database, user_id: UUID, order: OrderView, *, replace_cart: bool = False
) -> ReorderView:
    return await reorder(database, user_id, order.id, ReorderInput(replace_cart=replace_cart))


def quantities(view: ReorderView) -> dict[str, int]:
    return {line.dish_id: line.quantity for line in view.cart.items}


# --- Reorder ------------------------------------------------------------------------------


async def test_everything_comes_back_and_nothing_is_ordered(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 2, SAFE: 1})
    again = await do(database, user_id, order)
    assert (quantities(again), again.skipped) == ({DOSA: 2, SAFE: 1}, [])
    assert again.cart == await view_cart(database, user_id)
    # Pressed twice, it is still the same.
    assert quantities(await do(database, user_id, order)) == {DOSA: 2, SAFE: 1}


async def test_a_cancelled_order_can_be_ordered_again(database: Database) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    await cancel_order(database, user_id, order.id)
    assert quantities(await do(database, user_id, order)) == {DOSA: 1}


async def test_what_the_user_may_not_have_today_is_left_out(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{SAFE: 1, PEANUT["id"]: 2})
    await set_profile(database, user_id, allergens=["peanut"])
    again = await do(database, user_id, order)
    assert quantities(again) == {SAFE: 1}
    [skipped] = again.skipped
    assert skipped.name == PEANUT["name"] and "peanut" in skipped.reason


async def test_if_nothing_is_left_the_cart_stays_as_it_is(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{PEANUT["id"]: 1})
    await set_profile(database, user_id, allergens=["peanut"])
    await change(database, user_id, ELSEWHERE)
    again = await do(database, user_id, order, replace_cart=True)
    assert (quantities(again), len(again.skipped)) == ({ELSEWHERE: 1}, 1)


async def test_a_cart_of_another_restaurant_is_kept_until_the_user_agrees(
    database: Database,
) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 1})
    await change(database, user_id, ELSEWHERE)
    assert await refused(do(database, user_id, order)) == "CART_RESTAURANT_CONFLICT"
    [line] = (await view_cart(database, user_id)).items
    assert line.dish_id == ELSEWHERE
    assert quantities(await do(database, user_id, order, replace_cart=True)) == {DOSA: 1}


async def test_other_dishes_of_the_same_restaurant_stay(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 2})
    await change(database, user_id, SAFE)
    await change(database, user_id, DOSA, quantity=5)
    assert quantities(await do(database, user_id, order)) == {SAFE: 1, DOSA: 2}


async def test_a_closed_or_distant_restaurant_is_an_error(database: Database, owner: Any) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 1})
    await owner(set_open(False))
    try:
        assert await refused(do(database, user_id, order)) == "RESTAURANT_CLOSED"
    finally:
        await owner(set_open(True))
    await set_profile(database, user_id, city="Pune")
    assert await refused(do(database, user_id, order)) == "OUT_OF_DELIVERY_AREA"
    assert (await view_cart(database, user_id)).items == []


async def test_the_reorder_route(client: httpx2.AsyncClient, database: Database) -> None:
    await sign_up(client, new_email(), diet="veg", allergens=[], budget=None)
    order_id = await order_of_b(client, database)
    reply = await client.post(f"/api/orders/{order_id}/reorder", json={})
    assert (reply.status_code, reply.json()["skipped"]) == (200, [])
    assert [line["dish_id"] for line in reply.json()["cart"]["items"]] == [DOSA]


# --- The usual ----------------------------------------------------------------------------


async def usual(database: Database, user_id: UUID, *avoid: str) -> dict[str, int] | None:
    found = await find_usual(database, user_id, avoid)
    return {dish.dish_id: dish.quantity for dish in found.dishes} if found else None


async def test_three_orders_make_a_usual(database: Database) -> None:
    user_id = await user(database)
    assert await usual(database, user_id) is None
    await delivered(database, user_id, **{DOSA: 2, SAFE: 1})
    assert await usual(database, user_id) is None
    await delivered(database, user_id, **{ELSEWHERE: 1})
    await delivered(database, user_id, **{DOSA: 2})
    found = await find_usual(database, user_id)
    assert found is not None
    assert (found.restaurant_id, found.restaurant) == (PLACE, BY_ID[PLACE]["name"])
    assert [(dish.dish_id, dish.quantity) for dish in found.dishes] == [(DOSA, 2)]
    home = (await get_home(database, user_id)).usual
    assert home is not None
    assert (home.label, home.message) == (f"Your usual from {found.restaurant}", "My usual")
    # It is nobody else's usual.
    assert await usual(database, await user(database)) is None


async def test_orders_that_never_arrived_do_not_count(database: Database) -> None:
    user_id = await user(database)
    await delivered(database, user_id, **{DOSA: 1})
    await order_dosa(database, user_id)
    cancelled = await order_dosa(database, user_id)
    await cancel_order(database, user_id, cancelled.id)
    assert await usual(database, user_id) is None


async def test_a_usual_that_breaks_a_new_rule_is_not_offered(
    database: Database, owner: Any
) -> None:
    user_id = await user(database)
    for _ in range(2):
        await delivered(database, user_id, **{PEANUT["id"]: 1, SAFE: 1})
    assert await usual(database, user_id) == {PEANUT["id"]: 1, SAFE: 1}
    # Said only in the chat.
    assert await usual(database, user_id, "peanuts") == {SAFE: 1}
    await set_profile(database, user_id, allergens=["peanut"])
    assert await usual(database, user_id) == {SAFE: 1}
    await owner(set_open(False))
    try:
        assert await usual(database, user_id) is None
    finally:
        await owner(set_open(True))
    await set_profile(database, user_id, city="Pune")
    assert await usual(database, user_id) is None


async def test_what_the_user_disliked_is_no_usual(database: Database) -> None:
    user_id = await user(database)
    await delivered(database, user_id, **{DOSA: 1})
    order = await delivered(database, user_id, **{DOSA: 1})
    assert await usual(database, user_id) == {DOSA: 1}
    await rate(database, user_id, order, 4, **{DOSA: "down"})
    assert await usual(database, user_id) is None
    await rate(database, user_id, order, 1)
    assert await usual(database, user_id) is None
