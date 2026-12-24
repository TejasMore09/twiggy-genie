"""Tracking, cancelling and history. Times are compared with numbers worked out by hand."""

import asyncio
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

import httpx2
import pytest
from sqlalchemy import select, update

from app.db.engine import Database
from app.db.models import Order, Profile
from app.services import orders
from app.services.catalog import get_menu
from app.services.checkout import place_order, preview_order
from app.services.clock import utc_now
from app.services.errors import ServiceError
from app.services.orders import OrderView, cancel_order, list_orders, track_order
from tests.test_accounts import new_email, sign_up
from tests.test_cart import change
from tests.test_catalog import user
from tests.test_checkout import DOSA, owner, set_price
from tests.test_isolation import order_of_b
from tests.test_tokens import create_token

__all__ = ["owner"]

pytestmark = pytest.mark.anyio


async def order_dosa(database: Database, user_id: UUID, sim_speed: int = 6) -> OrderView:
    """12 minutes in the kitchen and 6 on the road."""
    await change(database, user_id, DOSA)
    preview = await preview_order(database, user_id)
    result = await place_order(database, user_id, preview.confirmation_id, sim_speed)
    assert result.order is not None
    return result.order


@pytest.fixture
def at(monkeypatch: pytest.MonkeyPatch) -> Any:
    """Sets the clock to some real seconds after an order was placed."""

    def set_clock(order: OrderView, seconds: float) -> datetime:
        now = order.placed_at + timedelta(seconds=seconds)
        monkeypatch.setattr(orders, "utc_now", lambda: now)
        return now

    return set_clock


async def error_code(call: Any) -> str:
    with pytest.raises(ServiceError) as error:
        await call
    return error.value.code


# --- Tracking -----------------------------------------------------------------------------


async def test_an_order_moves_with_the_clock(database: Database, at: Any) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    # Real seconds at 6x speed, the status, the minutes left, and whether it can be cancelled.
    for seconds, status, minutes, can_cancel in [
        (-1, "PLACED", 18, True),
        (0, "PLACED", 18, True),
        (19.9, "PLACED", 17, True),
        (20, "ACCEPTED", 16, True),
        (79.9, "ACCEPTED", 11, True),
        (80, "PREPARING", 10, False),
        (120, "OUT_FOR_DELIVERY", 6, False),
        (179.9, "OUT_FOR_DELIVERY", 1, False),
        (180, "DELIVERED", 0, False),
        (90_000, "DELIVERED", 0, False),
    ]:
        at(order, seconds)
        seen = await track_order(database, user_id, order.id)
        assert (seen.status, seen.minutes_remaining, seen.can_cancel) == (
            status,
            minutes,
            can_cancel,
        ), seconds
    offsets = [(step.status, (step.at - order.placed_at).total_seconds()) for step in seen.timeline]
    assert offsets == [
        ("PLACED", 0),
        ("ACCEPTED", 20),
        ("PREPARING", 80),
        ("OUT_FOR_DELIVERY", 120),
        ("DELIVERED", 180),
    ]
    assert seen.cancel_before == order.placed_at + timedelta(seconds=80)


async def test_an_order_shows_the_restaurants_rating_and_distance(database: Database) -> None:
    known = await user(database, city="Bengaluru", locality="City centre")
    order = await order_dosa(database, known)
    place = await get_menu(database, known, order.restaurant.id)
    assert order.restaurant.rating == place.restaurant.rating
    assert order.restaurant.distance_km == place.restaurant.distance_km
    # An area that our list does not have, or no longer has, must not stop an order.
    unknown = await user(database, city="Bengaluru", locality="Nowhere")
    assert (await order_dosa(database, unknown)).restaurant.distance_km is None


async def test_each_order_keeps_its_own_speed(database: Database, at: Any) -> None:
    user_id = await user(database)
    slow = await order_dosa(database, user_id, sim_speed=1)
    fast = await order_dosa(database, user_id, sim_speed=6)
    at(fast, 180)
    seen = {order.id: order for order in (await list_orders(database, user_id)).orders}
    assert (seen[slow.id].status, seen[slow.id].simulation_speed) == ("ACCEPTED", 1)
    assert (seen[fast.id].status, seen[fast.id].simulation_speed) == ("DELIVERED", 6)
    assert "6x speed" in seen[fast.id].simulation_note


