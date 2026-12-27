"""Group orders. The first half is about who can see and change what.

Three people: the host, who is vegetarian and allergic to peanuts, a friend who joined with the
link, and a stranger who knows every id but not the code.
"""

import asyncio
import json
import re
from contextlib import aclosing
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from sqlalchemy import delete, func, insert, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.engine import Database, create_engine
from app.db.models import (
    Base,
    Cart,
    CartItem,
    GroupItem,
    GroupMember,
    GroupOrder,
    Order,
    OrderConfirmation,
    OrderItem,
    Profile,
)
from app.services import groups
from app.services.cart import view_cart
from app.services.catalog import get_menu
from app.services.checkout import place_order, preview_order
from app.services.clock import utc_now
from app.services.errors import (
    DishNotAllowedError,
    GroupClosedError,
    GroupFullError,
    NotFoundError,
)
from app.services.groups import (
    ClosedGroup,
    CloseInput,
    GroupInput,
    GroupItemInput,
    GroupPerson,
    GroupView,
    JoinInput,
    cancel_group,
    close_group,
    follow_group,
    get_group,
    get_group_menu,
    join_group,
    list_groups,
    set_group_item,
    start_group,
)
from tests.database import TestDatabase
from tests.test_accounts import new_email, sign_up
from tests.test_cart import change, contents, pick
from tests.test_catalog import user
from tests.test_checkout import DOSA, owner, set_open
from tests.test_orders import error_code, order_dosa
from tests.test_row_level_security import USER_OWNED
from tests.test_tokens import create_token

__all__ = ["owner"]
pytestmark = pytest.mark.anyio

PLACE = "R085"
IDLI, LEMON_RICE, UPMA, CHICKEN = "D2102", "D2103", "D2107", "D2121"
SECRET_ADDRESS = "Flat 12, Secret Residency"


@dataclass
class Party:
    host: UUID
    friend: UUID
    stranger: UUID
    group: UUID
    code: str


async def start(database: Database, host: UUID, place: str = PLACE) -> GroupView:
    return await start_group(database, host, GroupInput(restaurant_id=place))


async def join(database: Database, user_id: UUID, code: str) -> GroupView:
    return await join_group(database, user_id, JoinInput(code=code))


async def choose(
    database: Database, user_id: UUID, group: UUID, dish_id: str, quantity: int = 1
) -> GroupView:
    item = GroupItemInput(dish_id=dish_id, quantity=quantity)
    return await set_group_item(database, user_id, group, item)


async def close(
    database: Database, user_id: UUID, group: UUID, replace_cart: bool = False
) -> ClosedGroup:
    return await close_group(database, user_id, group, CloseInput(replace_cart=replace_cart))


def chosen(view: GroupView) -> dict[str, dict[str, int]]:
    return {
        person.name: {line.dish_id: line.quantity for line in person.items}
        for person in view.members
    }


@pytest.fixture
async def party(database: Database) -> Party:
    host = await user(
        database,
        display_name="Hema Host-Surname",
        diet="veg",
        allergens=["peanut"],
        budget=700,
        address_line=SECRET_ADDRESS,
    )
    friend = await user(database, display_name="Farid Friend-Surname")
    stranger = await user(database, display_name="Sam Stranger")
    view = await start(database, host)
    assert view.code
    await join(database, friend, view.code)
    return Party(host, friend, stranger, view.id, view.code)


# --- Who sees what ------------------------------------------------------------------------


async def test_a_stranger_with_the_id_sees_and_changes_nothing(
    database: Database, party: Party
) -> None:
    await choose(database, party.host, party.group, DOSA)
    for call in (
        get_group(database, party.stranger, party.group),
        get_group_menu(database, party.stranger, party.group),
        choose(database, party.stranger, party.group, DOSA),
        close(database, party.stranger, party.group),
        cancel_group(database, party.stranger, party.group),
        anext(follow_group(database, party.stranger, party.group)),
    ):
        assert await error_code(call) == "NOT_FOUND"
    assert await list_groups(database, party.stranger) == []
    # The same without our own checks: the database itself shows nothing.
    async with database.for_user(party.stranger) as session:
        for table in (GroupOrder, GroupMember, GroupItem):
            assert (await session.scalars(select(table))).all() == []


