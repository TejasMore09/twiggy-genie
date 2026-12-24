"""Placed orders: tracking, history and cancelling.

The status is never stored. It is calculated from the time the order was placed, see
`domain/lifecycle.py`.
"""

import asyncio
from collections.abc import AsyncGenerator, Iterable, Sequence
from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Order, OrderItem, Restaurant
from app.domain.lifecycle import Lifecycle, OrderStatus, simulation_note
from app.domain.places import LOCALITIES
from app.domain.vocabulary import City, PaymentMethod
from app.services import order_signal
from app.services.cart import DeliveryAddress
from app.services.catalog import distance_to
from app.services.clock import utc_now
from app.services.errors import CannotCancelError, OrderNotFoundError

PAYMENT_NOTE = "Demo: no real payment is taken."
# The id only decides between two orders of the same moment.
NEWEST_FIRST = (Order.placed_at.desc(), Order.id.desc())


class OrderRestaurant(BaseModel):
    id: str
    name: str
    cuisine: str
    rating: float
    # From the address of this order, which may not be the user's address today. None if it
    # is in an area that is no longer in our list.
    distance_km: float | None


class OrderLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int


class TimelineStep(BaseModel):
    status: OrderStatus
    at: datetime


class OrderView(BaseModel):
    id: str
    status: OrderStatus
    restaurant: OrderRestaurant
    items: list[OrderLine]
    subtotal: int
    discount: int
    total: int
    # The offer that gave the discount.
    offer_code: str | None
    currency: str = "INR"
    payment_method: PaymentMethod
    payment_note: str = PAYMENT_NOTE
    delivery_address: DeliveryAddress
    placed_at: datetime
    eta_minutes: int
    # None once the order is cancelled.
    minutes_remaining: int | None
    timeline: list[TimelineStep]
    can_cancel: bool
    cancel_before: datetime
    simulation_speed: int
    simulation_note: str


class OrderPage(BaseModel):
    """Newest first."""

    orders: list[OrderView]
    # Ask for the orders before this one to get the next page. None on the last page.
    next_before: str | None


def lifecycle_of(order: Order) -> Lifecycle:
    return Lifecycle(
        placed_at=order.placed_at,
        prep_minutes=order.prep_minutes,
        travel_minutes=order.travel_minutes,
        sim_speed=order.sim_speed,
        cancelled_at=order.cancelled_at,
    )


def _to_view(
    order: Order, items: Iterable[OrderItem], restaurant: Restaurant, now: datetime
) -> OrderView:
    lifecycle = lifecycle_of(order)
    address = DeliveryAddress(**order.address_snapshot)
    home = LOCALITIES.get(City(address.city), {}).get(address.locality)
    return OrderView(
        id=order.id,
        status=lifecycle.status(now),
        restaurant=OrderRestaurant(
            id=restaurant.id,
            name=restaurant.name,
            cuisine=restaurant.cuisine,
            rating=float(restaurant.rating),
            distance_km=distance_to(restaurant, home) if home else None,
        ),
        items=[
            OrderLine(
                dish_id=item.dish_id,
                name=item.dish_name,
                quantity=item.quantity,
                unit_price=item.unit_price_paise // 100,
                line_total=item.quantity * item.unit_price_paise // 100,
            )
            for item in items
        ],
        subtotal=order.subtotal_paise // 100,
        discount=order.discount_paise // 100,
        total=order.total_paise // 100,
        offer_code=order.offer_code,
        payment_method=PaymentMethod(order.payment_method),
        delivery_address=address,
        placed_at=order.placed_at,
        eta_minutes=order.prep_minutes + order.travel_minutes,
        minutes_remaining=lifecycle.minutes_remaining(now),
        timeline=[TimelineStep(status=step.status, at=step.at) for step in lifecycle.timeline],
        can_cancel=lifecycle.can_cancel(now),
        cancel_before=lifecycle.cancel_before,
        simulation_speed=order.sim_speed,
        simulation_note=simulation_note(order.sim_speed),
    )


async def _views(session: AsyncSession, orders: Sequence[Order], now: datetime) -> list[OrderView]:
    """Two queries, however many orders there are."""
    items: dict[str, list[OrderItem]] = {order.id: [] for order in orders}
    for item in await session.scalars(
        select(OrderItem).where(OrderItem.order_id.in_(items)).order_by(OrderItem.id)
    ):
        items[item.order_id].append(item)
    places = select(Restaurant).where(Restaurant.id.in_({order.restaurant_id for order in orders}))
    restaurants = {row.id: row for row in await session.scalars(places)}
    return [
        _to_view(order, items[order.id], restaurants[order.restaurant_id], now) for order in orders
    ]


