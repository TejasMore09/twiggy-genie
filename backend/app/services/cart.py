"""The user's cart. Every dish is checked against the user's food rules before it goes in."""

from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Cart, CartItem, Dish, Profile, Restaurant
from app.domain.checkout import second_confirmation_reasons
from app.domain.eta import eta_minutes
from app.domain.guardrails import EatingRules
from app.domain.vocabulary import VegType
from app.services.catalog import (
    Notice,
    RestaurantView,
    food_problems,
    restaurant_fields,
    restaurant_problems,
    travel_to,
)
from app.services.errors import (
    CartRestaurantConflictError,
    DishNotAllowedError,
    DishNotFoundError,
    DishNotInCartError,
    InvalidArgumentError,
    InvalidQuantityError,
    RestaurantClosedError,
)
from app.services.profiles import AllergenWord, eating_rules, load_profile

MAX_QUANTITY = 50


class Mode(StrEnum):
    ADD = "add"
    SET = "set"


class CartChange(BaseModel):
    # A misspelled argument must be an error, not a change the user did not ask for.
    model_config = ConfigDict(extra="forbid")

    dish_id: Annotated[str, Field(description="An id from search_restaurants or get_menu.")]
    quantity: Annotated[
        int | None,
        Field(
            description="1 to 50, or 0 with mode 'set' to remove the dish. Left out, it is 1, or "
            "for a swap the quantity of the dish that is replaced.",
        ),
    ] = None
    mode: Annotated[
        Mode,
        Field(description="'add' adds to what is in the cart. 'set' makes it exactly quantity."),
    ] = Mode.ADD
    replace_dish_id: Annotated[
        str | None,
        Field(description="Swap: a dish in the cart to take out as dish_id goes in."),
    ] = None
    replace_cart: Annotated[
        bool,
        Field(
            description="Remove everything already in the cart first. Only after the user agreed."
        ),
    ] = False
    exclude_allergens: Annotated[
        list[AllergenWord],
        Field(
            max_length=20,
            description="Checked in addition to the allergens in the user's profile.",
        ),
    ] = []


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    line_total: int
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    # Not empty if the profile changed after the dish was added. It must then be removed.
    blocked_reasons: list[Notice]


class DeliveryAddress(BaseModel):
    address_line: str
    locality: str
    city: str


class CartView(BaseModel):
    # None until the first dish is added.
    cart_id: UUID | None
    restaurant: RestaurantView | None
    items: list[CartLine]
    total: int
    currency: str = "INR"
    budget: int | None
    # None for an empty cart, or if the restaurant is in another city.
    eta_minutes: int | None
    delivery_address: DeliveryAddress
    warnings: list[Notice]


def quantities_after(before: Mapping[str, int], change: CartChange) -> dict[str, int]:
    """What the cart should hold, as dish id to quantity. Food rules are checked separately."""
    if change.replace_cart and change.replace_dish_id is not None:
        raise InvalidArgumentError("Use replace_cart or replace_dish_id, not both.")
    after = {} if change.replace_cart else dict(before)
    quantity = change.quantity
    if change.replace_dish_id is not None:
        if change.replace_dish_id not in after:
            raise DishNotInCartError(
                "The dish to replace is not in the cart.", "Call view_cart for the current dishes."
            )
        replaced = after.pop(change.replace_dish_id)
        quantity = replaced if quantity is None else quantity
    if quantity is None:
        quantity = 1

    removing = quantity == 0 and change.mode is Mode.SET and change.replace_dish_id is None
    if not removing and not 1 <= quantity <= MAX_QUANTITY:
        raise InvalidQuantityError(
            f"The quantity must be from 1 to {MAX_QUANTITY}.",
            "To remove a dish, use mode 'set' with quantity 0.",
        )
    if change.mode is Mode.ADD:
        quantity += after.get(change.dish_id, 0)
    if quantity > MAX_QUANTITY:
        raise InvalidQuantityError(
            f"That would make {quantity} of this dish. The most is {MAX_QUANTITY}.",
            "Use mode 'set' to choose the exact quantity.",
        )
    if removing:
        after.pop(change.dish_id, None)
    else:
        after[change.dish_id] = quantity
    return after


def _check_dish(dish: Dish, restaurant: Restaurant, rules: EatingRules) -> None:
    if problems := food_problems(dish, rules):
        raise DishNotAllowedError(
            problems[0].code,
            " ".join(problem.message for problem in problems),
            "This cannot be overridden. Offer a dish from search_restaurants, which returns only "
            "dishes this user may have.",
        )
    if not restaurant.is_open:
        raise RestaurantClosedError(
            "The restaurant is closed.", "Search again. Closed restaurants are left out."
        )


