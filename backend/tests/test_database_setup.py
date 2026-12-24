import asyncio

import httpx2
import pytest
from alembic import command
from pydantic import SecretStr
from sqlalchemy import text

from app.config import Settings
from app.db.engine import create_engine
from app.main import create_app
from tests.database import ALEMBIC, NAME, SERVER, TestDatabase, as_secret, drop, recreate


def test_models_match_the_migrations(test_database: TestDatabase) -> None:
    """Fails if a model was changed without writing a migration."""
    command.check(ALEMBIC)


def test_users_from_before_the_address_book_keep_their_address(
    test_database: TestDatabase, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The live database already has users when 0004 runs."""
    name = f"{NAME}_before"
    url = as_secret(SERVER.set(database=name))
    monkeypatch.setenv("MIGRATION_DATABASE_URL", url.get_secret_value())
    asyncio.run(recreate(name))
    command.upgrade(ALEMBIC, "0003")

    async def run(statement: str) -> list[tuple[object, ...]]:
        engine = create_engine(url)
        async with engine.begin() as connection:
            result = await connection.execute(text(statement))
            rows = [tuple(row) for row in result] if result.returns_rows else []
        await engine.dispose()
        return rows

    asyncio.run(
        run("""
            WITH people AS (
                INSERT INTO users (id, is_eval)
                VALUES (gen_random_uuid(), true), (gen_random_uuid(), true) RETURNING id
            )
            INSERT INTO profiles
                (user_id, display_name, diet, city, locality, address_line, lat, lng)
            SELECT id, 'A', 'veg', 'Pune', 'Kothrud',
                row_number() OVER () || ' Hill Road', 18.5, 73.8
            FROM people
        """)
    )
    command.upgrade(ALEMBIC, "0004")
    rows = asyncio.run(
        run("""
            SELECT a.label, a.address_line, a.locality, p.payment_preference
            FROM profiles p JOIN addresses a ON a.id = p.address_id AND a.user_id = p.user_id
            WHERE (a.address_line, a.city, a.lat, a.lng) = (p.address_line, p.city, p.lat, p.lng)
            ORDER BY 2
        """)
    )
    assert rows == [
        ("Home", "1 Hill Road", "Kothrud", "pay_on_delivery"),
        ("Home", "2 Hill Road", "Kothrud", "pay_on_delivery"),
    ]
    asyncio.run(drop(name))


def test_neon_connection_string_works_unchanged() -> None:
    url = "postgresql://twiggy_app@ep-x.neon.tech/db?sslmode=require&channel_binding=require"
    engine = create_engine(SecretStr(url))
    assert engine.url.drivername == "postgresql+asyncpg"
    assert not engine.url.query


async def get(settings: Settings, path: str) -> httpx2.Response:
    transport = httpx2.ASGITransport(app=create_app(settings))
    async with httpx2.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.get(path)


@pytest.mark.anyio
async def test_ready_when_migrated_and_seeded(
    settings: Settings, test_database: TestDatabase
) -> None:
    ready = settings.model_copy(update={"database_url": test_database.app_url})
    response = await get(ready, "/readyz")
    assert (response.status_code, response.json()) == (200, {"status": "ok"})


@pytest.mark.anyio
async def test_only_readyz_depends_on_the_database(settings: Settings) -> None:
    # Nothing listens on port 1.
    broken = settings.model_copy(
        update={"database_url": SecretStr("postgresql://twiggy_app@127.0.0.1:1/none")}
    )
    assert (await get(broken, "/healthz")).status_code == 200
    response = await get(broken, "/readyz")
    assert (response.status_code, response.json()) == (503, {"status": "database unavailable"})