async def test_a_friend_reads_nothing_else_of_the_host(database: Database, party: Party) -> None:
    """Queries without any filter, as if we had forgotten one everywhere."""
    await order_dosa(database, party.host)
    await change(database, party.host, IDLI)
    for person in (party.host, party.friend):
        await choose(database, person, party.group, DOSA)
    group_tables = {"group_orders", "group_members", "group_items"}
    async with database.for_user(party.friend) as session:
        for name, table in Base.metadata.tables.items():
            if name in USER_OWNED and name not in group_tables:
                owners = set((await session.scalars(select(table.c.user_id))).all())
                assert owners <= {party.friend}, name
        # And the other way round: the test would see it if there were something to see.
        assert len((await session.scalars(select(GroupItem.user_id))).all()) == 2
    async with database.for_user(party.host) as session:
        for model in (Cart, CartItem, Order, OrderItem, OrderConfirmation, Profile):
            assert (await session.scalars(select(model))).all()
        assert (await session.scalars(select(Profile.user_id))).all() == [party.host]


async def test_what_a_friend_is_told(database: Database, party: Party) -> None:
    """The first names, the dishes and the food rules. Nothing else, in any field."""
    await order_dosa(database, party.host)
    await choose(database, party.host, party.group, DOSA, 2)
    view = await get_group(database, party.friend, party.group)
    assert view.model_dump(mode="json") == {
        "id": str(party.group),
        "restaurant": {
            "id": PLACE,
            "name": "Sweet Corner 85",
            "cuisine": "South Indian",
            "city": "Bengaluru",
        },
        "host_name": "Hema",
        "is_host": False,
        "status": "open",
        "rules_text": "Vegetarian, no peanut",
        "warnings": [],
        "members": [
            {
                "name": "Hema",
                "is_you": False,
                "is_host": True,
                "items": [
                    {
                        "dish_id": DOSA,
                        "name": "Mysore Masala Dosa (Regular)",
                        "quantity": 2,
                        "line_total": 544,
                    }
                ],
                "total": 544,
            },
            {"name": "Farid", "is_you": True, "is_host": False, "items": [], "total": 0},
        ],
        "total": 544,
        "expires_at": view.expires_at.isoformat().replace("+00:00", "Z"),
        # A friend cannot hand the link on from here.
        "code": None,
    }
    menu = await get_group_menu(database, party.friend, party.group)
    everything = view.model_dump_json() + menu.model_dump_json()
    for secret in (SECRET_ADDRESS, "Surname", str(party.host), str(party.friend)):
        assert secret not in everything
    # The budget. The random id of the group can hold these digits, but not as a number.
    assert re.search(r"\b700\b", everything) is None
    assert (await get_group(database, party.host, party.group)).code == party.code


async def test_a_member_of_one_group_does_not_reach_another(
    database: Database, party: Party
) -> None:
    other_host = await user(database, display_name="Olga")
    other = await start(database, other_host)
    await choose(database, other_host, other.id, DOSA)
    # Not even with the friend's own code, and not for the host of the first group.
    for person in (party.friend, party.host):
        assert await error_code(get_group(database, person, other.id)) == "NOT_FOUND"
        assert await error_code(choose(database, person, other.id, DOSA)) == "NOT_FOUND"
        assert await error_code(close(database, person, other.id)) == "NOT_FOUND"
        async with database.for_user(person) as session:
            assert (await session.scalars(select(GroupOrder.id))).all() == [party.group]
    # Someone who is in both sees each on its own.
    assert other.code
    await join(database, party.friend, other.code)
    assert chosen(await get_group(database, party.friend, other.id)).keys() == {"Olga", "Farid"}
    assert chosen(await get_group(database, party.friend, party.group)).keys() == {"Hema", "Farid"}


# --- Who changes what ---------------------------------------------------------------------


