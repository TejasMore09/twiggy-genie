"""Spike 1, kept as a test: the user's identity reaches tools through the in-process client."""

import anyio
import anyio.lowlevel
import pytest
from mcp import Client
from mcp.server import MCPServer

from app.config import Settings
from app.identity import acting_as
from app.mcp_server.auth import SkeletonTokenVerifier
from app.mcp_server.server import create_mcp_server

pytestmark = pytest.mark.anyio


@pytest.fixture
def mcp(settings: Settings) -> MCPServer:
    return create_mcp_server(settings, SkeletonTokenVerifier(None))


async def test_identity_reaches_the_tool(mcp: MCPServer) -> None:
    with acting_as("user-a"):
        async with Client(mcp) as client:
            result = await client.call_tool("whoami")
    assert result.structured_content == {"user_id": "user-a"}


async def test_without_identity_the_tool_refuses(mcp: MCPServer) -> None:
    async with Client(mcp) as client:
        result = await client.call_tool("whoami")
    assert result.is_error


async def test_concurrent_users_do_not_mix(mcp: MCPServer) -> None:
    seen: dict[str, list[str]] = {}

    async def run(user_id: str) -> None:
        with acting_as(user_id):
            async with Client(mcp) as client:
                for _ in range(5):
                    result = await client.call_tool("whoami")
                    assert result.structured_content is not None
                    seen.setdefault(user_id, []).append(result.structured_content["user_id"])
                    await anyio.lowlevel.checkpoint()

    async with anyio.create_task_group() as tasks:
        for number in range(20):
            tasks.start_soon(run, f"user-{number}")

    assert seen == {f"user-{n}": [f"user-{n}"] * 5 for n in range(20)}