async def test_without_an_id_the_latest_order_is_tracked(database: Database) -> None:
    user_id = await user(database)
    assert await error_code(track_order(database, user_id)) == "ORDER_NOT_FOUND"
    await order_dosa(database, user_id)
    latest = await order_dosa(database, user_id)
    # Another user's newer order must not be picked up.
    await order_dosa(database, await user(database))
    assert (await track_order(database, user_id)).id == latest.id


async def test_an_old_order_does_not_change(database: Database, owner: Any) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    await owner(set_price(999))
    async with database.for_user(user_id) as session:
        await session.execute(update(Profile).values(address_line="Elsewhere", city="Pune"))
    seen = await track_order(database, user_id, order.id)
    assert (seen.items, seen.total) == (order.items, 272)
    assert seen.delivery_address == order.delivery_address


# --- Cancelling ---------------------------------------------------------------------------


@pytest.mark.parametrize("seconds", [0, 20, 79.9])
async def test_cancel_before_the_kitchen_starts(
    database: Database, at: Any, seconds: float
) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    now = at(order, seconds)
    cancelled = await cancel_order(database, user_id, order.id)
    assert (cancelled.status, cancelled.minutes_remaining, cancelled.can_cancel) == (
        "CANCELLED",
        None,
        False,
    )
    assert (cancelled.timeline[-1].status, cancelled.timeline[-1].at) == ("CANCELLED", now)
    assert "PREPARING" not in [step.status for step in cancelled.timeline]

    # Cancelled is final, and a second cancel changes nothing, even much later.
    at(order, 5000)
    assert await cancel_order(database, user_id, order.id) == cancelled
    assert await track_order(database, user_id, order.id) == cancelled


@pytest.mark.parametrize(
    ("seconds", "status"), [(80, "PREPARING"), (120, "OUT_FOR_DELIVERY"), (180, "DELIVERED")]
)
async def test_too_late_to_cancel(database: Database, at: Any, seconds: int, status: str) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    at(order, seconds)
    with pytest.raises(ServiceError) as error:
        await cancel_order(database, user_id, order.id)
    assert error.value.code == "CANNOT_CANCEL"
    assert status in error.value.message
    async with database.for_user(user_id) as session:
        assert (await session.scalars(select(Order.cancelled_at))).one() is None


async def test_a_cancel_that_had_to_wait_is_judged_when_it_runs(
    database: Database, at: Any
) -> None:
    """The kitchen starts while the cancel is waiting for the row."""
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    at(order, 79)
    async with database.for_user(user_id) as session:
        await session.execute(select(Order).with_for_update())
        waiting = asyncio.create_task(cancel_order(database, user_id, order.id))
        done, _ = await asyncio.wait({waiting}, timeout=0.3)
        assert not done
        at(order, 80)
    assert await error_code(waiting) == "CANNOT_CANCEL"


async def test_cancel_with_a_clock_that_runs_behind(database: Database, at: Any) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    at(order, -1)
    cancelled = await cancel_order(database, user_id, order.id)
    assert (cancelled.status, cancelled.timeline[-1].at) == ("CANCELLED", order.placed_at)


async def test_parallel_cancels_give_one_result(database: Database) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    results = await asyncio.gather(*(cancel_order(database, user_id, order.id) for _ in range(5)))
    assert len({result.timeline[-1].at for result in results}) == 1


async def test_cancelling_leaves_other_orders_alone(database: Database) -> None:
    user_id, other = await user(database), await user(database)
    kept, cancelled = await order_dosa(database, user_id), await order_dosa(database, user_id)
    theirs = await order_dosa(database, other)
    await cancel_order(database, user_id, cancelled.id)
    seen = {row.id: row.status for row in (await list_orders(database, user_id)).orders}
    assert seen == {kept.id: "PLACED", cancelled.id: "CANCELLED"}
    assert (await track_order(database, other)).id == theirs.id
    assert (await track_order(database, other)).status == "PLACED"
    for order_id in (theirs.id, "ord_1", ""):
        assert await error_code(cancel_order(database, user_id, order_id)) == "ORDER_NOT_FOUND"


