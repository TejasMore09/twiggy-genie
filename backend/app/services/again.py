"""Ordering something again: an old order, or what the user usually has.

Both start from old orders, but follow today's menu, prices and food rules.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from uuid import UUID

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import CartItem, Dish, Order, OrderItem, Restaurant
from app.domain.lifecycle import OrderStatus
from app.domain.usual import PastOrder, usual_of
from app.services.cart import CartView, load_contents, lock_cart, move_to, store_quantities
from app.services.catalog import food_problems, restaurant_problems
from app.services.clock import utc_now
from app.services.errors import (
    CartRestaurantConflictError,
    OrderNotFoundError,
    OutOfDeliveryAreaError,
    RestaurantClosedError,
)
from app.services.orders import NEWEST_FIRST, lifecycle_of
from app.services.profiles import eating_rules, load_profile
from app.services.ratings import load_taste

# A habit shows in the latest orders. Older ones would only make this slower.
ORDERS_CONSIDERED = 50


class ReorderInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Gives up a cart of another restaurant. Only after the user agreed.
    replace_cart: bool = False


class SkippedDish(BaseModel):
    name: str
    reason: str


class ReorderView(BaseModel):
    cart: CartView
    # Dishes of the old order that the user may not have today.
    skipped: list[SkippedDish]


@dataclass(frozen=True)
class UsualDish:
    dish_id: str
    name: str
    quantity: int


@dataclass(frozen=True)
class Usual:
    restaurant_id: str
    restaurant: str
    dishes: list[UsualDish]


async def reorder(
    database: Database, user_id: UUID, order_id: str, data: ReorderInput
) -> ReorderView:
    """Puts the dishes of an old order in the cart, each in the old quantity. Doing it twice
    changes nothing more, and other dishes of this restaurant stay in the cart."""
    async with database.for_user(user_id) as session:
        order = await session.scalar(
            select(Order).where(Order.id == order_id, Order.user_id == user_id)
        )
        if order is None:
            raise OrderNotFoundError("There is no order with this id.")
        profile = await load_profile(session, user_id)
        rules = eating_rules(profile)
        restaurant = await session.get_one(Restaurant, order.restaurant_id)
        for problem in restaurant_problems(restaurant, profile):
            is_closed = problem.code == RestaurantClosedError.code
            raise (RestaurantClosedError if is_closed else OutOfDeliveryAreaError)(problem.message)

        rows = await session.execute(
            select(OrderItem.quantity, Dish)
            .join(Dish, Dish.id == OrderItem.dish_id)
            .where(OrderItem.order_id == order.id)
            .order_by(OrderItem.id)
        )
        wanted: dict[str, int] = {}
        skipped: list[SkippedDish] = []
        for quantity, dish in rows:
            if problems := food_problems(dish, rules):
                reason = " ".join(problem.message for problem in problems)
                skipped.append(SkippedDish(name=dish.name, reason=reason))
            else:
                wanted[dish.id] = quantity

        cart = await lock_cart(session, user_id)
        if wanted:
            in_cart = await session.scalars(select(CartItem).where(CartItem.cart_id == cart.id))
            items = {item.dish_id: item for item in in_cart}
            is_elsewhere = bool(items) and cart.restaurant_id != restaurant.id
            if is_elsewhere and not data.replace_cart:
                raise CartRestaurantConflictError(
                    "The cart has dishes from another restaurant, and an order can only be from "
                    "one.",
                    "Ask the user whether to empty the cart. If they agree, send replace_cart.",
                )
            kept = (
                {}
                if data.replace_cart
                else {dish_id: item.quantity for dish_id, item in items.items()}
            )
            move_to(cart, restaurant.id)
            await store_quantities(session, cart, items, kept | wanted)
        contents = await load_contents(session, profile, rules, cart)
        return ReorderView(cart=contents.view(), skipped=skipped)


async def find_usual(database: Database, user_id: UUID, avoid: Iterable[str] = ()) -> Usual | None:
    """Only dishes that the user can order right now. `avoid` are allergens said in a chat."""
    async with database.for_user(user_id) as session:
        latest = select(Order).where(Order.user_id == user_id, Order.cancelled_at.is_(None))
        now = utc_now()
        orders = [
            order
            for order in await session.scalars(
                latest.order_by(*NEWEST_FIRST).limit(ORDERS_CONSIDERED)
            )
            if lifecycle_of(order).status(now) is OrderStatus.DELIVERED
        ]
        if len(orders) < 2:
            return None
        past = await _with_dishes(session, orders)
        profile = await load_profile(session, user_id)
        rules = eating_rules(profile).also_avoiding(avoid)
        places = {
            place.id: place
            for place in await session.scalars(
                select(Restaurant).where(Restaurant.id.in_({order.restaurant_id for order in past}))
            )
            if not restaurant_problems(place, profile)
        }
        menu = {
            dish.id: dish
            for dish in await session.scalars(
                select(Dish).where(Dish.id.in_({d for order in past for d in order.dishes}))
            )
            if dish.restaurant_id in places and not food_problems(dish, rules)
        }
        found = usual_of(past, menu.keys(), await load_taste(session, user_id))
    if found is None:
        return None
    restaurant_id, quantities = found
    dishes = [UsualDish(dish_id, menu[dish_id].name, n) for dish_id, n in quantities.items()]
    return Usual(restaurant_id, places[restaurant_id].name, dishes)


async def _with_dishes(session: AsyncSession, orders: Iterable[Order]) -> list[PastOrder]:
    dishes: Mapping[str, dict[str, int]] = {order.id: {} for order in orders}
    items = select(OrderItem).where(OrderItem.order_id.in_(dishes)).order_by(OrderItem.id)
    for item in await session.scalars(items):
        dishes[item.order_id][item.dish_id] = item.quantity
    return [PastOrder(order.restaurant_id, dishes[order.id]) for order in orders]
