"""Group orders: friends choose dishes from one restaurant, and the host orders them.

A friend never touches the host's cart. What the friends choose lives in `group_items`, and when
the host closes the group, the host's own request puts it into the cart, checked once more. From
there on it is an ordinary order with a preview and a yes.

Every query here runs as the user who asks, so the policies of migration 0009 decide what is
found. The checks in this file only give better answers.
"""

import asyncio
import secrets
from collections.abc import AsyncGenerator, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Cart, CartItem, Dish, GroupItem, GroupMember, GroupOrder, Restaurant
from app.domain.guardrails import EatingRules
from app.domain.vocabulary import Allergen, Diet, GroupStatus
from app.services import signals
from app.services.again import SkippedDish
from app.services.cart import (
    MAX_QUANTITY,
    CartView,
    load_contents,
    lock_cart,
    move_to,
    store_quantities,
)
from app.services.catalog import (
    DishView,
    Listing,
    Notice,
    food_problems,
    restaurant_problems,
    unverified_warnings,
)
from app.services.clock import utc_now
from app.services.errors import (
    CartEmptyError,
    CartRestaurantConflictError,
    DishNotAllowedError,
    DishNotFoundError,
    ForbiddenError,
    GroupAlreadyOpenError,
    GroupClosedError,
    GroupFullError,
    NotFoundError,
    OutOfDeliveryAreaError,
    RestaurantClosedError,
    RestaurantNotFoundError,
)
from app.services.profiles import eating_rules, load_profile
from app.services.ratings import load_taste

OPEN_FOR = timedelta(hours=3)
# Without a prefix that would shorten what has to be guessed: 128 random bits.
CODE_BYTES = 16
DIET_NAMES = {
    Diet.VEG: "Vegetarian",
    Diet.EGGETARIAN: "Eggetarian",
    Diet.JAIN: "Jain",
    Diet.NONVEG: "Any food",
}


class GroupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    restaurant_id: str


class JoinInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Annotated[str, Field(max_length=100)]


class GroupItemInput(BaseModel):
    """There is no user in it: everybody changes only their own dishes."""

    model_config = ConfigDict(extra="forbid")

    dish_id: str
    # 0 takes the dish out.
    quantity: Annotated[int, Field(ge=0, le=MAX_QUANTITY)]


class CloseInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Gives up a cart of another restaurant. Only after the user agreed.
    replace_cart: bool = False


class GroupRestaurant(BaseModel):
    """Without a distance, because a friend would see the one from their own address."""

    id: str
    name: str
    cuisine: str
    city: str


class GroupLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    line_total: int


class GroupPerson(BaseModel):
    """Only a first name. Ids of users never leave the server."""

    name: str
    is_you: bool
    is_host: bool
    items: list[GroupLine]
    total: int


class GroupView(BaseModel):
    """What every member sees. It has nothing of the host but the first name and the food rules,
    and the host is told so before the group begins."""

    id: UUID
    restaurant: GroupRestaurant
    host_name: str
    is_host: bool
    status: GroupStatus
    rules_text: str
    warnings: list[Notice]
    members: list[GroupPerson]
    total: int
    expires_at: datetime
    # Only for the host, who shares the link.
    code: str | None


class GroupSummary(BaseModel):
    id: UUID
    restaurant: str
    host_name: str
    is_host: bool
    status: GroupStatus


class GroupMenu(BaseModel):
    # `blocked_reasons` holds the rules of the group and those of the user who asks.
    dishes: list[DishView]


class GroupRules(BaseModel):
    # For example "Vegetarian, no peanut".
    text: str


class ClosedGroup(BaseModel):
    group: GroupView
    cart: CartView
    skipped: list[SkippedDish]


def _rules_of(group: GroupOrder) -> EatingRules:
    return EatingRules(
        Diet(group.diet),
        frozenset(Allergen(word) for word in group.allergens),
        frozenset(group.unverified_allergens),
    )


def rules_text(rules: EatingRules) -> str:
    """Such as "Vegetarian, no peanut, no tree nut"."""
    avoided = [word.replace("_", " ") for word in sorted(rules.allergens)]
    avoided += sorted(rules.unverified_allergens)
    return ", ".join([DIET_NAMES[rules.diet], *(f"no {word}" for word in avoided)])


def _problems(dish: Dish, group: EatingRules, mine: EatingRules, is_host: bool) -> list[Notice]:
    """A dish has to fit both: the order is the host's, and the friend eats it."""
    own = food_problems(dish, mine)
    if is_host or not food_problems(dish, group):
        return own
    message = f"Does not fit the food rules of this group order: {rules_text(group)}."
    return [Notice(code="GROUP_RULES", message=message), *own]


def _status(group: GroupOrder, now: datetime) -> GroupStatus:
    status = GroupStatus(group.status)
    is_late = status is GroupStatus.OPEN and now >= group.expires_at
    return GroupStatus.EXPIRED if is_late else status