async def test_a_friend_cannot_close_or_cancel(database: Database, party: Party) -> None:
    await choose(database, party.friend, party.group, DOSA)
    assert await error_code(close(database, party.friend, party.group)) == "FORBIDDEN"
    assert await error_code(cancel_group(database, party.friend, party.group)) == "FORBIDDEN"
    assert (await get_group(database, party.host, party.group)).status == "open"
    assert (await view_cart(database, party.friend)).items == []


async def test_the_database_stops_a_friend_too(database: Database, party: Party) -> None:
    """The same attacks in SQL, past all checks of the service."""
    await choose(database, party.host, party.group, DOSA, 2)
    await change(database, party.host, IDLI)
    async with database.for_user(party.host) as session:
        host_cart = (await session.scalars(select(Cart.id))).one()

    async with database.for_user(party.friend) as session:
        # These find no row that they may change.
        await session.execute(update(GroupItem).values(quantity=50))
        await session.execute(delete(GroupItem))
        await session.execute(update(GroupOrder).values(status="cancelled"))
        await session.execute(update(CartItem).values(quantity=50))
        await session.execute(delete(CartItem))

    host, friend, group = party.host, party.friend, party.group
    item = {"group_id": group, "dish_id": IDLI, "quantity": 1}
    refused: list[tuple[Any, str]] = [
        # An item in the name of the host.
        (insert(GroupItem).values(user_id=host, **item), "row-level security"),
        # A place in the group for somebody else, or the way in without the code.
        (
            insert(GroupMember).values(group_id=group, user_id=party.stranger, display_name="x"),
            "permission denied",
        ),
        (update(GroupMember).values(display_name="Hema"), "permission denied"),
        (delete(GroupMember), "permission denied"),
        # More time, another restaurant, or a group in the name of the host.
        (update(GroupOrder).values(expires_at=func.now()), "permission denied"),
        (update(GroupOrder).values(user_id=friend), "permission denied"),
        (update(GroupItem).values(user_id=host), "permission denied"),
        (delete(GroupOrder), "permission denied"),
        # Straight into the host's cart.
        (
            insert(CartItem).values(cart_id=host_cart, user_id=host, dish_id=DOSA, quantity=1),
            "row-level security",
        ),
    ]
    for statement, reason in refused:
        with pytest.raises(DBAPIError, match=reason):
            async with database.for_user(friend) as session:
                await session.execute(statement)
    with pytest.raises(IntegrityError, match="fk_cart_items"):
        async with database.for_user(friend) as session:
            await session.execute(
                insert(CartItem).values(cart_id=host_cart, user_id=friend, dish_id=DOSA, quantity=1)
            )

    view = await get_group(database, host, group)
    assert chosen(view) == {"Hema": {DOSA: 2}, "Farid": {}}
    assert view.status == "open"
    assert contents(await view_cart(database, host)) == {IDLI: 1}


async def test_a_stranger_cannot_put_items_into_a_group(database: Database, party: Party) -> None:
    with pytest.raises(IntegrityError, match="fk_group_items"):
        async with database.for_user(party.stranger) as session:
            await session.execute(
                insert(GroupItem).values(
                    group_id=party.group, user_id=party.stranger, dish_id=DOSA, quantity=1
                )
            )


async def test_a_group_cannot_point_at_the_cart_of_someone_else(
    database: Database, party: Party
) -> None:
    await change(database, party.stranger, DOSA)
    async with database.for_user(party.stranger) as session:
        cart = (await session.scalars(select(Cart.id))).one()
    with pytest.raises(IntegrityError, match="fk_group_orders_cart_id"):
        async with database.for_user(party.host) as session:
            await session.execute(update(GroupOrder).values(cart_id=cart))


async def test_only_the_app_may_call_the_functions(database: Database) -> None:
    async with database.without_user() as session:
        rows = await session.execute(
            text(
                "SELECT proname, proacl::text, prosecdef, proconfig::text FROM pg_proc "
                "WHERE proname IN ('is_group_member', 'join_group')"
            )
        )
    found = {name: (grants, definer, config) for name, grants, definer, config in rows}
    assert found.keys() == {"is_group_member", "join_group"}
    for grants, definer, config in found.values():
        names = {entry.split("=")[0] for entry in grants.strip("{}").split(",")}
        assert "twiggy_app" in names and "" not in names and len(names) == 2
        # With an empty path, nobody can slip in a table of the same name.
        assert definer and 'search_path=\\"\\"' in config