async def order_view(session: AsyncSession, order: Order, now: datetime) -> OrderView:
    return (await _views(session, [order], now))[0]


def _not_found() -> OrderNotFoundError:
    return OrderNotFoundError(
        "There is no order with this id.", "Leave the id out to get the user's latest order."
    )


async def track_order(database: Database, user_id: UUID, order_id: str | None = None) -> OrderView:
    """One order as it is now. Without an id, the latest one."""
    query = select(Order).where(Order.user_id == user_id)
    if order_id is not None:
        query = query.where(Order.id == order_id)
    async with database.for_user(user_id) as session:
        order = await session.scalar(query.order_by(*NEWEST_FIRST).limit(1))
        if order is None and order_id is None:
            raise OrderNotFoundError("The user has not ordered anything yet.")
        if order is None:
            raise _not_found()
        return await order_view(session, order, utc_now())


async def follow_order(
    database: Database, user_id: UUID, order_id: str
) -> AsyncGenerator[OrderView]:
    """The order as it is now, and again after each change. Ends when nothing more can happen.

    The database is asked once, and once more after a cancellation. So a page that stays open does
    not keep it awake."""
    # Before the order is read, so that no cancellation gets lost in between.
    with order_signal.watch(order_id) as changed:
        while True:
            changed.clear()
            async with database.for_user(user_id) as session:
                order, items, restaurant = await _load(session, user_id, order_id)
            shown = None
            while not changed.is_set():
                now = utc_now()
                view = _to_view(order, items, restaurant, now)
                # The timer may wake up a moment too early, and then nothing is new.
                if view.status is not shown:
                    shown = view.status
                    yield view
                next_change = lifecycle_of(order).next_change(now)
                if next_change is None:
                    return
                try:
                    async with asyncio.timeout((next_change - now).total_seconds()):
                        await changed.wait()
                except TimeoutError:
                    pass


async def _load(
    session: AsyncSession, user_id: UUID, order_id: str
) -> tuple[Order, Sequence[OrderItem], Restaurant]:
    order = await session.scalar(
        select(Order).where(Order.user_id == user_id, Order.id == order_id)
    )
    if order is None:
        raise _not_found()
    lines = select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.id)
    items = (await session.scalars(lines)).all()
    restaurant = await session.get_one(Restaurant, order.restaurant_id)
    return order, items, restaurant


async def list_orders(
    database: Database, user_id: UUID, limit: int = 10, before: str | None = None
) -> OrderPage:
    """`before` is an order id, so an order placed meanwhile does not shift the pages."""
    query = select(Order).where(Order.user_id == user_id)
    async with database.for_user(user_id) as session:
        if before is not None:
            last = await session.scalar(query.where(Order.id == before))
            if last is None:
                raise _not_found()
            query = query.where(tuple_(Order.placed_at, Order.id) < (last.placed_at, last.id))
        # One more than asked for shows whether there is another page.
        found = (await session.scalars(query.order_by(*NEWEST_FIRST).limit(limit + 1))).all()
        page = found[:limit]
        return OrderPage(
            orders=await _views(session, page, utc_now()),
            next_before=page[-1].id if len(found) > limit else None,
        )


async def cancel_order(database: Database, user_id: UUID, order_id: str) -> OrderView:
    """Works until the kitchen starts. Cancelling twice gives the same cancelled order."""
    async with database.for_user(user_id) as session:
        # The time is read after the lock, so a request that had to wait is judged by the
        # moment it is handled.
        order = await session.scalar(
            select(Order).where(Order.id == order_id, Order.user_id == user_id).with_for_update()
        )
        if order is None:
            raise _not_found()
        now = utc_now()
        lifecycle = lifecycle_of(order)
        if order.cancelled_at is None:
            if not lifecycle.can_cancel(now):
                raise CannotCancelError(
                    f"The order is already {lifecycle.status(now)}. It could only be cancelled "
                    "until the kitchen started.",
                    "Call track_order to see when it arrives.",
                )
            # Another server's clock may run slightly behind the one that placed the order.
            order.cancelled_at = max(now, order.placed_at)
            await session.flush()
        view = await order_view(session, order, now)
    # After the transaction, because whoever hears this reads the order again.
    order_signal.tell(order_id)
    return view