async def _lock(session: AsyncSession, changing_id: UUID) -> None:
    """Changes to one group wait here for each other. A friend may not lock the row of the group,
    so the lock is on its id. It ends with the transaction."""
    key = func.hashtextextended(str(changing_id), 0)
    await session.execute(select(func.pg_advisory_xact_lock(key)))


async def _load(session: AsyncSession, group_id: UUID, *, lock: bool = False) -> GroupOrder:
    query = select(GroupOrder).where(GroupOrder.id == group_id)
    group = await session.scalar(query)
    if group is None:
        # Also for a group that exists, if the user is not in it.
        raise NotFoundError("There is no such group order.")
    if lock:
        await _lock(session, group_id)
        # Somebody else may have closed it while this request waited.
        await session.refresh(group)
    return group


def _check_open(group: GroupOrder) -> None:
    if _status(group, utc_now()) is not GroupStatus.OPEN:
        raise GroupClosedError("This group order is not open any more.")


def _check_host(group: GroupOrder, user_id: UUID) -> None:
    if group.user_id != user_id:
        raise ForbiddenError("Only the person who started this group order can do that.")


@dataclass(frozen=True)
class _Choice:
    user_id: UUID
    quantity: int
    dish: Dish


async def _choices(session: AsyncSession, group_id: UUID) -> Sequence[_Choice]:
    rows = await session.execute(
        select(GroupItem.user_id, GroupItem.quantity, Dish)
        .join(Dish, Dish.id == GroupItem.dish_id)
        .where(GroupItem.group_id == group_id)
        .order_by(Dish.name, Dish.id)
    )
    return [_Choice(*row) for row in rows]


async def _view(session: AsyncSession, user_id: UUID, group: GroupOrder) -> GroupView:
    restaurant = await session.get_one(Restaurant, group.restaurant_id)
    members = await session.scalars(
        select(GroupMember)
        .where(GroupMember.group_id == group.id)
        .order_by(GroupMember.joined_at, GroupMember.user_id)
    )
    choices = await _choices(session, group.id)
    mine = eating_rules(await load_profile(session, user_id))
    people = []
    for member in members:
        lines = [
            GroupLine(
                dish_id=choice.dish.id,
                name=choice.dish.name,
                quantity=choice.quantity,
                line_total=choice.quantity * choice.dish.price_paise // 100,
            )
            for choice in choices
            if choice.user_id == member.user_id
        ]
        people.append(
            GroupPerson(
                name=member.display_name,
                is_you=member.user_id == user_id,
                is_host=member.user_id == group.user_id,
                items=lines,
                total=sum(line.line_total for line in lines),
            )
        )
    rules, is_host = _rules_of(group), group.user_id == user_id
    return GroupView(
        id=group.id,
        restaurant=GroupRestaurant(
            id=restaurant.id,
            name=restaurant.name,
            cuisine=restaurant.cuisine,
            city=restaurant.city,
        ),
        host_name=next(person.name for person in people if person.is_host),
        is_host=is_host,
        status=_status(group, utc_now()),
        rules_text=rules_text(rules),
        warnings=unverified_warnings(rules.also_avoiding(mine.unverified_allergens)),
        members=people,
        total=sum(person.total for person in people),
        expires_at=group.expires_at,
        code=group.code if is_host else None,
    )


async def _join(session: AsyncSession, code: str) -> UUID:
    group_id, is_full = (
        await session.execute(text("SELECT joined, is_full FROM join_group(:code)"), {"code": code})
    ).one()
    if is_full:
        raise GroupFullError("This group order is full. At most 10 people can take part.")
    if group_id is None:
        # Wrong, expired or closed: the answer is the same.
        raise NotFoundError("This link does not work. The group order may be over.")
    return UUID(str(group_id))


async def rules_of(database: Database, user_id: UUID) -> GroupRules:
    """What friends would be told about the user's food, to show before a group begins."""
    async with database.for_user(user_id) as session:
        rules = eating_rules(await load_profile(session, user_id))
    return GroupRules(text=rules_text(rules))