# --- Joining ------------------------------------------------------------------------------


async def test_every_code_that_does_not_work_gives_the_same_answer(
    database: Database, party: Party, test_database: TestDatabase
) -> None:
    async def answer(code: str) -> tuple[str, str]:
        with pytest.raises(NotFoundError) as error:
            await join(database, party.stranger, code)
        return error.value.code, str(error.value)

    wrong = await answer("x" * 22)
    assert wrong[0] == "NOT_FOUND"
    assert await answer("") == wrong
    assert await answer(party.code[:-1]) == wrong
    assert await answer(party.code.swapcase()) == wrong

    async def run(statement: Any) -> None:
        engine = create_engine(test_database.owner_url)
        async with engine.begin() as connection:
            await connection.execute(statement)
        await engine.dispose()

    this_group = update(GroupOrder).where(GroupOrder.id == party.group)
    await run(this_group.values(expires_at=utc_now() - timedelta(seconds=1)))
    assert await answer(party.code) == wrong
    await run(this_group.values(expires_at=utc_now() + timedelta(hours=1)))
    await cancel_group(database, party.host, party.group)
    assert await answer(party.code) == wrong
    # Who was in before can still look at it.
    assert (await join(database, party.friend, party.code)).status == "cancelled"


async def test_codes_cannot_be_guessed(database: Database) -> None:
    codes = {(await start(database, await user(database))).code or "" for _ in range(20)}
    # 22 characters with 6 bits each, for 128 random bits.
    assert len(codes) == 20 and {len(code) for code in codes} == {22}


async def test_joining_twice_changes_nothing(database: Database, party: Party) -> None:
    await choose(database, party.friend, party.group, DOSA, 3)
    for person in (party.friend, party.host):
        view = await join(database, person, party.code)
        assert chosen(view) == {"Hema": {}, "Farid": {DOSA: 3}}


async def test_at_most_ten_also_when_all_come_at_once(database: Database, party: Party) -> None:
    people = [await user(database, display_name=f"P{number}") for number in range(12)]
    replies = await asyncio.gather(
        *(join(database, person, party.code) for person in people), return_exceptions=True
    )
    errors = [reply for reply in replies if isinstance(reply, BaseException)]
    assert [type(error) for error in errors] == [GroupFullError] * 4
    assert len((await get_group(database, party.host, party.group)).members) == 10
    # Whoever is in gets back in.
    assert (await join(database, party.friend, party.code)).id == party.group


async def test_the_last_place_is_given_only_once(database: Database, party: Party) -> None:
    for number in range(7):
        await join(database, await user(database, display_name=f"P{number}"), party.code)
    late = await user(database)
    async with database.for_user(party.stranger) as session:
        # The tenth person is in, but this is not saved yet.
        await session.execute(text("SELECT join_group(:code)"), {"code": party.code})
        eleventh = asyncio.ensure_future(join(database, late, party.code))
        await asyncio.sleep(0.3)
        assert not eleventh.done()
    with pytest.raises(GroupFullError):
        await eleventh


# --- Starting -----------------------------------------------------------------------------


async def test_starting_again_gives_the_open_group(database: Database, party: Party) -> None:
    again = await start(database, party.host)
    assert (again.id, again.code) == (party.group, party.code)
    assert await error_code(start(database, party.host, "R001")) == "GROUP_ALREADY_OPEN"
    await cancel_group(database, party.host, party.group)
    assert (await start(database, party.host, "R001")).id != party.group


async def test_two_starts_at_once_make_one_group(database: Database) -> None:
    host = await user(database)
    views = await asyncio.gather(*(start(database, host) for _ in range(5)))
    assert len({view.id for view in views}) == 1


