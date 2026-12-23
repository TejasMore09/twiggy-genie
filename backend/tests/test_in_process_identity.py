"""Spike 1, kept as a test: the user's identity reaches tools through the in-process client."""

from uuid import UUID, uuid4

import anyio
import anyio.lowlevel
import pytest
from mcp import Client
from mcp.server import MCPServer

from app.config import Settings
from app.db.engine import Database
from app.identity import acting_as
from app.mcp_server.auth import ApiTokenVerifier
from app.mcp_server.server import create_mcp_server

pytestmark = pytest.mark.anyio


@pytest.fixture
def mcp(settings: Settings, database: Database) -> MCPServer:
    return create_mcp_server(settings, ApiTokenVerifier(database))


async def test_identity_reaches_the_tool(mcp: MCPServer) -> None:
    user_id = uuid4()
    with acting_as(user_id):
        async with Client(mcp) as client:
            result = await client.call_tool("whoami")
    assert result.structured_content == {"user_id": str(user_id)}


async def test_without_identity_the_tool_refuses(mcp: MCPServer) -> None:
    async with Client(mcp) as client:
        result = await client.call_tool("whoami")
    assert result.is_error


async def test_concurrent_users_do_not_mix(mcp: MCPServer) -> None:
    users = [uuid4() for _ in range(20)]
    seen: dict[UUID, list[str]] = {}

    async def run(user_id: UUID) -> None:
        with acting_as(user_id):
            async with Client(mcp) as client:
                for _ in range(5):
                    result = await client.call_tool("whoami")
                    assert result.structured_content is not None
                    seen.setdefault(user_id, []).append(result.structured_content["user_id"])
                    await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tasks:
        for user in users:
            tasks.start_soon(run, user)

    assert seen == {user: [str(user)] * 5 for user in users}
