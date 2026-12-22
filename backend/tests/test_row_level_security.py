"""One user can never reach another user's rows, even when a query forgets to filter."""

import anyio
import pytest
from sqlalchemy import delete, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.db.engine import Database
from app.db.models import Base, Cart, CartItem, Dish, Order
from tests.factories import confirmation, create_user, create_user_with_history, order, profile

pytestmark = pytest.mark.anyio

# Read before the user is known, or summed over all users. See DESIGN.md section 3.
WITHOUT_RLS = {"sessions", "api_tokens", "llm_calls"}
USER_OWNED = sorted(
    name
    for name, table in Base.metadata.tables.items()
    if "user_id" in table.columns and name not in WITHOUT_RLS
)


async def test_app_role_cannot_bypass_row_level_security(database: Database) -> None:
    async with database.without_user() as session:
        role = await session.execute(
            text(
                "SELECT rolname, rolsuper OR rolbypassrls OR rolcreaterole, "
                "(SELECT count(*) FROM pg_tables WHERE tableowner = current_user) "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
    # Table owners also skip row-level security, so the app must own nothing.
    assert tuple(role.one()) == ("twiggy_app", False, 0)


@pytest.mark.parametrize("table", USER_OWNED)
async def test_query_without_a_filter_returns_only_own_rows(database: Database, table: str) -> None:
    """A new user-owned table fails here until it has a policy."""
    await create_user_with_history(database)
    me = await create_user_with_history(database)
    async with database.for_user(me) as session:
        owners = (await session.scalars(select(Base.metadata.tables[table].c.user_id))).all()
    assert owners == [me]


async def test_cannot_change_or_delete_another_users_rows(database: Database) -> None:
    other = await create_user_with_history(database)
    me = await create_user(database)
    async with database.for_user(me) as session:
        await session.execute(update(CartItem).values(quantity=50))
        await session.execute(delete(CartItem))
    async with database.for_user(other) as session:
        assert (await session.scalars(select(CartItem.quantity))).all() == [1]


async def test_cannot_create_rows_for_another_user(database: Database) -> None:
    other = await create_user(database)
    me = await create_user(database)
    with pytest.raises(DBAPIError, match="row-level security"):
        async with database.for_user(me) as session:
            session.add(Cart(user_id=other))


async def test_cannot_put_items_in_another_users_cart(database: Database) -> None:
    other = await create_user_with_history(database)
    async with database.for_user(other) as session:
        their_cart = (await session.scalars(select(Cart.id))).one()
    me = await create_user(database)
    with pytest.raises(IntegrityError, match="fk_cart_items"):
        async with database.for_user(me) as session:
            session.add(CartItem(cart_id=their_cart, user_id=me, dish_id="D0002", quantity=1))


async def test_reading_user_rows_without_a_user_fails(database: Database) -> None:
    user = await create_user_with_history(database)
    # Use the connection once first, to prove that the user does not stay on it.
    async with database.for_user(user) as session:
        assert len((await session.scalars(select(Order))).all()) == 1
    with pytest.raises(DBAPIError):
        async with database.without_user() as session:
            await session.scalars(select(Order))


async def test_users_do_not_mix_on_shared_connections(database: Database) -> None:
    users = [await create_user_with_history(database) for _ in range(5)]
    seen = []

    async def read_own_cart(position: int) -> None:
        user = users[position % len(users)]
        async with database.for_user(user) as session:
            await session.execute(text("SELECT pg_sleep(0.01)"))
            seen.append((await session.scalars(select(Cart.user_id))).all() == [user])

    async with anyio.create_task_group() as tasks:
        for position in range(50):
            tasks.start_soon(read_own_cart, position)
    assert seen == [True] * 50


async def test_app_cannot_change_the_menu_or_a_placed_order(database: Database) -> None:
    user = await create_user_with_history(database)
    for statement in (
        update(Dish).values(price_paise=1),
        update(Order).values(total_paise=1),
        delete(Order),
    ):
        with pytest.raises(DBAPIError, match="permission denied"):
            async with database.for_user(user) as session:
                await session.execute(statement)


async def test_only_one_active_cart_and_one_order_per_confirmation(database: Database) -> None:
    user = await create_user_with_history(database)
    with pytest.raises(IntegrityError, match="uq_carts_one_active_per_user"):
        async with database.for_user(user) as session:
            session.add(Cart(user_id=user))
    with pytest.raises(IntegrityError, match="uq_orders_confirmation_id"):
        async with database.for_user(user) as session:
            used = (await session.scalars(select(Order.confirmation_id))).one()
            session.add(order(user, used))


async def test_second_stage_confirmation_needs_a_first_one(database: Database) -> None:
    user = await create_user_with_history(database)
    with pytest.raises(IntegrityError, match="stage_has_parent"):
        async with database.for_user(user) as session:
            cart_id = (await session.scalars(select(Cart.id))).one()
            session.add(confirmation(user, cart_id, stage=2))


@pytest.mark.parametrize(
    ("change", "constraint"),
    [
        ({"diet": "vegan"}, "diet_known"),
        ({"city": "Kolkata"}, "city_known"),
        ({"allergens": ["sesame"]}, "allergens_known"),
        ({"budget_paise": 0}, "budget_positive"),
    ],
)
async def test_profile_rejects_unknown_values(
    database: Database, change: dict[str, object], constraint: str
) -> None:
    user = await create_user_with_history(database)
    with pytest.raises(IntegrityError, match=constraint):
        async with database.for_user(user) as session:
            await session.merge(profile(user, **change))
