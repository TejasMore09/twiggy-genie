"""The user's cart. Every dish is checked against the user's food rules before it goes in."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Cart, CartItem, Dish, Offer, Profile, Restaurant
from app.domain.checkout import Reason, rupees, second_confirmation_reasons
from app.domain.eta import eta_minutes
from app.domain.guardrails import EatingRules
from app.domain.pricing import Bill, bill, discount_paise, missing_paise
from app.domain.vocabulary import VegType
from app.services.catalog import (
    Notice,
    OfferView,
    RestaurantView,
    food_problems,
    offer_fields,
    restaurant_fields,
    restaurant_problems,
    travel_to,
)
from app.services.clock import utc_now
from app.services.demo import CART_KEPT_FOR, is_demo
from app.services.errors import (
    CartEmptyError,
    CartRestaurantConflictError,
    DishNotAllowedError,
    DishNotFoundError,
    DishNotInCartError,
    InvalidArgumentError,
    InvalidQuantityError,
    OfferNotApplicableError,
    OfferNotFoundError,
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


class CartOffer(OfferView):
    # False if the cart is too small. The offer then gives nothing.
    applies: bool
    missing_amount: int
    # What it takes off this cart, or would take off.
    discount: int


class CartView(BaseModel):
    # None until the first dish is added.
    cart_id: UUID | None
    restaurant: RestaurantView | None
    items: list[CartLine]
    subtotal: int
    discount: int
    # What the user pays.
    total: int
    # The offer the user chose, and the ones they could choose.
    offer: CartOffer | None
    available_offers: list[CartOffer]
    currency: str = "INR"
    budget: int | None
    # None for an empty cart, or if the restaurant is in another city.
    eta_minutes: int | None
    delivery_address: DeliveryAddress
    warnings: list[Notice]


def quantities_after(before: Mapping[str, int], change: CartChange) -> dict[str, int]:
    """What the cart should hold, as dish id to quantity. Food rules are checked separately."""
    if change.replace_cart and change.replace_dish_id is not None:
        raise InvalidArgumentError(
            "Use replace_cart or replace_dish_id, not both.",
            "Send replace_cart to start over, or replace_dish_id to swap one dish.",
        )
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


async def _find_cart(session: AsyncSession, user_id: UUID, lock: bool) -> Cart | None:
    query = select(Cart).where(Cart.user_id == user_id, Cart.status == "active")
    if lock:
        # After waiting for another request, its changes have to be seen.
        query = query.with_for_update().execution_options(populate_existing=True)
    found: Cart | None = await session.scalar(query)
    return found


def _is_left_behind(cart: Cart | None) -> bool:
    return (
        cart is not None
        and cart.restaurant_id is not None
        and utc_now() - cart.changed_at > CART_KEPT_FOR
    )


async def active_cart(session: AsyncSession, user_id: UUID, *, lock: bool = False) -> Cart | None:
    """Lock it to change or preview it. That also counts as using the cart.

    In a demo account the next visitor must not find the dishes of the last one, so a cart that
    nobody used for a while is emptied here, where every request passes."""
    cart = await _find_cart(session, user_id, lock)
    if _is_left_behind(cart) and await is_demo(session, user_id):
        # Someone else may have used it a moment ago, so look again with the lock.
        cart = await _find_cart(session, user_id, lock=True)
        if cart is not None and _is_left_behind(cart):
            await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
            move_to(cart, None)
    if cart is not None and lock:
        cart.changed_at = utc_now()
    return cart


async def lock_cart(session: AsyncSession, user_id: UUID) -> Cart:
    """The user's cart, created if needed. Changes to one cart wait here for each other."""
    while (cart := await active_cart(session, user_id, lock=True)) is None:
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


