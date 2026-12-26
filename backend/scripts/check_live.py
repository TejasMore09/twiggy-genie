"""Check a deployment from the outside, the way real clients reach it.

    uv run python -m scripts.check_live --api https://API_HOST --web https://WEB_HOST

It needs no secrets. The tokens come from the public test token endpoint, so every run creates
six test users, and three accounts with made-up emails, which it deletes again. The conversation
with Genie uses about six calls of the free models, and the voice check one of each voice model.
"""

import argparse
import io
import json
import math
import secrets
import sys
import time
import wave
from collections.abc import Generator
from typing import Any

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


async def check_order(http: httpx2.AsyncClient, api: str, web: str) -> bool:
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
    return await check_tracking(http, api, web, token, order["id"])


async def check_tracking(
    http: httpx2.AsyncClient, api: str, web: str, token: str, order_id: str
) -> bool:
    """The order that was just placed can still be cancelled, the history shows that, and an open
    page of the web app hears it at once."""
    http.headers["Authorization"] = f"Bearer {token}"
    try:
        url = f"{api}/api/orders/{order_id}"
        tracked = (await http.get(url)).json()
        live, delay, cancelled = await _follow_and_cancel(http, web, url, order_id)
        history = (await http.get(f"{api}/api/orders")).json()
        again = await check_again(http, url)
    finally:
        del http.headers["Authorization"]
    seen = [tracked.get("status"), cancelled.get("status")]
    listed = [(order["id"], order["status"]) for order in history.get("orders", [])]
    passed = seen[0] in ("PLACED", "ACCEPTED") and listed == [(order_id, "CANCELLED")]
    passed = report("Track, cancel and history", passed, f"{seen}, {len(listed)} order in history")
    # The website passes the stream on. If something on the way collected it, it would come late.
    is_live = live[:1] == seen[:1] and live[-1:] == ["CANCELLED"] and delay < 3
    detail = f"{live}, {delay:.1f} s after cancelling"
    return report("Live tracking through the web app", is_live, detail) and passed and again


async def check_again(http: httpx2.AsyncClient, url: str) -> bool:
    """The dishes of the cancelled order come back, and an order that never arrived cannot be
    rated. Nobody waits here for a delivery, so saving a rating is left to the tests."""
    refused = await http.put(f"{url}/rating", json={"stars": 5})
    reply = await http.post(f"{url}/reorder", json={})
    added = [
        (line["dish_id"], line["quantity"])
        for line in reply.json().get("cart", {}).get("items", [])
    ]
    code = refused.json().get("code")
    passed = code == "CANNOT_RATE" and added == [("D2114", 2)]
    return report("Order again, and no early rating", passed, f"{code}, in the cart: {added}")


async def _follow_and_cancel(
    http: httpx2.AsyncClient, web: str, url: str, order_id: str
) -> tuple[list[str], float, dict[str, Any]]:
    """What the stream says while the order is cancelled, and how long that took to arrive."""
    live: list[str] = []
    cancelled: dict[str, Any] = {}
    started = time.monotonic()
    with anyio.move_on_after(20):
        async with http.stream("GET", f"{web}/api/orders/{order_id}/events") as stream:
            async for line in stream.aiter_lines():
                if not line.startswith("data: "):
                    continue
                live.append(json.loads(line.removeprefix("data: "))["order"]["status"])
                if not cancelled:
                    started = time.monotonic()
                    cancelled = (await http.post(f"{url}/cancel")).json()
    return live, time.monotonic() - started, cancelled


async def say(
    http: httpx2.AsyncClient, web: str, body: dict[str, str]
) -> tuple[dict[str, dict[str, Any]], float]:
    """The last event of each kind, and the seconds between the first and the last event."""
    events: dict[str, dict[str, Any]] = {}
    arrivals: list[float] = []
    async with http.stream("POST", f"{web}/api/chat", json=body) as response:
        name = ""
        async for line in response.aiter_lines():
            if line.startswith("event: "):
                name = line.removeprefix("event: ")
            elif line.startswith("data: "):
                arrivals.append(time.monotonic())
                events[name] = json.loads(line.removeprefix("data: "))
        if response.status_code != 200:
            events["error"] = {"code": f"HTTP {response.status_code}"}
    return events, arrivals[-1] - arrivals[0] if arrivals else 0.0


