"""User A uses user B's ids on every endpoint and tool that takes one.

The answer must always be "not found", never "forbidden", so that ids cannot be probed.
"""

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi import FastAPI
from mcp import Client
from sqlalchemy import select

from app.config import Settings
from app.db.engine import Database
from app.db.models import User
from app.identity import acting_as
from app.main import create_app
from app.mcp_server.server import create_mcp_server
from app.services.checkout import place_order, preview_order
from tests.test_accounts import new_email, sign_up
from tests.test_addresses import OFFICE, add
from tests.test_cart import change
from tests.test_catalog import user
from tests.test_checkout import DOSA
from tests.test_tokens import create_token

pytestmark = pytest.mark.anyio


async def token_of_b(client: httpx2.AsyncClient, _: Database) -> str:
    return str((await create_token(client))["id"])


async def address_of_b(client: httpx2.AsyncClient, _: Database) -> str:
    return str((await add(client))["id"])


async def order_of_b(client: httpx2.AsyncClient, database: Database, sim_speed: int = 1) -> str:
    email = (await client.get("/api/me")).json()["email"]
    async with database.without_user() as session:
        user_id = (await session.scalars(select(User.id).where(User.email == email))).one()
    await change(database, user_id, DOSA)
    preview = await preview_order(database, user_id)
    result = await place_order(database, user_id, preview.confirmation_id, sim_speed)
    assert result.order is not None
    return result.order.id


async def delivered_order_of_b(client: httpx2.AsyncClient, database: Database) -> str:
    """At this speed the 18 minutes take less than a tenth of a second."""
    order_id = await order_of_b(client, database, sim_speed=30_000)
    await asyncio.sleep(0.1)
    return order_id


async def cancelled_order_of_b(client: httpx2.AsyncClient, database: Database) -> str:
    """The stream of an order that goes on would not end."""
    order_id = await order_of_b(client, database)
    assert (await client.post(f"/api/orders/{order_id}/cancel")).is_success
    return order_id


async def chat_of_b(client: httpx2.AsyncClient, _: Database) -> str:
    # No model is needed to answer a button.
    reply = await client.post("/api/chat", json={"action": "preview"})
    return str(json.loads(reply.text.split("data: ")[1].splitlines()[0])["session_id"])


async def group_of_b(client: httpx2.AsyncClient, _: Database) -> str:
    group = (await client.post("/api/groups", json={"restaurant_id": "R085"})).json()
    item = {"dish_id": DOSA, "quantity": 1}
    assert (await client.put(f"/api/groups/{group['id']}/items", json=item)).is_success
    return str(group["id"])


async def cancelled_group_of_b(client: httpx2.AsyncClient, database: Database) -> str:
    """The stream of a group that goes on would not end."""
    group_id = await group_of_b(client, database)
    assert (await client.post(f"/api/groups/{group_id}/cancel")).is_success
    return group_id


# How user B gets an id of each kind, and the error user A must see.
ROUTES: dict[str, tuple[Callable[[httpx2.AsyncClient, Database], Awaitable[str]], str]] = {
    "DELETE /api/addresses/{address_id}": (address_of_b, "NOT_FOUND"),
    "PUT /api/addresses/{address_id}": (address_of_b, "NOT_FOUND"),
    "POST /api/addresses/{address_id}/use": (address_of_b, "NOT_FOUND"),
    "DELETE /api/tokens/{token_id}": (token_of_b, "NOT_FOUND"),
    "GET /api/chat/{session_id}": (chat_of_b, "NOT_FOUND"),
    "GET /api/orders/{order_id}": (order_of_b, "ORDER_NOT_FOUND"),
    "GET /api/orders/{order_id}/events": (cancelled_order_of_b, "ORDER_NOT_FOUND"),
    "POST /api/orders/{order_id}/cancel": (order_of_b, "ORDER_NOT_FOUND"),
    "PUT /api/orders/{order_id}/rating": (delivered_order_of_b, "ORDER_NOT_FOUND"),
    "POST /api/orders/{order_id}/reorder": (order_of_b, "ORDER_NOT_FOUND"),
    "GET /api/groups/{group_id}": (group_of_b, "NOT_FOUND"),
    "GET /api/groups/{group_id}/menu": (group_of_b, "NOT_FOUND"),
    "GET /api/groups/{group_id}/events": (cancelled_group_of_b, "NOT_FOUND"),
    "PUT /api/groups/{group_id}/items": (group_of_b, "NOT_FOUND"),
    "POST /api/groups/{group_id}/close": (group_of_b, "NOT_FOUND"),
    "POST /api/groups/{group_id}/cancel": (group_of_b, "NOT_FOUND"),
}
BODIES: dict[str, dict[str, Any]] = {
    "PUT /api/addresses/{address_id}": OFFICE,
    "PUT /api/orders/{order_id}/rating": {"stars": 5},
    "POST /api/orders/{order_id}/reorder": {},
    "PUT /api/groups/{group_id}/items": {"dish_id": DOSA, "quantity": 2},
    "POST /api/groups/{group_id}/close": {},
}