async def test_a_second_start_waits_for_the_first(database: Database) -> None:
    host = await user(database)
    async with database.for_user(host) as session:
        # The first start, stopped just before it is saved.
        await groups._lock(session, host)
        first = GroupOrder(
            id=uuid4(),
            user_id=host,
            restaurant_id=PLACE,
            code=uuid4().hex,
            diet="nonveg",
            allergens=[],
            unverified_allergens=[],
            expires_at=utc_now() + timedelta(hours=3),
        )
        session.add(first)
        await session.flush()
        await session.execute(text("SELECT join_group(:code)"), {"code": first.code})
        second = asyncio.ensure_future(start(database, host))
        await asyncio.sleep(0.3)
        assert not second.done()
    assert (await second).id == first.id


async def test_an_expired_group_makes_room(
    database: Database, party: Party, monkeypatch: pytest.MonkeyPatch
) -> None:
    later = utc_now() + timedelta(hours=3, seconds=1)
    monkeypatch.setattr(groups, "utc_now", lambda: later)
    assert (await get_group(database, party.friend, party.group)).status == "expired"
    assert await error_code(choose(database, party.friend, party.group, DOSA)) == "GROUP_CLOSED"
    assert await error_code(close(database, party.host, party.group)) == "GROUP_CLOSED"
    assert await list_groups(database, party.host) == []
    assert (await start(database, party.host)).id != party.group


@pytest.mark.parametrize(
    ("place", "code"),
    [("R999", "RESTAURANT_NOT_FOUND"), ("R002", "OUT_OF_DELIVERY_AREA")],
)
async def test_where_a_group_cannot_start(database: Database, place: str, code: str) -> None:
    assert await error_code(start(database, await user(database), place)) == code


async def test_a_closed_restaurant(database: Database, party: Party, owner: Any) -> None:
    await choose(database, party.friend, party.group, DOSA)
    await owner(set_open(False))
    for call in (
        start(database, party.stranger),
        choose(database, party.friend, party.group, IDLI),
        close(database, party.host, party.group),
    ):
        assert await error_code(call) == "RESTAURANT_CLOSED"
    menu = await get_group_menu(database, party.friend, party.group)
    assert not any(dish.orderable for dish in menu.dishes)
    # Taking a dish out still works.
    assert (await choose(database, party.friend, party.group, DOSA, 0)).total == 0


# --- Choosing -----------------------------------------------------------------------------


async def test_a_dish_has_to_fit_the_group_and_the_friend(database: Database) -> None:
    host = await user(database, display_name="Hema", diet="veg", allergens=["peanut"])
    view = await start(database, host)
    friend = await user(database, display_name="Nina", allergens=["gluten"])
    assert view.code
    await join(database, friend, view.code)

    async def refusal(person: UUID, dish_id: str) -> tuple[str, str]:
        with pytest.raises(DishNotAllowedError) as error:
            await choose(database, person, view.id, dish_id)
        return error.value.code, str(error.value)

    # The friend eats meat and peanuts, but the host does not.
    for dish_id in (CHICKEN, LEMON_RICE):
        code, message = await refusal(friend, dish_id)
        assert code == "GROUP_RULES"
        assert "Vegetarian, no peanut" in message
    # The host may have gluten, but the friend may not.
    assert (await refusal(friend, UPMA))[0] == "ALLERGEN_CONFLICT"
    assert (await refusal(host, LEMON_RICE))[0] == "ALLERGEN_CONFLICT"
    await choose(database, host, view.id, UPMA)
    assert chosen(await choose(database, friend, view.id, DOSA)) == {
        "Hema": {UPMA: 1},
        "Nina": {DOSA: 1},
    }


async def test_the_menu_says_the_same_as_choosing(database: Database, party: Party) -> None:
    """For every dish and both people, so that the page never offers what is then refused."""
    for person in (party.host, party.friend):
        menu = await get_group_menu(database, person, party.group)
        assert [dish.id for dish in menu.dishes] == pick(PLACE)
        for dish in menu.dishes:
            assert dish.eta_minutes is None
            if dish.orderable:
                await choose(database, person, party.group, dish.id)
                await choose(database, person, party.group, dish.id, 0)
            else:
                code = await error_code(choose(database, person, party.group, dish.id))
                assert code == dish.blocked_reasons[0].code
        assert {dish.orderable for dish in menu.dishes} == {True, False}
    # The friend's own menu, outside the group, has the chicken.
    own = await get_menu(database, party.friend, PLACE)
    assert next(dish for dish in own.dishes if dish.id == CHICKEN).orderable