def confirmation_of(shown: dict[str, Any]) -> dict[str, str]:
    """The message of the button "Confirm" under a preview."""
    return {
        "action": "confirm",
        "confirmation_id": shown["preview"]["preview"]["confirmation_id"],
        "session_id": shown["turn.started"]["session_id"],
    }


async def check_checkout(http: httpx2.AsyncClient, web: str, api: str) -> bool:
    """What the checkout page does: choose an offer and a way to pay, look, and confirm. No model
    takes part. An offer that is taken off after the preview must stop the order."""
    profile = {"diet": "veg", "allergens": [], "city": "Bengaluru"}
    token = (await http.post(f"{api}/api/eval/token", json=profile)).json().get("token", "")
    http.headers["Authorization"] = f"Bearer {token}"
    try:
        # The same two dosas for 544 rupees as above.
        dosas = {"dish_id": "D2114", "quantity": 2}
        cart = (await http.post(f"{web}/api/cart/items", json=dosas)).json()
        [offer] = cart["available_offers"]
        await http.put(f"{web}/api/cart/offer", json={"code": offer["code"]})
        look = {"action": "preview", "payment_method": "upi_demo"}
        shown, _ = await say(http, web, look)
        await http.put(f"{web}/api/cart/offer", json={"code": None})
        changed, _ = await say(http, web, confirmation_of(shown))
        full = changed["preview"]["preview"]["total"]
        await http.put(f"{web}/api/cart/offer", json={"code": offer["code"]})
        shown, _ = await say(http, web, look | {"session_id": shown["turn.started"]["session_id"]})
        done, _ = await say(http, web, confirmation_of(shown))
    except (KeyError, ValueError) as error:
        return report("Checkout with an offer", False, repr(error))
    finally:
        del http.headers["Authorization"]
    order = done.get("order.updated", {}).get("order", {})
    paid = [order.get(name) for name in ("subtotal", "discount", "total", "payment_method")]
    stopped = "order.updated" not in changed and full == 544
    passed = cart["total"] == 544 and stopped and paid == [544, 75, 469, "upi_demo"]
    found = f"{offer['title']}: {paid}, changed offer stops the order: {stopped}"
    return report("Checkout with an offer", passed, found)


async def check_genie(http: httpx2.AsyncClient, web: str, api: str) -> bool:
    """A conversation through the web app: order, edit, swap, confirm. It uses real models."""
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 2000}
    token = (await http.post(f"{api}/api/eval/token", json=profile)).json().get("token", "")
    http.headers["Authorization"] = f"Bearer {token}"
    body: dict[str, str] = {}
    carts: list[list[tuple[str, int, int]]] = []
    longest = 0.0
    try:
        # This restaurant has something cheaper than each of its dosas.
        dosa = "one masala dosa from Chaat Hub 1"
        for message in (dosa, "make it two", "swap it for something cheaper"):
            events, seconds = await say(http, web, body | {"message": message})
            longest = max(longest, seconds)
            if "preview" not in events:
                problem = events.get("error") or events.get("text.delta") or {}
                return report("Genie", False, f"{message!r}: {problem}")
            body["session_id"] = events["turn.started"]["session_id"]
            lines = events["preview"]["preview"]["cart"]["items"]
            carts.append([(line["name"], line["quantity"], line["unit_price"]) for line in lines])
        events, _ = await say(http, web, body | {"message": "yes"})
    finally:
        del http.headers["Authorization"]
    [(_, one, _)], [(first, two, price)], [(other, still_two, less)] = carts
    order = events.get("order.updated", {}).get("order", {})
    passed = (one, two, still_two) == (1, 2, 2) and less < price and order.get("total") == 2 * less
    # The first event is sent before a model is asked, so it must arrive well before the last.
    streams = longest > 0.3
    found = f"2 x {first}, swapped for {other}, order {order.get('status')}"
    return all(
        [
            report("Genie: order, make it two, swap, yes", passed, found),
            report("Chat streams through the web app", streams, f"over {longest:.1f} s"),
        ]
    )


