"""User A uses user B's ids on every endpoint and tool that takes one.

The answer must always be "not found", never "forbidden", so that ids cannot be probed.
"""

import re
from collections.abc import Awaitable, Callable

import httpx2
import pytest
from fastapi import FastAPI
from mcp import Client

from app.config import Settings
from app.main import create_app
from app.mcp_server.auth import ApiTokenVerifier
from app.mcp_server.server import create_mcp_server
from tests.test_accounts import new_email, sign_up
from tests.test_tokens import create_token

pytestmark = pytest.mark.anyio


async def token_of_b(client: httpx2.AsyncClient) -> str:
    return str((await create_token(client))["id"])


# How user B gets an id of each kind.
ROUTES: dict[str, Callable[[httpx2.AsyncClient], Awaitable[str]]] = {
    "DELETE /api/tokens/{token_id}": token_of_b,
}
TOOLS: set[str] = set()
# Restaurants and dishes are the same for everyone.
PUBLIC_IDS = {"restaurant_id", "dish_id", "replace_dish_id"}


@pytest.mark.parametrize("route", ROUTES)
async def test_another_users_id_is_not_found(client: httpx2.AsyncClient, route: str) -> None:
    await sign_up(client, new_email())
    their_id = await ROUTES[route](client)
    their_cookies = dict(client.cookies)
    client.cookies.clear()
    await sign_up(client, new_email())

    method, path = route.split(" ")
    url = path[: path.index("{")] + their_id
    reply = await client.request(method, url)
    assert (reply.status_code, reply.json()["code"]) == (404, "NOT_FOUND")

    # It was a real id: its owner can still use it.
    client.cookies.clear()
    client.cookies.update(their_cookies)
    assert (await client.request(method, url)).is_success


async def test_every_route_with_an_id_is_covered(settings: Settings) -> None:
    app: FastAPI = create_app(settings)
    paths = app.openapi()["paths"]
    await app.state.database.close()
    with_id = {
        f"{method.upper()} {path}"
        for path in paths
        if set(re.findall(r"{(\w+)}", path)) - PUBLIC_IDS
        for method in paths[path]
    }
    assert with_id == set(ROUTES)


async def test_every_tool_with_a_private_id_is_covered(settings: Settings) -> None:
    app = create_app(settings)
    mcp = create_mcp_server(settings, ApiTokenVerifier(app.state.database))
    async with Client(mcp) as client:
        tools = (await client.list_tools()).tools
    await app.state.database.close()
    with_id = {
        tool.name
        for tool in tools
        for name in tool.input_schema.get("properties", {})
        if name.endswith("_id") and name not in PUBLIC_IDS
    }
    assert with_id == TOOLS