async def test_a_friend_in_another_city_can_choose(database: Database, party: Party) -> None:
    """The food goes to the host."""
    far_away = await user(database, city="Pune", display_name="Pia")
    await join(database, far_away, party.code)
    assert chosen(await choose(database, far_away, party.group, DOSA))["Pia"] == {DOSA: 1}


async def test_only_dishes_of_the_restaurant(database: Database, party: Party) -> None:
    for dish_id in ("D0001", "D9999"):
        code = await error_code(choose(database, party.friend, party.group, dish_id))
        assert code == "DISH_NOT_FOUND"


async def test_an_allergen_that_the_menu_does_not_track(database: Database) -> None:
    host = await user(database, unverified_allergens=["mushroom"])
    view = await start(database, host)
    friend = await user(database, unverified_allergens=["sesame"])
    assert view.code
    told = await join(database, friend, view.code)
    assert told.rules_text == "Any food, no mushroom"
    assert "mushroom, sesame" in told.warnings[0].message
    # The friend's own allergy is not told to the others.
    assert "sesame" not in (await get_group(database, host, view.id)).model_dump_json()


# --- Closing and ordering -----------------------------------------------------------------


async def test_closing_fills_the_hosts_cart_and_orders_nothing(
    database: Database, party: Party
) -> None:
    await change(database, party.host, IDLI)
    await choose(database, party.host, party.group, DOSA)
    await choose(database, party.friend, party.group, DOSA, 2)
    await choose(database, party.friend, party.group, IDLI)
    closed = await close(database, party.host, party.group)
    # What was in the cart stays, because it is the same restaurant.
    assert contents(closed.cart) == {DOSA: 3, IDLI: 2}
    assert closed.skipped == []
    assert closed.group.status == "closed"
    assert (await view_cart(database, party.friend)).items == []
    async with database.for_user(party.host) as session:
        assert (await session.scalars(select(Order))).all() == []
    for call in (
        choose(database, party.friend, party.group, DOSA),
        close(database, party.host, party.group),
        cancel_group(database, party.host, party.group),
    ):
        assert await error_code(call) == "GROUP_CLOSED"


async def test_a_cart_of_another_restaurant_is_kept_until_the_host_agrees(
    database: Database, party: Party
) -> None:
    await change(database, party.host, "D0001")
    await choose(database, party.friend, party.group, DOSA)
    code = await error_code(close(database, party.host, party.group))
    assert code == "CART_RESTAURANT_CONFLICT"
    assert contents(await view_cart(database, party.host)) == {"D0001": 1}
    assert (await get_group(database, party.host, party.group)).status == "open"
    closed = await close(database, party.host, party.group, replace_cart=True)
    assert contents(closed.cart) == {DOSA: 1}


async def test_an_empty_group_cannot_be_closed(database: Database, party: Party) -> None:
    assert await error_code(close(database, party.host, party.group)) == "CART_EMPTY"


async def test_the_rules_of_the_host_are_checked_again(database: Database, party: Party) -> None:
    """The host became allergic to gluten after the group began."""
    await choose(database, party.friend, party.group, UPMA)
    await choose(database, party.friend, party.group, DOSA)
    async with database.for_user(party.host) as session:
        await session.execute(update(Profile).values(allergens=["peanut", "gluten"]))
    closed = await close(database, party.host, party.group)
    assert contents(closed.cart) == {DOSA: 1}
    assert [skip.name for skip in closed.skipped] == ["Rava Upma"]
    assert "gluten" in closed.skipped[0].reason


async def test_at_most_fifty_of_one_dish(database: Database, party: Party) -> None:
    await choose(database, party.host, party.group, DOSA, 30)
    await choose(database, party.friend, party.group, DOSA, 30)
    closed = await close(database, party.host, party.group)
    assert contents(closed.cart) == {DOSA: 50}
    assert "10 are left out" in closed.skipped[0].reason


