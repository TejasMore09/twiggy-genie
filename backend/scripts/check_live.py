"""Check a deployment from the outside, the way real clients reach it.

    uv run python -m scripts.check_live --api https://API_HOST --web https://WEB_HOST

It needs no secrets. The MCP token comes from the public test token endpoint, so every run
creates one test user.
Add --long to check that a stream longer than 120 seconds is not cut off by the web host.
"""

import argparse
import sys
import time
from collections.abc import Generator

import anyio
import httpx2
from mcp import Client

TOOLS = [
    "search_restaurants",
    "get_menu",
    "add_to_cart",
    "view_cart",
    "preview_order",
    "place_order",
    "track_order",
    "cancel_order",
]


class BearerAuth(httpx2.Auth):
    def __init__(self, token: str) -> None:
        self._token = token

    def auth_flow(self, request: httpx2.Request) -> Generator[httpx2.Request, httpx2.Response]:
        request.headers["Authorization"] = f"Bearer {self._token}"
        yield request


def report(name: str, passed: bool, detail: str) -> bool:
    print(f"{'PASS' if passed else 'FAIL'}  {name}: {detail}")
    return passed


async def check_status(
    http: httpx2.AsyncClient, name: str, method: str, url: str, expected: int
) -> bool:
    response = await http.request(method, url)
    return report(name, response.status_code == expected, f"HTTP {response.status_code}")


async def check_mcp_tool(http: httpx2.AsyncClient, api: str) -> bool:
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": 500}
    reply = await http.post(f"{api}/api/eval/token", json=profile)
    if not report("Test token", reply.status_code == 200, f"HTTP {reply.status_code}"):
        return False
    try:
        async with Client(f"{api}/mcp", auth=BearerAuth(reply.json()["token"])) as client:
            names = [tool.name for tool in (await client.list_tools()).tools]
            result = await client.call_tool("search_restaurants", {"limit": 10})
    except Exception as error:  # the SDK wraps HTTP errors in several exception types
        return report("MCP tools", False, type(error).__name__)
    found = (result.structured_content or {}).get("restaurants", [])
    dishes = [dish for restaurant in found for dish in restaurant["matching_dishes"]]
    safe = all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] for d in dishes)
    detail = f"{len(names)} tools, {len(dishes)} dishes, all allowed: {safe}"
    return report("MCP tools", names == TOOLS and bool(dishes) and safe, detail)


async def check_order(http: httpx2.AsyncClient, api: str) -> bool:
    """Order over budget: the first yes must not be enough, and the second one must be."""
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    token = (await http.post(f"{api}/api/eval/token", json=profile)).json().get("token", "")
    seen = []
    try:
        async with Client(f"{api}/mcp", auth=BearerAuth(token)) as client:
            made_up = await client.call_tool("place_order", {"confirmation_id": "conf_made_up"})
            # Two Mysore Masala Dosas for 272 rupees each.
            await client.call_tool("add_to_cart", {"dish_id": "D2114", "quantity": 2})
            reply = await client.call_tool("preview_order")
            for _ in range(2):
                shown = reply.structured_content or {}
                arguments = {"confirmation_id": shown.get("confirmation_id")}
                reply = await client.call_tool("place_order", arguments)
                seen.append((reply.structured_content or {}).get("status"))
    except Exception as error:  # the SDK wraps HTTP errors in several exception types
        return report("Order with two confirmations", False, type(error).__name__)
    order = (reply.structured_content or {}).get("order") or {}
    passed = (
        made_up.is_error
        and seen == ["reconfirmation_required", "placed"]
        and order.get("total") == 544
    )
    if not report("Order with two confirmations", passed, f"{seen}, total {order.get('total')}"):
        return False
    return await check_tracking(http, api, token, order["id"])


async def check_tracking(http: httpx2.AsyncClient, api: str, token: str, order_id: str) -> bool:
    """The order that was just placed can still be cancelled, and the history shows that."""
    http.headers["Authorization"] = f"Bearer {token}"
    try:
        url = f"{api}/api/orders/{order_id}"
        tracked = (await http.get(url)).json()
        cancelled = (await http.post(f"{url}/cancel")).json()
        history = (await http.get(f"{api}/api/orders")).json()
    finally:
        del http.headers["Authorization"]
    seen = [tracked.get("status"), cancelled.get("status")]
    listed = [(order["id"], order["status"]) for order in history.get("orders", [])]
    passed = seen[0] in ("PLACED", "ACCEPTED") and listed == [(order_id, "CANCELLED")]
    return report("Track, cancel and history", passed, f"{seen}, {len(listed)} order in history")


async def check_stream(http: httpx2.AsyncClient, web: str, ticks: int) -> bool:
    """One event is sent per second, so buffering shows up as events arriving together."""
    arrivals: list[float] = []
    async with http.stream("POST", f"{web}/api/spike/stream?ticks={ticks}") as response:
        try:
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    arrivals.append(time.monotonic())
        except httpx2.TransportError as error:
            print(f"      stream ended early: {type(error).__name__}")
    seconds = arrivals[-1] - arrivals[0] if arrivals else 0.0
    passed = len(arrivals) == ticks and seconds >= (ticks - 1) * 0.8
    return report(
        f"{ticks} s stream through the web app",
        passed,
        f"HTTP {response.status_code}, {len(arrivals)} of {ticks} events over {seconds:.1f} s",
    )


async def main(api: str, web: str, long: bool) -> bool:
    # Generous timeout: a sleeping free instance needs about a minute to wake up.
    async with httpx2.AsyncClient(timeout=90) as http:
        metadata = f"{api}/.well-known/oauth-protected-resource"
        results = [
            await check_status(http, "API is up", "GET", f"{api}/healthz", 200),
            await check_status(http, "Database is ready", "GET", f"{api}/readyz", 200),
            await check_status(http, "MCP refuses a missing token", "POST", f"{api}/mcp", 401),
            await check_status(http, "No OAuth metadata", "GET", metadata, 404),
            await check_mcp_tool(http, api),
            await check_order(http, api),
            await check_status(http, "Web page loads", "GET", web, 200),
            await check_status(http, "Web app reaches the API", "GET", f"{web}/healthz", 200),
            await check_stream(http, web, 8),
        ]
        if long:
            results.append(await check_stream(http, web, 150))
    return all(results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Check a live deployment.")
    parser.add_argument("--api", required=True, help="for example https://name.onrender.com")
    parser.add_argument("--web", required=True, help="for example https://name.vercel.app")
    parser.add_argument("--long", action="store_true", help="also run a 150 second stream")
    args = parser.parse_args()
    passed = anyio.run(main, args.api.rstrip("/"), args.web.rstrip("/"), args.long)
    sys.exit(0 if passed else 1)