@dataclass(frozen=True)
class CartContents:
    """A cart as it is stored, with everything needed to price and check it."""

    cart: Cart | None
    restaurant: Restaurant | None
    lines: list[tuple[CartItem, Dish]]
    profile: Profile
    rules: EatingRules

    @property
    def offer(self) -> Offer | None:
        """The one the user chose. The database lets a cart point only at its restaurant's."""
        is_chosen = self.cart is not None and self.cart.offer_code is not None
        return self.restaurant.offer if self.restaurant and is_chosen else None

    @property
    def bill(self) -> Bill:
        return bill(((item.quantity, dish.price_paise) for item, dish in self.lines), self.offer)

    def _view_offer(self, offer: Offer) -> CartOffer:
        subtotal, missing = self.bill.subtotal_paise, self.missing_for(offer)
        return CartOffer(
            **offer_fields(offer),
            applies=missing == 0,
            missing_amount=missing // 100,
            discount=discount_paise(subtotal, offer) // 100,
        )

    def missing_for(self, offer: Offer) -> int:
        """In paise."""
        return missing_paise(self.bill.subtotal_paise, offer)

    @property
    def prep_minutes(self) -> list[int]:
        return [dish.prep_minutes for _, dish in self.lines]

    @property
    def travel(self) -> int | None:
        """None for an empty cart, or if the restaurant is in another city."""
        return travel_to(self.restaurant, self.profile) if self.restaurant else None

    @property
    def second_confirmation_reasons(self) -> list[Reason]:
        return second_confirmation_reasons(
            self.bill.total_paise, self.profile.budget_paise, self.rules
        )

    def view(self) -> CartView:
        profile, restaurant = self.profile, self.restaurant
        travel = self.travel
        there = restaurant.offer if restaurant else None
        warnings: list[Notice] = []
        if restaurant is not None:
            warnings = restaurant_problems(restaurant, profile) + [
                Notice(code=reason.code, message=reason.message)
                for reason in self.second_confirmation_reasons
            ]
        return CartView(
            cart_id=self.cart.id if self.cart else None,
            restaurant=RestaurantView(**restaurant_fields(restaurant, profile))
            if restaurant
            else None,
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
                    blocked_reasons=food_problems(dish, self.rules),
                )
                for item, dish in self.lines
            ],
            subtotal=self.bill.subtotal_paise // 100,
            discount=self.bill.discount_paise // 100,
            total=self.bill.total_paise // 100,
            offer=self._view_offer(self.offer) if self.offer else None,
            available_offers=[self._view_offer(there)] if there and not self.offer else [],
            budget=profile.budget_paise // 100 if profile.budget_paise else None,
            eta_minutes=None if travel is None else eta_minutes(self.prep_minutes, travel),
            delivery_address=DeliveryAddress(
                address_line=profile.address_line, locality=profile.locality, city=profile.city
            ),
            warnings=warnings,
        )


async def load_contents(
    session: AsyncSession, profile: Profile, rules: EatingRules, cart: Cart | None
) -> CartContents:
    if cart is None or cart.restaurant_id is None:
        return CartContents(cart, None, [], profile, rules)
    rows = await session.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.id)
    )
    restaurant = await session.get_one(Restaurant, cart.restaurant_id)
    return CartContents(cart, restaurant, [(item, dish) for item, dish in rows], profile, rules)


async def view_cart(database: Database, user_id: UUID) -> CartView:
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        cart = await active_cart(session, user_id)
        return (await load_contents(session, profile, eating_rules(profile), cart)).view()


def move_to(cart: Cart, restaurant_id: str | None) -> None:
    if cart.restaurant_id != restaurant_id:
        # An offer goes with the cart it was chosen for.
        cart.offer_code = None
        cart.restaurant_id = restaurant_id


async def store_quantities(
    session: AsyncSession, cart: Cart, items: Mapping[str, CartItem], after: Mapping[str, int]
) -> None:
    """Makes the cart hold exactly `after`. `items` are the rows it has now, by dish id."""
    for dish_id, item in items.items():
        if dish_id not in after:
            await session.delete(item)
    for dish_id, quantity in after.items():
        if dish_id in items:
            items[dish_id].quantity = quantity
        else:
            session.add(
                CartItem(cart_id=cart.id, user_id=cart.user_id, dish_id=dish_id, quantity=quantity)
            )
    await session.flush()


def choose_offer(contents: CartContents, code: str | None) -> None:
    """The only place where a cart gets an offer, and it takes a user's choice (D7)."""
    cart, restaurant = contents.cart, contents.restaurant
    if code is None:
        if cart is not None:
            cart.offer_code = None
        return
    if cart is None or restaurant is None or not contents.lines:
        raise CartEmptyError("The cart is empty.", "Add a dish with add_to_cart first.")
    offer = restaurant.offer
    if offer is None or offer.code != code.strip().upper():
        raise OfferNotFoundError(
            "The restaurant in the cart has no offer with this code.",
            "Use a code from offer or available_offers in the cart.",
        )
    if missing := contents.missing_for(offer):
        raise OfferNotApplicableError(
            f"This offer needs {rupees(missing)} more in the cart.",
            "Add a dish with add_to_cart, or go on without the offer.",
        )
    cart.offer_code = offer.code


async def set_offer(database: Database, user_id: UUID, code: str | None) -> CartView:
    """Use an offer, or none."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        cart = await active_cart(session, user_id, lock=True)
        contents = await load_contents(session, profile, eating_rules(profile), cart)
        choose_offer(contents, code)
        return contents.view()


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
            move_to(cart, dish.restaurant_id)
        elif not after:
            move_to(cart, None)

        await store_quantities(session, cart, items, after)
        return (await load_contents(session, profile, rules, cart)).view()
