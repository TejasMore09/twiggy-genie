"""Preview an order, and place it. See DESIGN.md section 5.

An order can only come from a confirmation, and a confirmation only from a preview. Placing
checks everything again in one transaction, because the cart, the profile and the restaurant
may all have changed since the user looked.
"""

import secrets
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Cart, Order, OrderConfirmation, OrderItem
from app.domain.cart_hash import CartSnapshot, cart_hash
from app.domain.checkout import Reason, rupees
from app.domain.vocabulary import PaymentMethod
from app.services import signals
from app.services.cart import (
    CartContents,
    CartView,
    DeliveryAddress,
    active_cart,
    choose_offer,
    load_contents,
)
from app.services.catalog import Notice, food_problems
from app.services.clock import utc_now
from app.services.errors import (
    CartChangedError,
    CartEmptyError,
    ConfirmationExpiredError,
    ConfirmationInvalidError,
    DishNotAllowedError,
    MaxTotalExceededError,
    OutOfDeliveryAreaError,
    RestaurantClosedError,
)
from app.services.groups import mark_ordered
from app.services.orders import PAYMENT_NOTE, OrderView, order_view
from app.services.profiles import eating_rules, load_profile

CONFIRMATION_LIFETIME = timedelta(minutes=10)
NO_OFFER = "none"
PREVIEW_AGAIN = "Call preview_order again and show the user the new preview."


class PreviewView(BaseModel):
    confirmation_id: str
    expires_at: datetime
    cart: CartView
    total: int
    eta_minutes: int
    delivery_address: DeliveryAddress
    payment_method: PaymentMethod
    payment_note: str = PAYMENT_NOTE
    # If true, the first place_order call will not place the order but ask once more.
    needs_second_confirmation: bool
    reasons: list[Notice]
    message: str


class PlaceResult(BaseModel):
    status: Literal["placed", "reconfirmation_required"]
    message: str
    order: OrderView | None = None
    # True if this confirmation had already been used, and `order` is the order it placed then.
    idempotent_replay: bool = False
    # Set if the user has to be asked again. This is the id for the next call.
    confirmation_id: str | None = None
    expires_at: datetime | None = None
    total: int | None = None
    payment_method: PaymentMethod | None = None
    reasons: list[Notice] = []


def _notices(reasons: list[Reason]) -> list[Notice]:
    return [Notice(code=reason.code, message=reason.message) for reason in reasons]


def _check_can_be_ordered(contents: CartContents) -> tuple[Cart, int]:
    """The cart and the travel time, if every rule allows the order."""
    cart, restaurant, travel = contents.cart, contents.restaurant, contents.travel
    if cart is None or restaurant is None or not contents.lines:
        raise CartEmptyError("The cart is empty.", "Add a dish with add_to_cart first.")
    # Dishes are named by id, because a dish name is outside text.
    blocked = [
        (dish.id, problem)
        for _, dish in contents.lines
        for problem in food_problems(dish, contents.rules)
    ]
    if blocked:
        raise DishNotAllowedError(
            blocked[0][1].code,
            " ".join(f"{dish_id}: {problem.message}" for dish_id, problem in blocked),
            "This cannot be overridden. Remove the dish: add_to_cart with mode 'set' and "
            "quantity 0.",
        )
    if not restaurant.is_open:
        raise RestaurantClosedError(
            "The restaurant is closed.", "Search again. Closed restaurants are left out."
        )
    if travel is None:
        raise OutOfDeliveryAreaError(
            f"The restaurant is in {restaurant.city}, but the user's address is in "
            f"{contents.profile.city}.",
            "Search again without a city to see what can be delivered.",
        )
    return cart, travel


def _hash(cart: Cart, contents: CartContents) -> str:
    profile = contents.profile
    return cart_hash(
        CartSnapshot(
            cart_id=str(cart.id),
            restaurant_id=str(cart.restaurant_id),
            lines=[(dish.id, item.quantity, dish.price_paise) for item, dish in contents.lines],
            offer_code=cart.offer_code,
            discount_paise=contents.bill.discount_paise,
            address_line=profile.address_line,
            locality=profile.locality,
            city=profile.city,
            lat=profile.lat,
            lng=profile.lng,
            rules=contents.rules,
        )
    )


async def preview_order(
    database: Database,
    user_id: UUID,
    max_total: int | None = None,
    payment_method: PaymentMethod | None = None,
    offer_code: str | None = None,
) -> PreviewView:
    """What would be ordered, and the confirmation id that place_order needs.

    Without a payment method, the one from the user's profile is used. Without an offer code, the
    choice of the cart stays as it is, and the code "none" takes the offer off."""
    async with database.for_user(user_id) as session:
        # Locked, so that the preview and its hash describe the same moment.
        cart = await active_cart(session, user_id, lock=True)
        profile = await load_profile(session, user_id)
        payment_method = payment_method or PaymentMethod(profile.payment_preference)
        contents = await load_contents(session, profile, eating_rules(profile), cart)
        cart, travel = _check_can_be_ordered(contents)
        if offer_code is not None:
            choose_offer(contents, None if offer_code.strip().lower() == NO_OFFER else offer_code)
        bill = contents.bill
        if max_total is not None and bill.total_paise > max_total * 100:
            raise MaxTotalExceededError(
                f"Total {rupees(bill.total_paise)} is above the limit of "
                f"{rupees(max_total * 100)}.",
                "Offer a cheaper dish or a smaller quantity. Do not raise the limit yourself.",
            )

        reasons = contents.second_confirmation_reasons
        confirmation = OrderConfirmation(
            id=f"conf_{secrets.token_hex(12)}",
            user_id=user_id,
            cart_id=cart.id,
            cart_hash=_hash(cart, contents),
            offer_code=cart.offer_code if bill.discount_paise else None,
            subtotal_paise=bill.subtotal_paise,
            discount_paise=bill.discount_paise,
            total_paise=bill.total_paise,
            payment_method=payment_method,
            stage=1,
            reasons=[reason.code for reason in reasons],
            expires_at=utc_now() + CONFIRMATION_LIFETIME,
        )
        session.add(confirmation)
        view = contents.view()
        return PreviewView(
            confirmation_id=confirmation.id,
            expires_at=confirmation.expires_at,
            cart=view,
            total=view.total,
            eta_minutes=max(contents.prep_minutes) + travel,
            delivery_address=view.delivery_address,
            payment_method=payment_method,
            needs_second_confirmation=bool(reasons),
            reasons=_notices(reasons),
            message="Nothing is ordered yet. Show the user this preview. Only if they say yes, "
            f"call place_order with confirmation_id {confirmation.id}.",
        )