async def check_account(web: str, api: str) -> bool:
    """Sign up, log out and log in through the web app, with the cookie a browser would keep."""
    login = {"email": f"check-{secrets.token_hex(8)}@example.com", "password": secrets.token_hex()}
    address = {"city": "Pune", "locality": "Kothrud", "address_line": "Check"}
    profile = {"display_name": "Check", "diet": "jain", "allergens": ["peanut"], **address}
    steps: list[tuple[str, str, dict[str, Any] | None, int]] = [
        ("POST", "auth/signup", login | {"profile": profile}, 201),
        ("GET", "me", None, 200),
        ("POST", "auth/logout", None, 204),
        ("GET", "me", None, 401),
        ("POST", "auth/login", login, 204),
        ("GET", "me", None, 200),
    ]
    async with httpx2.AsyncClient(timeout=90, headers={"Origin": web}) as browser:
        found = [
            (await browser.request(method, f"{web}/api/{path}", json=body)).status_code
            for method, path, body, _ in steps
        ]
        foreign = {"Origin": "https://evil.example"}
        refused = await browser.post(f"{web}/api/auth/logout", headers=foreign)
        deleted = await check_key_and_delete(browser, web, api, login)
    passed = found == [status for *_, status in steps] and refused.status_code == 403
    detail = f"{found}, from another website: {refused.status_code}"
    return report("Sign up, log out, log in through the web app", passed, detail) and deleted


async def check_groups(web: str) -> bool:
    """A host and a friend order together through the web app. The friend gets in only with the
    code, sees no address, and the host's open page hears of each dish at once."""
    password = secrets.token_hex()
    address = "Secret Lane 7"
    place = {"city": "Bengaluru", "locality": "Indiranagar", "address_line": address}
    host_rules = {"display_name": "Host Check", "diet": "veg", "allergens": ["peanut"], **place}
    friend_rules = {"display_name": "Friend Check", "diet": "nonveg", "allergens": [], **place}
    headers = {"Origin": web}
    async with (
        httpx2.AsyncClient(timeout=90, headers=headers) as host,
        httpx2.AsyncClient(timeout=90, headers=headers) as friend,
    ):
        for browser, profile in ((host, host_rules), (friend, friend_rules)):
            email = f"check-{secrets.token_hex(8)}@example.com"
            body = {"email": email, "password": password, "profile": profile}
            await browser.post(f"{web}/api/auth/signup", json=body)
        try:
            group = (await host.post(f"{web}/api/groups", json={"restaurant_id": "R085"})).json()
            url = f"{web}/api/groups/{group['id']}"
            outside = (await friend.get(url)).status_code
            joined = await friend.post(f"{web}/api/groups/join", json={"code": group["code"]})
            hidden = address not in joined.text and joined.json()["code"] is None
            chicken = await friend.put(f"{url}/items", json={"dish_id": "D2121", "quantity": 1})
            seen = await _see_a_new_dish(host, friend, url)
            by_friend = (await friend.post(f"{url}/close", json={})).status_code
            closed = (await host.post(f"{url}/close", json={})).json()
            found = [outside, chicken.json().get("code"), seen, by_friend, closed["cart"]["total"]]
        except (KeyError, ValueError) as error:
            return report("Group order", False, repr(error))
        finally:
            for browser in (friend, host):
                await browser.post(f"{web}/api/account/delete", json={"password": password})
    passed = hidden and found == [404, "GROUP_RULES", 272, 403, 272]
    return report("Group order", passed, f"{found}, address hidden: {hidden}")