async def start_group(database: Database, user_id: UUID, data: GroupInput) -> GroupView:
    """Starting again for the same restaurant gives the group that is open already."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        restaurant = await session.get(Restaurant, data.restaurant_id)
        if restaurant is None:
            raise RestaurantNotFoundError("There is no restaurant with this id.")
        _check_restaurant(restaurant_problems(restaurant, profile))
        await _lock(session, user_id)
        now = utc_now()
        is_open = (GroupOrder.user_id == user_id) & (GroupOrder.status == GroupStatus.OPEN)
        await session.execute(
            update(GroupOrder)
            .where(is_open, GroupOrder.expires_at <= now)
            .values(status=GroupStatus.EXPIRED)
        )
        group = await session.scalar(select(GroupOrder).where(is_open))
        if group is None:
            group = GroupOrder(
                id=uuid4(),
                user_id=user_id,
                restaurant_id=restaurant.id,
                code=secrets.token_urlsafe(CODE_BYTES),
                diet=profile.diet,
                allergens=profile.allergens,
                unverified_allergens=profile.unverified_allergens,
                expires_at=now + OPEN_FOR,
            )
            session.add(group)
            await session.flush()
            await _join(session, group.code)
        elif group.restaurant_id != restaurant.id:
            other = await session.get_one(Restaurant, group.restaurant_id)
            raise GroupAlreadyOpenError(
                f"You already have an open group order at {other.name}.",
                "Close or cancel it first.",
            )
        return await _view(session, user_id, group)


def _check_restaurant(problems: Sequence[Notice]) -> None:
    if problems:
        is_closed = problems[0].code == RestaurantClosedError.code
        error = RestaurantClosedError if is_closed else OutOfDeliveryAreaError
        raise error(problems[0].message)


async def join_group(database: Database, user_id: UUID, data: JoinInput) -> GroupView:
    async with database.for_user(user_id) as session:
        group_id = await _join(session, data.code)
        view = await _view(session, user_id, await _load(session, group_id))
    signals.tell(str(group_id))
    return view


async def get_group(database: Database, user_id: UUID, group_id: UUID) -> GroupView:
    async with database.for_user(user_id) as session:
        return await _view(session, user_id, await _load(session, group_id))


async def list_groups(database: Database, user_id: UUID) -> list[GroupSummary]:
    """The ones that are still going on, so that nobody needs the link again to get back."""
    async with database.for_user(user_id) as session:
        rows = await session.execute(
            select(GroupOrder, Restaurant.name, GroupMember.display_name)
            .join(Restaurant, Restaurant.id == GroupOrder.restaurant_id)
            .join(
                GroupMember,
                (GroupMember.group_id == GroupOrder.id)
                & (GroupMember.user_id == GroupOrder.user_id),
            )
            .where(
                GroupOrder.status.in_([GroupStatus.OPEN, GroupStatus.CLOSED]),
                GroupOrder.expires_at > utc_now(),
            )
            .order_by(GroupOrder.created_at.desc())
        )
        return [
            GroupSummary(
                id=group.id,
                restaurant=restaurant,
                host_name=host_name,
                is_host=group.user_id == user_id,
                status=GroupStatus(group.status),
            )
            for group, restaurant, host_name in rows
        ]


async def get_group_menu(database: Database, user_id: UUID, group_id: UUID) -> GroupMenu:
    async with database.for_user(user_id) as session:
        group = await _load(session, group_id)
        restaurant = await session.get_one(Restaurant, group.restaurant_id)
        mine, rules = eating_rules(await load_profile(session, user_id)), _rules_of(group)
        taste = await load_taste(session, user_id)
        dishes = await session.scalars(
            select(Dish).where(Dish.restaurant_id == restaurant.id).order_by(Dish.id)
        )
        closed = [] if restaurant.is_open else [_CLOSED]
        return GroupMenu(
            dishes=[
                Listing(
                    restaurant,
                    dish,
                    # The food goes to the host, so a friend's own delivery time would be wrong.
                    None,
                    None,
                    taste.votes.get(dish.id),
                    _problems(dish, rules, mine, group.user_id == user_id),
                    closed,
                ).view()
                for dish in dishes
            ]
        )


_CLOSED = Notice(code=RestaurantClosedError.code, message="The restaurant is closed.")


async def set_group_item(
    database: Database, user_id: UUID, group_id: UUID, data: GroupItemInput
) -> GroupView:
    """How many of a dish the user wants for themselves. Nobody can choose for someone else."""
    async with database.for_user(user_id) as session:
        group = await _load(session, group_id, lock=True)
        _check_open(group)
        dish = await session.get(Dish, data.dish_id)
        if dish is None or dish.restaurant_id != group.restaurant_id:
            raise DishNotFoundError("This dish is not on the menu of the group order.")
        if data.quantity == 0:
            item = await session.get(GroupItem, (group_id, user_id, dish.id))
            if item is not None:
                await session.delete(item)
        else:
            restaurant = await session.get_one(Restaurant, dish.restaurant_id)
            if not restaurant.is_open:
                raise RestaurantClosedError(_CLOSED.message)
            mine = eating_rules(await load_profile(session, user_id))
            if problems := _problems(dish, _rules_of(group), mine, group.user_id == user_id):
                messages = " ".join(problem.message for problem in problems)
                raise DishNotAllowedError(problems[0].code, messages, "Choose another dish.")
            await session.execute(
                insert(GroupItem)
                .values(group_id=group_id, user_id=user_id, dish_id=dish.id, quantity=data.quantity)
                .on_conflict_do_update(
                    index_elements=[GroupItem.group_id, GroupItem.user_id, GroupItem.dish_id],
                    set_={"quantity": data.quantity},
                )
            )
        await session.flush()
        view = await _view(session, user_id, group)
    signals.tell(str(group_id))
    return view


def _wanted(
    choices: Sequence[_Choice], rules: EatingRules, in_cart: Mapping[str, int]
) -> tuple[dict[str, int], list[SkippedDish]]:
    """What the cart should hold, and what cannot go in. The rules are those of the host today,
    who may have become stricter since the group began."""
    wanted = dict(in_cart)
    skipped: list[SkippedDish] = []
    for choice in choices:
        dish = choice.dish
        if problems := food_problems(dish, rules):
            if dish.name not in {skip.name for skip in skipped}:
                reason = " ".join(problem.message for problem in problems)
                skipped.append(SkippedDish(name=dish.name, reason=reason))
            continue
        wanted[dish.id] = wanted.get(dish.id, 0) + choice.quantity
    for dish in {choice.dish.id: choice.dish for choice in choices}.values():
        if (too_many := wanted.get(dish.id, 0) - MAX_QUANTITY) > 0:
            wanted[dish.id] = MAX_QUANTITY
            reason = f"An order has at most {MAX_QUANTITY} of one dish, so {too_many} are left out."
            skipped.append(SkippedDish(name=dish.name, reason=reason))
    return wanted, skipped


async def close_group(
    database: Database, user_id: UUID, group_id: UUID, data: CloseInput
) -> ClosedGroup:
    """Puts everything into the host's cart. It orders nothing."""
    async with database.for_user(user_id) as session:
        group = await _load(session, group_id, lock=True)
        _check_host(group, user_id)
        _check_open(group)
        choices = await _choices(session, group_id)
        if not choices:
            raise CartEmptyError("Nobody has chosen a dish yet.")
        profile = await load_profile(session, user_id)
        restaurant = await session.get_one(Restaurant, group.restaurant_id)
        _check_restaurant(restaurant_problems(restaurant, profile))

        cart = await lock_cart(session, user_id)
        rows = await session.scalars(select(CartItem).where(CartItem.cart_id == cart.id))
        items = {item.dish_id: item for item in rows}
        if items and cart.restaurant_id != restaurant.id and not data.replace_cart:
            raise CartRestaurantConflictError(
                "Your cart has dishes from another restaurant, and an order can only be from one.",
                "Send replace_cart to empty it first.",
            )
        kept = {} if data.replace_cart else {d: item.quantity for d, item in items.items()}
        rules = eating_rules(profile)
        wanted, skipped = _wanted(choices, rules, kept)
        move_to(cart, restaurant.id if wanted else None)
        await store_quantities(session, cart, items, wanted)
        group.status, group.cart_id = GroupStatus.CLOSED, cart.id
        await session.flush()
        contents = await load_contents(session, profile, rules, cart)
        closed = ClosedGroup(
            group=await _view(session, user_id, group), cart=contents.view(), skipped=skipped
        )
    signals.tell(str(group_id))
    return closed