async def confirmation_of(database: Database, user_id: UUID) -> dict[str, Any]:
    await change(database, user_id, DOSA)
    preview = await preview_order(database, user_id)
    return {"confirmation_id": preview.confirmation_id}


async def order_id_of(database: Database, user_id: UUID) -> dict[str, Any]:
    arguments = await confirmation_of(database, user_id)
    result = await place_order(database, user_id, arguments["confirmation_id"], sim_speed=1)
    assert result.order is not None
    return {"order_id": result.order.id}


# How user B gets the arguments of a tool, and the error user A must see.
TOOLS: dict[str, tuple[Callable[[Database, UUID], Awaitable[dict[str, Any]]], str]] = {
    "place_order": (confirmation_of, "CONFIRMATION_INVALID"),
    "track_order": (order_id_of, "ORDER_NOT_FOUND"),
    "cancel_order": (order_id_of, "ORDER_NOT_FOUND"),
}
# Restaurants and dishes are the same for everyone.
PUBLIC_IDS = {"restaurant_id", "dish_id", "replace_dish_id"}


@pytest.mark.parametrize("route", ROUTES)
async def test_another_users_id_is_not_found(
    client: httpx2.AsyncClient, database: Database, route: str
) -> None:
    get_id, code = ROUTES[route]
    rules: dict[str, Any] = {"diet": "veg", "allergens": [], "budget": None}
    await sign_up(client, new_email(), **rules)
    their_id = await get_id(client, database)
    their_cookies = dict(client.cookies)
    client.cookies.clear()
    await sign_up(client, new_email())

    method, path = route.split(" ")
    url = re.sub(r"{\w+}", their_id, path)
    body = BODIES.get(route)
    reply = await client.request(method, url, json=body)
    assert (reply.status_code, reply.json()["code"]) == (404, code)

    # It was a real id: its owner can still use it.
    client.cookies.clear()
    client.cookies.update(their_cookies)
    assert (await client.request(method, url, json=body)).is_success


@pytest.mark.parametrize("tool", TOOLS)
async def test_another_users_id_is_not_found_by_a_tool(
    settings: Settings, database: Database, tool: str
) -> None:
    get_arguments, code = TOOLS[tool]
    owner, stranger = await user(database), await user(database)
    arguments = await get_arguments(database, owner)
    mcp = create_mcp_server(settings, database)
    for caller in (stranger, owner):
        with acting_as(caller):
            async with Client(mcp) as client:
                result = await client.call_tool(tool, arguments)
        # It was a real id: its owner can still use it.
        assert result.is_error == (caller == stranger)
        assert (code in str(result.content)) == (caller == stranger)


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


async def test_every_tool_with_a_private_id_is_covered(
    settings: Settings, database: Database
) -> None:
    async with Client(create_mcp_server(settings, database)) as client:
        tools = (await client.list_tools()).tools
    with_id = {
        tool.name
        for tool in tools
        for name in tool.input_schema.get("properties", {})
        if name.endswith("_id") and name not in PUBLIC_IDS
    }
    assert with_id == set(TOOLS)
