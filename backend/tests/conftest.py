import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator

import pytest
import uvicorn
from pydantic import SecretStr

from app.config import Settings
from app.db.engine import Database, create_engine
from app.main import create_app
from tests.database import TestDatabase, test_database

__all__ = ["test_database"]

TOKEN = "test-token"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def settings() -> Settings:
    # _env_file=None keeps a developer's real .env out of the tests.
    return Settings(
        _env_file=None,
        public_api_host="api.twiggy.test",
        web_origin="https://web.twiggy.test",
        skeleton_mcp_token=SecretStr(TOKEN),
    )


@pytest.fixture
def live_url(settings: Settings) -> Iterator[str]:
    """Serve the app on a real port, so tests use the same transport as real clients."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(create_app(settings), host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 10
    while not server.started:
        if time.monotonic() > deadline:
            raise RuntimeError("test server did not start")
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.fixture
async def database(test_database: TestDatabase) -> AsyncIterator[Database]:
    """The database as the app sees it: connected as twiggy_app."""
    database = Database(create_engine(test_database.app_url))
    yield database
    await database.close()
