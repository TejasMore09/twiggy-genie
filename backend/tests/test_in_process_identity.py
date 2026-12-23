"""Spike 1, kept as a test: the user's identity reaches tools through the in-process client."""

from uuid import UUID

import anyio
import anyio.lowlevel
import pytest
from mcp import Client
from mcp.server import MCPServer

from app.config import Settings
from app.db.engine import Database
from app.identity import acting_as
from app.mcp_server.server import create_mcp_server
from tests.test_catalog import user

pytestmark = pytest.mark.anyio


@pytest.fixture
def mcp(settings: Settings, database: Database) -> MCPServer:
    return create_mcp_server(settings, database)


async def test_identity_reaches_the_tool(mcp: MCPServer, database: Database) -> None:
    with acting_as(await user(database, budget=321)):
        async with Client(mcp) as client:
            result = await client.call_tool("view_cart")
    assert result.structured_content is not None
    assert result.structured_content["budget"] == 321


async def test_without_identity_the_tool_refuses(mcp: MCPServer) -> None:
    async with Client(mcp) as client:
        result = await client.call_tool("view_cart")
    assert result.is_error
    assert "NOT_AUTHENTICATED" in str(result.content)


async def test_concurrent_users_do_not_mix(mcp: MCPServer, database: Database) -> None:
    # Each user has a different budget, so the cart shows whose it is.
    users = {await user(database, budget=budget): budget for budget in range(101, 121)}
    seen: dict[UUID, list[int]] = {}

    async def run(user_id: UUID) -> None:
        with acting_as(user_id):
            async with Client(mcp) as client:
                for _ in range(5):
                    result = await client.call_tool("view_cart")
                    assert result.structured_content is not None
                    seen.setdefault(user_id, []).append(result.structured_content["budget"])
                    await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tasks:
        for user_id in users:
            tasks.start_soon(run, user_id)

    assert seen == {user_id: [budget] * 5 for user_id, budget in users.items()}