async def test_a_dish_is_in_the_cart_or_refused_but_never_lost(database: Database) -> None:
    """Choosing and closing at the same moment, many times."""
    for _ in range(12):
        host, friend = await user(database), await user(database)
        view = await start(database, host)
        assert view.code
        await join(database, friend, view.code)
        await choose(database, host, view.id, IDLI)
        added, closed = await asyncio.gather(
            choose(database, friend, view.id, DOSA),
            close(database, host, view.id),
            return_exceptions=True,
        )
        assert isinstance(closed, ClosedGroup)
        was_added = isinstance(added, GroupView)
        assert was_added or isinstance(added, GroupClosedError)
        assert (DOSA in contents(closed.cart)) == was_added


async def test_the_group_is_ordered_with_the_hosts_order(database: Database, party: Party) -> None:
    await choose(database, party.friend, party.group, DOSA)
    await close(database, party.host, party.group)
    preview = await preview_order(database, party.host)
    async with (
        asyncio.timeout(10),
        aclosing(follow_group(database, party.friend, party.group)) as page,
    ):
        assert (await anext(page)).status == "closed"
        await place_order(database, party.host, preview.confirmation_id, sim_speed=6)
        # The friend's open page is told, and then the stream ends.
        assert [view.status async for view in page] == ["ordered"]
    # The friend learns that it is ordered, and nothing about the order.
    async with database.for_user(party.friend) as session:
        assert (await session.scalars(select(Order))).all() == []
    assert await list_groups(database, party.friend) == []


async def test_another_order_of_the_host_does_not_count(database: Database, party: Party) -> None:
    """The host emptied the cart after closing, and ordered somewhere else."""
    await choose(database, party.friend, party.group, DOSA)
    await close(database, party.host, party.group)
    await change(database, party.host, "D0001", replace_cart=True)
    preview = await preview_order(database, party.host)
    await place_order(database, party.host, preview.confirmation_id, sim_speed=6)
    assert (await get_group(database, party.friend, party.group)).status == "closed"


# --- The live page ------------------------------------------------------------------------


async def test_every_change_arrives_at_the_others(database: Database, party: Party) -> None:
    other = await start(database, party.stranger)
    async with (
        asyncio.timeout(10),
        aclosing(follow_group(database, party.host, party.group)) as page,
        aclosing(follow_group(database, party.stranger, other.id)) as unrelated,
    ):
        await anext(page)
        await anext(unrelated)
        waiting = asyncio.ensure_future(anext(unrelated))
        await choose(database, party.friend, party.group, DOSA)
        view = await anext(page)
        assert chosen(view)["Farid"] == {DOSA: 1}
        # Each page is written for the one who reads it.
        assert (view.is_host, view.code) == (True, party.code)
        third = await user(database, display_name="Tara")
        await join(database, third, party.code)
        assert "Tara" in chosen(await anext(page))
        await cancel_group(database, party.host, party.group)
        assert [view.status async for view in page] == ["cancelled"]
        await asyncio.sleep(0.05)
        assert not waiting.done()
        waiting.cancel()
        await asyncio.wait([waiting])


async def test_the_page_ends_when_the_time_is_over(
    database: Database, party: Party, monkeypatch: pytest.MonkeyPatch
) -> None:
    start_time = utc_now()
    # Three hours pass in about half a second.
    speed = 6 * 3600
    monkeypatch.setattr(groups, "utc_now", lambda: start_time + (utc_now() - start_time) * speed)
    monkeypatch.setattr(asyncio, "timeout", _faster(asyncio.timeout, speed))
    pages = follow_group(database, party.friend, party.group)
    assert [view.status async for view in pages] == ["open", "expired"]


def _faster(timeout: Any, speed: int) -> Any:
    return lambda seconds: timeout(seconds / speed)


# --- Leaving ------------------------------------------------------------------------------


async def delete_account(database: Database, user_id: UUID) -> None:
    async with database.for_user(user_id) as session:
        await session.execute(text("SELECT delete_my_account()"))


