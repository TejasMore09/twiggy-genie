"""The MCP endpoint over real HTTP: auth, host check and a tool call."""

from collections.abc import Generator
from typing import Any

import httpx2
import pytest
from mcp import Client

LIST_TOOLS: dict[str, Any] = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
MCP_HEADERS = {"Accept": "application/json, text/event-stream"}


class BearerAuth(httpx2.Auth):
    def __init__(self, token: str) -> None:
        self._token = token

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


@pytest.fixture
def token(live_url: str) -> str:
    """Obtained the way the automated tests in the brief do it."""
    reply = httpx2.post(f"{live_url}/api/eval/token", json={"diet": "veg", "city": "Pune"})
    return str(reply.json()["token"])


def test_healthz_needs_no_token(live_url: str) -> None:
    response = httpx2.get(f"{live_url}/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "commit": "local"}


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer wrong"}, {"Authorization": "Bearer twg_wrong"}]
)
def test_missing_or_wrong_token_is_401(live_url: str, headers: dict[str, str]) -> None:
    response = httpx2.post(f"{live_url}/mcp", json=LIST_TOOLS, headers=MCP_HEADERS | headers)
    assert response.status_code == 401
    # We have no OAuth server, so we must not point clients at one.
    assert "resource_metadata" not in response.headers["WWW-Authenticate"]


@pytest.mark.parametrize(
    "path",
    [
        "/.well-known/oauth-protected-resource",
        "/.well-known/oauth-protected-resource/mcp",
        "/.well-known/oauth-authorization-server",
    ],
)
def test_no_oauth_metadata_is_published(live_url: str, path: str) -> None:
    assert httpx2.get(f"{live_url}{path}").status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["auto", "legacy"])
async def test_client_lists_and_calls_tool(live_url: str, token: str, mode: Any) -> None:
    async with Client(f"{live_url}/mcp", auth=BearerAuth(token), mode=mode) as client:
        assert "Only after the user says yes, call place_order" in (client.instructions or "")
        assert len((await client.list_tools()).tools) == 8
        result = await client.call_tool("view_cart")
    assert not result.is_error and result.structured_content is not None
    # The profile the token was created with.
    assert result.structured_content["delivery_address"]["city"] == "Pune"


def test_limit_per_token(live_url: str, token: str) -> None:
    def call(authorization: str) -> httpx2.Response:
        headers = MCP_HEADERS | {"Authorization": authorization}
        return http.post(f"{live_url}/mcp", json=LIST_TOOLS, headers=headers)

    with httpx2.Client() as http:
        assert {call(f"Bearer {token}").status_code for _ in range(600)} == {200}
        # Writing the scheme differently does not give a fresh limit.
        for scheme in ("Bearer", "bearer"):
            refused = call(f"{scheme} {token}")
            assert (refused.status_code, refused.json()["code"]) == (429, "RATE_LIMITED")
            assert 1 <= int(refused.headers["Retry-After"]) <= 61
        rules = {"diet": "veg", "city": "Pune"}
        other = http.post(f"{live_url}/api/eval/token", json=rules).json()["token"]
        assert call(f"Bearer {other}").status_code == 200


@pytest.mark.parametrize(
    ("host", "expected"),
    [("api.twiggy.test", 200), ("attacker.example", 421)],
)
def test_only_the_public_host_is_served(
    live_url: str, token: str, host: str, expected: int
) -> None:
    headers = MCP_HEADERS | {"Authorization": f"Bearer {token}", "Host": host}
    response = httpx2.post(f"{live_url}/mcp", json=LIST_TOOLS, headers=headers)
    assert response.status_code == expected
