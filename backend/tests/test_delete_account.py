"""After deleting an account nothing of it is left, and nobody else's rows are touched."""

import httpx2
import pytest
from sqlalchemy import func, insert, select, text
from sqlalchemy.exc import DBAPIError

from app.db.engine import Database, create_engine
from app.db.models import ApiToken, Base, LlmCall, LoginSession, User
from tests.database import TestDatabase
from tests.factories import create_user_with_history
from tests.test_accounts import PASSWORD, new_email, sign_up
from tests.test_tokens import create_token

pytestmark = pytest.mark.anyio

WITH_USER = sorted(name for name, table in Base.metadata.tables.items() if "user_id" in table.c)


async def rows_of(owner: Database, user_id: object) -> dict[str, int]:
    """How many rows each table has for this user. The owner sees the rows of everyone."""
    counts = {}
    async with owner.without_user() as session:
        for name in WITH_USER:
            table = Base.metadata.tables[name]
            query = select(func.count()).select_from(table).where(table.c.user_id == user_id)
            counts[name] = await session.scalar(query) or 0
        query = select(func.count()).select_from(User).where(User.id == user_id)
        counts["users"] = await session.scalar(query) or 0
    return counts


async def full_user(database: Database) -> object:
    """A user with a row in every table that has a user."""
    user_id = await create_user_with_history(database)
    async with database.for_user(user_id) as session:
        later = func.now() + text("interval '1 day'")
        session.add(LoginSession(user_id=user_id, token_hash=user_id.bytes, expires_at=later))
        session.add(
            ApiToken(
                user_id=user_id, name="x", prefix="x", token_hash=user_id.bytes, expires_at=later
            )
        )
        await session.flush()
        await session.execute(
            insert(LlmCall).values(
                user_id=user_id,
                turn_id=user_id,
                provider="p",
                model="m",
                input_tokens=1,
                output_tokens=1,
                cost_usd=0,
                latency_ms=1,
                status="ok",
            )
        )
    return user_id


async def test_nothing_is_left(database: Database, test_database: TestDatabase) -> None:
    """A new table with a user fails here until the function deletes it too."""
    owner = Database(create_engine(test_database.owner_url))
    me, other = await full_user(database), await full_user(database)
    before = await rows_of(owner, other)
    assert min((await rows_of(owner, me)).values()) == 1, "this test must fill every table"

    async with database.for_user(me) as session:  # type: ignore[arg-type]
        await session.execute(text("SELECT delete_my_account()"))

    assert set((await rows_of(owner, me)).values()) == {0}
    assert await rows_of(owner, other) == before
    async with owner.without_user() as session:
        # What the model call cost still counts towards the daily limit.
        query = select(LlmCall.user_id).where(LlmCall.turn_id == me)
        assert (await session.scalars(query)).all() == [None]
    await owner.close()


async def test_the_function_needs_a_user(database: Database) -> None:
    with pytest.raises(DBAPIError):
        async with database.without_user() as session:
            await session.execute(text("SELECT delete_my_account()"))


async def test_only_the_app_may_call_the_function(database: Database) -> None:
    async with database.without_user() as session:
        grants = await session.scalar(
            text("SELECT proacl::text FROM pg_proc WHERE proname = 'delete_my_account'")
        )
    # An entry that starts with "=" would be for everyone.
    assert grants is not None
    names = {entry.split("=")[0] for entry in grants.strip("{}").split(",")}
    assert "twiggy_app" in names and "" not in names and len(names) == 2


async def test_delete_with_the_password(client: httpx2.AsyncClient) -> None:
    email = new_email()
    await sign_up(client, email)
    token = (await create_token(client))["token"]
    cookies = dict(client.cookies)

    wrong = await client.post("/api/account/delete", json={"password": "wrong horse"})
    assert (wrong.status_code, wrong.json()["code"]) == (403, "WRONG_PASSWORD")
    assert (await client.get("/api/me")).is_success

    assert (
        await client.post("/api/account/delete", json={"password": PASSWORD})
    ).status_code == 204
    assert not client.cookies
    client.cookies.update(cookies)
    assert (await client.get("/api/me")).status_code == 401
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.get("/api/me", headers=headers)).status_code == 401
    login = {"email": email, "password": PASSWORD}
    assert (await client.post("/api/auth/login", json=login)).status_code == 401
    # The email is free again.
    assert (await sign_up(client, email)).status_code == 201


async def test_an_assistant_cannot_delete_the_account(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    headers = {"Authorization": f"Bearer {(await create_token(client))['token']}"}
    client.cookies.clear()
    body = {"password": PASSWORD}
    reply = await client.post("/api/account/delete", json=body, headers=headers)
    assert reply.status_code == 401
    assert (await client.get("/api/me", headers=headers)).is_success


async def test_guessing_the_password_is_slowed_down(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    body = {"password": "guess"}
    codes = [(await client.post("/api/account/delete", json=body)).status_code for _ in range(6)]
    assert codes == [403] * 5 + [429]