async def _active_cart(session: AsyncSession, user_id: UUID, *, lock: bool = False) -> Cart | None:
    query = select(Cart).where(Cart.user_id == user_id, Cart.status == "active")
    found: Cart | None = await session.scalar(query.with_for_update() if lock else query)
    return found


async def lock_cart(session: AsyncSession, user_id: UUID) -> Cart:
    """The user's cart, created if needed. Changes to one cart wait here for each other."""
    while (cart := await _active_cart(session, user_id, lock=True)) is None:
        # Two requests may both get here. The unique index lets only one row in, and the
        # other request then finds that row.
        await session.execute(
            insert(Cart)
            .values(id=uuid4(), user_id=user_id)
            .on_conflict_do_nothing(
                index_elements=[Cart.user_id], index_where=text("status = 'active'")
            )
        )
    return cart


async def _to_view(
    session: AsyncSession, profile: Profile, rules: EatingRules, cart: Cart | None
) -> CartView:
    restaurant = None
    lines: list[tuple[CartItem, Dish]] = []
    if cart is not None and cart.restaurant_id is not None:
        restaurant = await session.get_one(Restaurant, cart.restaurant_id)
        rows = await session.execute(
            select(CartItem, Dish)
            .join(Dish, Dish.id == CartItem.dish_id)
            .where(CartItem.cart_id == cart.id)
            .order_by(CartItem.id)
        )
        lines = [(item, dish) for item, dish in rows]

    total_paise = sum(item.quantity * dish.price_paise for item, dish in lines)
    travel = travel_to(restaurant, profile) if restaurant else None
    warnings: list[Notice] = []
    if restaurant is not None:
        warnings = restaurant_problems(restaurant, profile) + [
            Notice(code=reason.code, message=reason.message)
            for reason in second_confirmation_reasons(total_paise, profile.budget_paise, rules)
        ]
    return CartView(
        cart_id=cart.id if cart else None,
        restaurant=RestaurantView(**restaurant_fields(restaurant, profile)) if restaurant else None,
        items=[
            CartLine(
                dish_id=dish.id,
                name=dish.name,
                quantity=item.quantity,
                unit_price=dish.price_paise // 100,
                line_total=item.quantity * dish.price_paise // 100,
                veg_type=VegType(dish.veg_type),
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish.allergens,
                prep_minutes=dish.prep_minutes,
                blocked_reasons=food_problems(dish, rules),
            )
            for item, dish in lines
        ],
        total=total_paise // 100,
        budget=profile.budget_paise // 100 if profile.budget_paise else None,
        eta_minutes=None
        if travel is None
        else eta_minutes([dish.prep_minutes for _, dish in lines], travel),
        delivery_address=DeliveryAddress(
            address_line=profile.address_line, locality=profile.locality, city=profile.city
        ),
        warnings=warnings,
    )


async def view_cart(database: Database, user_id: UUID) -> CartView:
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        cart = await _active_cart(session, user_id)
        return await _to_view(session, profile, eating_rules(profile), cart)


async def change_cart(database: Database, user_id: UUID, change: CartChange) -> CartView:
    """Add, set, remove or swap one dish. If anything is wrong, the cart stays as it was."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        # The reply uses these rules too, so a dish already in the cart that breaks a limit
        # stated in this request is marked as well.
        rules = eating_rules(profile).also_avoiding(change.exclude_allergens)
        dish = await session.get(Dish, change.dish_id)
        if dish is None:
            raise DishNotFoundError(
                "There is no dish with this id.", "Use an id from search_restaurants or get_menu."
            )

        cart = await lock_cart(session, user_id)
        in_cart = await session.scalars(select(CartItem).where(CartItem.cart_id == cart.id))
        items = {item.dish_id: item for item in in_cart}
        after = quantities_after({key: item.quantity for key, item in items.items()}, change)

        # A dish can always be taken out, even if it is no longer allowed.
        if dish.id in after:
            _check_dish(dish, await session.get_one(Restaurant, dish.restaurant_id), rules)
            if len(after) > 1 and cart.restaurant_id != dish.restaurant_id:
                raise CartRestaurantConflictError(
                    "The cart has dishes from another restaurant, and an order can only be from "
                    "one.",
                    "Ask the user whether to empty the cart. If they agree, call add_to_cart "
                    "again with replace_cart=true.",
                )
            cart.restaurant_id = dish.restaurant_id
        elif not after:
            cart.restaurant_id = None

        for dish_id, item in items.items():
            if dish_id not in after:
                await session.delete(item)
        for dish_id, quantity in after.items():
            if dish_id in items:
                items[dish_id].quantity = quantity
            else:
                session.add(
                    CartItem(cart_id=cart.id, user_id=user_id, dish_id=dish_id, quantity=quantity)
                )
        await session.flush()
        return await _to_view(session, profile, rules, cart)