async def cancel_group(database: Database, user_id: UUID, group_id: UUID) -> GroupView:
    async with database.for_user(user_id) as session:
        group = await _load(session, group_id, lock=True)
        _check_host(group, user_id)
        if group.status != GroupStatus.CANCELLED:
            _check_open(group)
            group.status = GroupStatus.CANCELLED
            await session.flush()
        view = await _view(session, user_id, group)
    signals.tell(str(group_id))
    return view


async def mark_ordered(session: AsyncSession, cart: Cart) -> list[UUID]:
    """The host has ordered the cart that the group was put into. Returns the groups to tell."""
    changed = await session.scalars(
        update(GroupOrder)
        .where(
            GroupOrder.cart_id == cart.id,
            GroupOrder.restaurant_id == cart.restaurant_id,
            GroupOrder.status == GroupStatus.CLOSED,
        )
        .values(status=GroupStatus.ORDERED)
        .returning(GroupOrder.id)
    )
    return list(changed)


async def follow_group(
    database: Database, user_id: UUID, group_id: UUID
) -> AsyncGenerator[GroupView]:
    """The group as it is now, and again after each change. Ends when nothing more can happen."""
    # Before the group is read, so that no change gets lost in between.
    with signals.watch(str(group_id)) as changed:
        while True:
            changed.clear()
            view = await get_group(database, user_id, group_id)
            yield view
            left = (view.expires_at - utc_now()).total_seconds()
            if view.status not in (GroupStatus.OPEN, GroupStatus.CLOSED) or left <= 0:
                return
            try:
                async with asyncio.timeout(left):
                    await changed.wait()
            except TimeoutError:
                pass
