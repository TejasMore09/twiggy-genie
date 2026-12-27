import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from typing import Any
from uuid import uuid4

import anyio
import httpx2
import pytest
from mcp import Client
from mcp.types import CallToolResult

from tests.test_mcp_http import BearerAuth


class Shopper:
    """An assistant acting for one user."""

    def __init__(self, client: Client, token: str) -> None:
        self.client = client
        self.token = token

    async def _call(self, tool: str, arguments: dict[str, Any]) -> CallToolResult:
        result = await self.client.call_tool(tool, arguments)
        assert isinstance(result, CallToolResult)
        return result

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        result = await self._call(tool, arguments)
        assert not result.is_error, result.content
        content: dict[str, Any] | None = result.structured_content
        assert content is not None
        return content

    async def refused(self, tool: str, **arguments: Any) -> str:
        """The error code."""
        result = await self._call(tool, arguments)
        assert result.is_error, f"{tool} should have been refused"
        [content] = result.content
        assert content.type == "text"
        return str(json.loads(content.text)["code"])

    async def order(self, confirmation_id: str) -> dict[str, Any]:
        return await self.call("place_order", confirmation_id=confirmation_id)


type Shop = Callable[..., AbstractAsyncContextManager[Shopper]]


async def create_token(api: str, profile: dict[str, Any]) -> str:
    # The suite needs more users than one address may create at once. A local server believes this
    # header, so there the suite need not wait. The live site gets the real address.
    is_local = httpx2.URL(api).host == "127.0.0.1"
    headers = {"CF-Connecting-IP": str(uuid4())} if is_local else {}
    while True:
        async with httpx2.AsyncClient(timeout=60, headers=headers) as http:
            reply = await http.post(f"{api}/api/eval/token", json=profile)
        if reply.status_code != 429:
            break
        await anyio.sleep(int(reply.headers["Retry-After"]))
    assert reply.status_code == 200, reply.text
    return str(reply.json()["token"])


@pytest.fixture
def api(request: pytest.FixtureRequest) -> str:
    deployed: str | None = request.config.getoption("--api")
    return deployed.rstrip("/") if deployed else str(request.getfixturevalue("live_url"))


@pytest.fixture
def shop(api: str) -> Shop:
    """`async with shop(diet="veg", city="Pune") as shopper` creates a fresh user, or
    `shop(token=...)` comes back as an earlier one."""

    @asynccontextmanager
    async def connect(token: str = "", **profile: Any) -> AsyncIterator[Shopper]:
        token = token or await create_token(api, {"diet": "nonveg", "city": "Bengaluru"} | profile)
        async with Client(f"{api}/mcp", auth=BearerAuth(token)) as client:
            yield Shopper(client, token)

    return connect