# --- History ------------------------------------------------------------------------------


async def test_pages_show_every_order_once(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = await user(database)
    assert await list_orders(database, user_id) == orders.OrderPage(orders=[], next_before=None)
    placed = [(await order_dosa(database, user_id)).id for _ in range(3)]
    # Four more, all at the same moment.
    moment = utc_now()
    monkeypatch.setattr("app.services.checkout.utc_now", lambda: moment)
    together = [(await order_dosa(database, user_id)).id for _ in range(4)]
    expected = sorted(together, reverse=True) + placed[::-1]
    theirs = await order_dosa(database, await user(database))

    for size in (1, 2, 3, 7, 50):
        seen: list[str] = []
        before = None
        # A page that repeats orders must fail the test, not keep it running.
        while len(seen) <= len(expected):
            page = await list_orders(database, user_id, size, before)
            assert 1 <= len(page.orders) <= size
            seen += [order.id for order in page.orders]
            if (before := page.next_before) is None:
                break
        assert seen == expected
    for unknown in (theirs.id, "ord_1"):
        call = list_orders(database, user_id, before=unknown)
        assert await error_code(call) == "ORDER_NOT_FOUND"


async def test_a_new_order_does_not_shift_the_pages(database: Database) -> None:
    user_id = await user(database)
    placed = [(await order_dosa(database, user_id)).id for _ in range(4)]
    first = await list_orders(database, user_id, 2)
    await order_dosa(database, user_id)
    second = await list_orders(database, user_id, 2, first.next_before)
    assert [order.id for order in first.orders + second.orders] == placed[::-1]


# --- Over HTTP ----------------------------------------------------------------------------


async def test_routes(client: httpx2.AsyncClient, database: Database) -> None:
    for method, path in [("GET", ""), ("GET", "/ord_1"), ("POST", "/ord_1/cancel")]:
        assert (await client.request(method, f"/api/orders{path}")).status_code == 401
    await sign_up(client, new_email(), diet="veg", allergens=[], budget=None)
    order_id = await order_of_b(client, database)

    listed = await client.get("/api/orders")
    assert listed.headers["cache-control"] == "no-store"
    assert [order["id"] for order in listed.json()["orders"]] == [order_id]
    tracked = await client.get(f"/api/orders/{order_id}")
    assert tracked.json() == listed.json()["orders"][0]

    # Another website cannot cancel with the cookie, but an API token works without one.
    foreign = {"Origin": "https://evil.example"}
    refused = await client.post(f"/api/orders/{order_id}/cancel", headers=foreign)
    assert refused.status_code == 403
    token = (await create_token(client))["token"]
    client.cookies.clear()
    bearer = foreign | {"Authorization": f"Bearer {token}"}
    cancelled = await client.post(f"/api/orders/{order_id}/cancel", headers=bearer)
    assert (cancelled.status_code, cancelled.json()["status"]) == (200, "CANCELLED")


@pytest.mark.parametrize(
    ("path", "status", "code"),
    [
        ("?limit=0", 422, "INVALID_ARGUMENT"),
        ("?limit=51", 422, "INVALID_ARGUMENT"),
        ("?before=ord_1", 404, "ORDER_NOT_FOUND"),
        ("?before=%00", 422, "INVALID_ARGUMENT"),
        ("/ord_1", 404, "ORDER_NOT_FOUND"),
        ("/%00", 422, "INVALID_ARGUMENT"),
    ],
)
async def test_bad_requests(client: httpx2.AsyncClient, path: str, status: int, code: str) -> None:
    await sign_up(client, new_email())
    reply = await client.get(f"/api/orders{path}")
    assert (reply.status_code, reply.json()["code"]) == (status, code)
