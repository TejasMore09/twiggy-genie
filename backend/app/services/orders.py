"""A placed order, as the web app and the MCP tools show it."""

from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Order, OrderItem, Restaurant
from app.domain.lifecycle import Lifecycle, OrderStatus, simulation_note
from app.domain.vocabulary import PaymentMethod
from app.services.cart import DeliveryAddress

PAYMENT_NOTE = "Demo: no real payment is taken."


class OrderRestaurant(BaseModel):
    id: str
    name: str
    cuisine: str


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


async def order_view(session: AsyncSession, order: Order, now: datetime) -> OrderView:
    restaurant = await session.get_one(Restaurant, order.restaurant_id)
    items = await session.scalars(
        select(OrderItem).where(OrderItem.order_id == order.id).order_by(OrderItem.id)
    )
    lifecycle = Lifecycle(
        placed_at=order.placed_at,
        prep_minutes=order.prep_minutes,
        travel_minutes=order.travel_minutes,
        sim_speed=order.sim_speed,
        cancelled_at=order.cancelled_at,
    )
    return OrderView(
        id=order.id,
        status=lifecycle.status(now),
        restaurant=OrderRestaurant(
            id=restaurant.id, name=restaurant.name, cuisine=restaurant.cuisine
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
        payment_method=PaymentMethod(order.payment_method),
        delivery_address=DeliveryAddress(**order.address_snapshot),
        placed_at=order.placed_at,
        eta_minutes=order.prep_minutes + order.travel_minutes,
        minutes_remaining=lifecycle.minutes_remaining(now),
        timeline=[TimelineStep(status=step.status, at=step.at) for step in lifecycle.timeline],
        can_cancel=lifecycle.can_cancel(now),
        cancel_before=lifecycle.cancel_before,
        simulation_speed=order.sim_speed,
        simulation_note=simulation_note(order.sim_speed),
    )