async def test_a_friend_who_deletes_the_account_leaves_the_group(
    database: Database, party: Party
) -> None:
    await choose(database, party.host, party.group, DOSA)
    await choose(database, party.friend, party.group, DOSA)
    await delete_account(database, party.friend)
    assert chosen(await get_group(database, party.host, party.group)) == {"Hema": {DOSA: 1}}


async def test_a_group_ends_with_the_account_of_its_host(database: Database, party: Party) -> None:
    await order_dosa(database, party.host)
    await choose(database, party.friend, party.group, DOSA)
    await close(database, party.host, party.group)
    await delete_account(database, party.host)
    assert await error_code(get_group(database, party.friend, party.group)) == "NOT_FOUND"
    # The friend is still there, with everything that is theirs.
    assert (await view_cart(database, party.friend)).items == []
    async with database.for_user(party.friend) as session:
        for table in (GroupItem, GroupMember, GroupOrder):
            assert (await session.scalars(select(table))).all() == []


# --- Over HTTP ----------------------------------------------------------------------------


async def test_only_for_people_who_are_logged_in(client: httpx2.AsyncClient) -> None:
    body = {"code": "x" * 22}
    assert (await client.post("/api/groups/join", json=body)).status_code == 401
    await sign_up(client, new_email())
    headers = {"Authorization": f"Bearer {(await create_token(client))['token']}"}
    client.cookies.clear()
    # A key of an assistant opens no group.
    for method, path in (("GET", "/api/groups"), ("POST", "/api/groups")):
        reply = await client.request(method, path, json={"restaurant_id": PLACE}, headers=headers)
        assert reply.status_code == 401


async def test_the_whole_way_over_http(client: httpx2.AsyncClient) -> None:
    rules: dict[str, Any] = {"diet": "veg", "allergens": ["peanut"], "budget": None}
    await sign_up(client, new_email(), **rules)
    # The host reads exactly what the friends will be told.
    shown = (await client.get("/api/groups/rules")).json()
    reply = await client.post("/api/groups", json={"restaurant_id": PLACE})
    assert shown == {"text": reply.json()["rules_text"]} == {"text": "Vegetarian, no peanut"}
    assert (reply.status_code, reply.headers["cache-control"]) == (200, "no-store")
    group = reply.json()
    host = dict(client.cookies)
    client.cookies.clear()

    await sign_up(client, new_email(), diet="nonveg", allergens=[])
    joined = await client.post("/api/groups/join", json={"code": group["code"]})
    assert joined.json()["code"] is None
    url = f"/api/groups/{group['id']}"
    chicken = await client.put(f"{url}/items", json={"dish_id": CHICKEN, "quantity": 1})
    assert (chicken.status_code, chicken.json()["code"]) == (409, "GROUP_RULES")
    assert (
        await client.put(f"{url}/items", json={"dish_id": DOSA, "quantity": 1})
    ).status_code == 200
    # Nobody can name another person.
    for extra in ({"user_id": str(uuid4())}, {"name": "Hema"}):
        body = {"dish_id": DOSA, "quantity": 5} | extra
        assert (await client.put(f"{url}/items", json=body)).status_code == 422
    assert (await client.post(f"{url}/close", json={})).status_code == 403
    assert [row["id"] for row in (await client.get("/api/groups")).json()] == [group["id"]]

    client.cookies.clear()
    client.cookies.update(host)
    closed = (await client.post(f"{url}/close", json={})).json()
    assert closed["cart"]["total"] == 272
    assert (await client.post(f"{url}/cancel")).json()["code"] == "GROUP_CLOSED"


async def test_the_stream_over_http(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    group = (await client.post("/api/groups", json={"restaurant_id": PLACE})).json()
    await client.post(f"/api/groups/{group['id']}/cancel")
    reply = await client.get(f"/api/groups/{group['id']}/events")
    assert reply.headers["content-type"].startswith("text/event-stream")
    assert "event: group.updated" in reply.text
    data = next(line for line in reply.text.splitlines() if line.startswith("data: "))
    assert json.loads(data.removeprefix("data: "))["group"]["status"] == "cancelled"


def test_people_have_no_ids() -> None:
    assert set(GroupPerson.model_fields) == {"name", "is_you", "is_host", "items", "total"}