async def _see_a_new_dish(host: httpx2.AsyncClient, friend: httpx2.AsyncClient, url: str) -> int:
    """The total on the host's open page after the friend has chosen a dish for 272 rupees."""
    with anyio.move_on_after(20):
        async with host.stream("GET", f"{url}/events") as stream:
            has_chosen = False
            async for line in stream.aiter_lines():
                if not line.startswith("data: "):
                    continue
                if has_chosen:
                    return int(json.loads(line.removeprefix("data: "))["group"]["total"])
                has_chosen = True
                await friend.put(f"{url}/items", json={"dish_id": "D2114", "quantity": 1})
    return 0


async def check_demo_logins(web: str) -> bool:
    """The accounts that the README offers: they can log in, but they cannot be changed."""
    found = []
    for name in ("veg", "jain", "nonveg"):
        login = {"email": f"{name}@twiggy.example", "password": "order-with-genie"}
        async with httpx2.AsyncClient(timeout=90, headers={"Origin": web}) as browser:
            await browser.post(f"{web}/api/auth/login", json=login)
            reply = await browser.get(f"{web}/api/addresses")
            found.append(str(reply.status_code))
            if reply.is_success:
                # Choosing the address that is in use already would change nothing.
                url = f"{web}/api/addresses/{reply.json()[0]['id']}/use"
                found[-1] = (await browser.post(url)).json().get("code", "can be changed")
            await browser.post(f"{web}/api/auth/logout")
    return report("Test logins of the README", found == ["DEMO_ACCOUNT"] * 3, str(found))


async def check_key_and_delete(
    browser: httpx2.AsyncClient, web: str, api: str, login: dict[str, str]
) -> bool:
    """Move, connect an assistant as the guide says, and delete the account with all of it."""
    address = {"label": "Office", "address_line": "Check", "locality": "Adyar", "city": "Chennai"}
    office = (await browser.post(f"{web}/api/addresses", json=address)).json()
    await browser.post(f"{web}/api/addresses/{office.get('id')}/use")
    guide = await browser.get(f"{web}/account/connect")
    created = await browser.post(f"{web}/api/tokens", json={"name": "Check"})
    key = {"Authorization": f"Bearer {created.json().get('token')}"}
    try:
        async with Client(f"{api}/mcp", auth=BearerAuth(created.json()["token"])) as client:
            cart = (await client.call_tool("view_cart")).structured_content or {}
    except Exception as error:  # the SDK wraps HTTP errors in several exception types
        return report("Access key and deleting the account", False, type(error).__name__)
    goes_to = cart.get("delivery_address", {}).get("city")

    delete = f"{web}/api/account/delete"
    statuses = [
        (await browser.post(delete, json={"password": "wrong"})).status_code,
        (await browser.post(delete, json={"password": login["password"]})).status_code,
        (await browser.post(f"{web}/api/auth/login", json=login)).status_code,
        (await browser.post(f"{api}/mcp", headers=key)).status_code,
    ]
    passed = (
        f"{api}/mcp" in guide.text and goes_to == "Chennai" and statuses == [403, 204, 401, 401]
    )
    detail = f"the assistant delivers to {goes_to}, deleting and trying again: {statuses}"
    return report("Access key and deleting the account", passed, detail)


