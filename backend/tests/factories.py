"""Rows for database tests."""

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text

from app.db.engine import Database
from app.db.models import (
    Address,
    Base,
    Cart,
    CartItem,
    ChatMessage,
    ChatSession,
    DishRating,
    GroupItem,
    GroupOrder,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderRating,
    Profile,
    User,
)

NOW = datetime.now(UTC)


def profile(user_id: UUID, **changes: Any) -> Profile:
    values: dict[str, Any] = {
        "display_name": "Test User",
        "diet": "veg",
        "city": "Bengaluru",
        "locality": "City centre",
        "address_line": "MG Road",
        "lat": 12.97,
        "lng": 77.59,
    }
    return Profile(user_id=user_id, **(values | changes))


def confirmation(user_id: UUID, cart_id: UUID, **changes: Any) -> OrderConfirmation:
    values: dict[str, Any] = {
        "id": f"conf_{uuid4().hex}",
        "cart_hash": "hash",
        "subtotal_paise": 34300,
        "discount_paise": 0,
        "total_paise": 34300,
        "payment_method": "pay_on_delivery",
        "stage": 1,
        "expires_at": NOW + timedelta(minutes=10),
    }
    return OrderConfirmation(user_id=user_id, cart_id=cart_id, **(values | changes))


def order(user_id: UUID, confirmation_id: str) -> Order:
    return Order(
        id=f"ord_{uuid4().hex}",
        user_id=user_id,
        restaurant_id="R001",
        confirmation_id=confirmation_id,
        subtotal_paise=34300,
        discount_paise=0,
        total_paise=34300,
        payment_method="pay_on_delivery",
        address_snapshot={"line": "MG Road"},
        prep_minutes=10,
        travel_minutes=20,
        sim_speed=6,
        placed_at=NOW,
    )


async def create_user(database: Database) -> UUID:
    user_id = uuid4()
    async with database.for_user(user_id) as session:
        session.add(User(id=user_id, is_eval=True))
        await session.flush()
        session.add(profile(user_id))
    return user_id


async def create_user_with_history(database: Database) -> UUID:
    """A user who owns one row in every user-owned table."""
    user_id = await create_user(database)
    cart = Cart(id=uuid4(), user_id=user_id, restaurant_id="R001")
    preview = confirmation(user_id, cart.id)
    placed = order(user_id, preview.id)
    chat = ChatSession(id=uuid4(), user_id=user_id)
    rows: list[Base] = [
        Address(
            user_id=user_id,
            label="Home",
            address_line="MG Road",
            locality="City centre",
            city="Bengaluru",
            lat=12.97,
            lng=77.59,
        ),
        cart,
        CartItem(cart_id=cart.id, user_id=user_id, dish_id="D0001", quantity=1),
        preview,
        placed,
        OrderItem(
            order_id=placed.id,
            user_id=user_id,
            dish_id="D0001",
            dish_name="Mysore Masala Dosa",
            quantity=1,
            unit_price_paise=34300,
        ),
        OrderRating(order_id=placed.id, user_id=user_id, stars=4),
        DishRating(order_id=placed.id, dish_id="D0001", user_id=user_id, liked=True),
        chat,
        ChatMessage(session_id=chat.id, user_id=user_id, role="user", content="hi"),
    ]
    async with database.for_user(user_id) as session:
        for row in rows:
            session.add(row)
            await session.flush()
        group = GroupOrder(
            id=uuid4(),
            user_id=user_id,
            restaurant_id="R001",
            code=uuid4().hex,
            diet="veg",
            allergens=[],
            unverified_allergens=[],
            expires_at=NOW + timedelta(hours=3),
        )
        session.add(group)
        await session.flush()
        # The only way to become a member.
        await session.execute(text("SELECT join_group(:code)"), {"code": group.code})
        session.add(GroupItem(group_id=group.id, user_id=user_id, dish_id="D0001", quantity=1))
    return user_id
