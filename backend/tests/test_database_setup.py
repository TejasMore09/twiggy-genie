import httpx2
import pytest
from alembic import command
from pydantic import SecretStr

from app.config import Settings
from app.db.engine import create_engine
from app.main import create_app
from tests.database import ALEMBIC, TestDatabase


def test_models_match_the_migrations(test_database: TestDatabase) -> None:
    """Fails if a model was changed without writing a migration."""
    command.check(ALEMBIC)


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
