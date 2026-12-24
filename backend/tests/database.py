"""A fresh, seeded database for the tests, on a local Postgres."""

import asyncio
import os
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from alembic import command
from alembic.config import Config
from pydantic import SecretStr
from sqlalchemy import URL, make_url, text

from app.config import REPO_ROOT
from app.db.engine import create_engine
from app.seed import seed

ALEMBIC = Config(REPO_ROOT / "backend" / "alembic.ini")
SERVER = make_url(
    os.environ.get("TEST_DATABASE_URL", "postgresql://postgres@127.0.0.1:25432/postgres")
)
# Another name lets two test runs use the same server at the same time.
NAME = os.environ.get("TEST_DATABASE_NAME", "twiggy_test")


@dataclass(frozen=True)
class TestDatabase:
    __test__ = False  # not a test class, whatever pytest thinks of the name

    app_url: SecretStr
    owner_url: SecretStr


def as_secret(url: URL) -> SecretStr:
    return SecretStr(url.render_as_string(hide_password=False))


async def _on_server(*statements: str) -> None:
    engine = create_engine(as_secret(SERVER))
    async with engine.connect() as connection:
        connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
        for statement in statements:
            await connection.execute(text(statement))
    await engine.dispose()


async def drop(name: str) -> None:
    await _on_server(f"DROP DATABASE IF EXISTS {name} WITH (FORCE)")


async def recreate(name: str) -> None:
    await drop(name)
    await _on_server(f"CREATE DATABASE {name}")


async def fill(owner_url: SecretStr) -> None:
    engine = create_engine(owner_url)
    async with engine.begin() as connection:
        await seed(connection)
    await engine.dispose()


@pytest.fixture(scope="session")
def test_database() -> Iterator[TestDatabase]:
    # This fixture deletes a database, so it only ever runs against this computer.
    if SERVER.host not in ("127.0.0.1", "localhost"):
        pytest.exit("TEST_DATABASE_URL must point at a local database")
    try:
        asyncio.run(recreate(NAME))
    except OSError:
        pytest.fail("No local Postgres. Start one with: docker compose up -d", pytrace=False)

    owner = as_secret(SERVER.set(database=NAME))
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("MIGRATION_DATABASE_URL", owner.get_secret_value())
        command.upgrade(ALEMBIC, "head")
        asyncio.run(fill(owner))
        yield TestDatabase(
            app_url=as_secret(SERVER.set(database=NAME, username="twiggy_app", password=None)),
            owner_url=owner,
        )