async def check_home(http: httpx2.AsyncClient, web: str, api: str) -> bool:
    """Every filter that the home page offers finds what it promises in Explore."""
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Mumbai"}
    token = (await http.post(f"{api}/api/eval/token", json=profile)).json()["token"]
    signed_in = {"Authorization": f"Bearer {token}"}
    home = (await http.get(f"{web}/api/home", headers=signed_in)).json()
    chips, cuisines = home.get("chips", []), home.get("cuisines", [])
    found = []
    for offer in [*chips, *cuisines]:
        url = f"{web}/api/restaurants"
        reply = await http.get(url, params=offer["filters"], headers=signed_in)
        found.append(reply.json().get("total_restaurants", 0))
    promised = [offer["restaurant_count"] for offer in cuisines]
    passed = bool(chips and cuisines) and all(found) and found[len(chips) :] == promised
    # The page has to work without the weather, so a missing one is shown here and is no failure.
    if not home.get("weather"):
        # The server goes on asking after the first visitor has left, so a second look finds it.
        await anyio.sleep(8)
        home = (await http.get(f"{web}/api/home", headers=signed_in)).json()
    weather = (home.get("weather") or {}).get("text", "no weather")
    detail = f"{len(chips)} chips, {len(cuisines)} cuisines, {weather}, found: {found}"
    return report("Home and Explore through the web app", passed, detail)


def tone() -> bytes:
    """One second of a hum, as a WAV file. Nobody has to speak to check that Groq answers."""
    rate = 8000
    samples = (round(9000 * math.sin(i * 440 * math.tau / rate)) for i in range(rate))
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(rate)
        sound.writeframes(b"".join(sample.to_bytes(2, "little", signed=True) for sample in samples))
    return file.getvalue()


async def check_voice(http: httpx2.AsyncClient, web: str, api: str) -> bool:
    """Uses one of the 100 free requests a day of each voice model."""
    profile = {"diet": "veg", "allergens": [], "city": "Pune"}
    token = (await http.post(f"{api}/api/eval/token", json=profile)).json()["token"]
    signed_in = {"Authorization": f"Bearer {token}"}
    wav = signed_in | {"Content-Type": "audio/wav"}
    heard = await http.post(f"{web}/api/voice/transcribe", content=tone(), headers=wav)
    # A hum is no word, but speech recognition sometimes hears one.
    passed = heard.status_code == 200 or heard.json().get("code") == "NOTHING_HEARD"

    chat = await http.post(f"{web}/api/chat", json={"action": "preview"}, headers=signed_in)
    session_id = json.loads(chat.text.partition("data: ")[2].splitlines()[0])["session_id"]
    spoken = await http.post(
        f"{web}/api/voice/speak", json={"session_id": session_id}, headers=signed_in
    )
    # Genie also works without its voice, so a missing one is shown here and is no failure.
    is_sound = spoken.content.startswith(b"RIFF")
    voice = f"{len(spoken.content) // 1000} kB of sound" if is_sound else spoken.json().get("code")
    detail = f"microphone: {heard.status_code}, Genie's voice: {voice}"
    return report("Voice", passed, detail)


async def main(api: str, web: str) -> bool:
    # Generous timeout: a sleeping free instance needs about a minute to wake up.
    async with httpx2.AsyncClient(timeout=90) as http:
        metadata = f"{api}/.well-known/oauth-protected-resource"
        results = [
            await check_status(http, "API is up", "GET", f"{api}/healthz", 200),
            await check_status(http, "Database is ready", "GET", f"{api}/readyz", 200),
            await check_status(http, "MCP refuses a missing token", "POST", f"{api}/mcp", 401),
            await check_status(http, "No OAuth metadata", "GET", metadata, 404),
            await check_mcp_tool(http, api),
            await check_order(http, api, web),
            await check_status(http, "Web page loads", "GET", web, 200),
            await check_status(http, "Web app reaches the API", "GET", f"{web}/healthz", 200),
            await check_account(web, api),
            await check_groups(web),
            await check_demo_logins(web),
            await check_home(http, web, api),
            await check_checkout(http, web, api),
            await check_genie(http, web, api),
            await check_voice(http, web, api),
        ]
    return all(results)


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        # On Windows, output that goes to a file could not hold a rupee sign otherwise.
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Check a live deployment.")
    parser.add_argument("--api", required=True, help="for example https://name.onrender.com")
    parser.add_argument("--web", required=True, help="for example https://name.vercel.app")
    args = parser.parse_args()
    passed = anyio.run(main, args.api.rstrip("/"), args.web.rstrip("/"))
    sys.exit(0 if passed else 1)