def _ask_again(
    session: AsyncSession, first: OrderConfirmation, reasons: list[Reason], now: datetime
) -> PlaceResult:
    """A normal result, not an error. The message alone tells any client what to do next."""
    second = OrderConfirmation(
        id=f"conf_{secrets.token_hex(12)}",
        user_id=first.user_id,
        cart_id=first.cart_id,
        cart_hash=first.cart_hash,
        offer_code=first.offer_code,
        subtotal_paise=first.subtotal_paise,
        discount_paise=first.discount_paise,
        total_paise=first.total_paise,
        payment_method=first.payment_method,
        stage=2,
        parent_id=first.id,
        reasons=[reason.code for reason in reasons],
        expires_at=now + CONFIRMATION_LIFETIME,
    )
    session.add(second)
    why = " ".join(reason.message for reason in reasons)
    return PlaceResult(
        status="reconfirmation_required",
        message=f"Not placed yet. {why} Ask the user to confirm, then call place_order with "
        f"confirmation_id {second.id}.",
        confirmation_id=second.id,
        expires_at=second.expires_at,
        total=second.total_paise // 100,
        payment_method=PaymentMethod(second.payment_method),
        reasons=_notices(reasons),
    )


async def place_order(
    database: Database, user_id: UUID, confirmation_id: str, sim_speed: int
) -> PlaceResult:
    async with database.for_user(user_id) as session:
        # The lock makes a second call with the same id wait here. It then finds the
        # confirmation used and returns the order that the first call placed.
        confirmation = await session.scalar(
            select(OrderConfirmation)
            .where(OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == user_id)
            .with_for_update()
        )
        if confirmation is None:
            raise ConfirmationInvalidError(
                "There is no confirmation with this id.",
                "Call preview_order, show the user the preview, and use the id it returns.",
            )
        if confirmation.consumed_at is not None:
            placed = await session.scalars(
                select(Order).where(Order.confirmation_id == confirmation.id)
            )
            return PlaceResult(
                status="placed",
                message="This order was already placed. Nothing was ordered twice.",
                order=await order_view(session, placed.one(), utc_now()),
                idempotent_replay=True,
            )

        # A cart change that is already running finishes first, and later ones wait.
        carts = await session.scalars(
            select(Cart).where(Cart.id == confirmation.cart_id).with_for_update()
        )
        cart = carts.one()
        now = utc_now()
        if now >= confirmation.expires_at:
            raise ConfirmationExpiredError("This confirmation has expired.", PREVIEW_AGAIN)
        if cart.status != "active":
            raise CartChangedError(
                "This cart was already ordered with another confirmation.",
                "Call track_order to see the order.",
            )
        profile = await load_profile(session, user_id)
        contents = await load_contents(session, profile, eating_rules(profile), cart)
        if _hash(cart, contents) != confirmation.cart_hash:
            raise CartChangedError(
                "The cart, a price, the offer, the address or the food rules changed after the "
                "preview.",
                PREVIEW_AGAIN,
            )
        cart, travel = _check_can_be_ordered(contents)

        reasons = contents.second_confirmation_reasons
        # A second-stage confirmation only covers the reasons the user was told about.
        accepted = set(confirmation.reasons) if confirmation.stage == 2 else set()
        if any(reason.code not in accepted for reason in reasons):
            return _ask_again(session, confirmation, reasons, now)

        order = Order(
            id=f"ord_{secrets.token_hex(8)}",
            user_id=user_id,
            restaurant_id=cart.restaurant_id,
            confirmation_id=confirmation.id,
            offer_code=confirmation.offer_code,
            subtotal_paise=confirmation.subtotal_paise,
            discount_paise=confirmation.discount_paise,
            total_paise=confirmation.total_paise,
            payment_method=confirmation.payment_method,
            address_snapshot={
                "address_line": profile.address_line,
                "locality": profile.locality,
                "city": profile.city,
            },
            prep_minutes=max(contents.prep_minutes),
            travel_minutes=travel,
            sim_speed=sim_speed,
            placed_at=now,
        )
        session.add(order)
        await session.flush()
        session.add_all(
            OrderItem(
                order_id=order.id,
                user_id=user_id,
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=item.quantity,
                unit_price_paise=dish.price_paise,
            )
            for item, dish in contents.lines
        )
        confirmation.consumed_at = now
        cart.status = "ordered"
        await session.flush()
        ordered_groups = await mark_ordered(session, cart)
        result = PlaceResult(
            status="placed",
            message="The order is placed. It can be cancelled until the kitchen starts.",
            order=await order_view(session, order, now),
        )
    # After the transaction, because whoever hears this reads the group again.
    for group_id in ordered_groups:
        signals.tell(str(group_id))
    return result
