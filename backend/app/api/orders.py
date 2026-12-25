"""The user's orders. There is no route that places one: see DESIGN.md section 9.4."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep, LimitsDep
from app.api.streaming import LIVE_STREAM
from app.services import again, orders
from app.services.again import ReorderInput, ReorderView
from app.services.orders import OrderPage, OrderView, RatingInput

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.get("", dependencies=[PRIVATE])
async def list_orders(
    user_id: AnyUser,
    database: DatabaseDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    before: str | None = None,
) -> OrderPage:
    return await orders.list_orders(database, user_id, limit, before)


@router.get("/{order_id}", dependencies=[PRIVATE])
async def get_order(order_id: str, user_id: AnyUser, database: DatabaseDep) -> OrderView:
    return await orders.track_order(database, user_id, order_id)


async def _follow(
    order_id: str, user_id: AnyUser, database: DatabaseDep, limits: LimitsDep
) -> AsyncIterator[OrderView]:
    """Runs before the reply begins, so an unknown order is an ordinary 404."""
    limits.tracking_per_user.check(str(user_id))
    changes = orders.follow_order(database, user_id, order_id)
    return _with_first(await anext(changes), changes)


async def _with_first(
    first: OrderView, changes: AsyncIterator[OrderView]
) -> AsyncIterator[OrderView]:
    yield first
    async for view in changes:
        yield view


@router.get("/{order_id}/events", response_class=EventSourceResponse, dependencies=[LIVE_STREAM])
async def order_events(
    changes: Annotated[AsyncIterator[OrderView], Depends(_follow)],
) -> AsyncIterator[ServerSentEvent]:
    """The order now and after each change, until it is delivered or cancelled."""
    async for order in changes:
        yield ServerSentEvent(event="order.updated", data={"order": order})


@router.post("/{order_id}/cancel", dependencies=[PRIVATE])
async def cancel_order(order_id: str, user_id: AnyUser, database: DatabaseDep) -> OrderView:
    return await orders.cancel_order(database, user_id, order_id)


@router.put("/{order_id}/rating", dependencies=[PRIVATE])
async def rate_order(
    order_id: str, data: RatingInput, user_id: AnyUser, database: DatabaseDep
) -> OrderView:
    return await orders.rate_order(database, user_id, order_id, data)


@router.post("/{order_id}/reorder", dependencies=[PRIVATE])
async def reorder(
    order_id: str, data: ReorderInput, user_id: AnyUser, database: DatabaseDep
) -> ReorderView:
    """Puts the dishes in the cart, with today's rules and prices. It orders nothing."""
    return await again.reorder(database, user_id, order_id, data)
