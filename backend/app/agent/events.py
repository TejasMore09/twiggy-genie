"""What the user can watch while Genie works. The names and fields are in DESIGN.md section 10."""

import time
from collections.abc import Awaitable, Callable, Iterable
from typing import Any
from uuid import uuid4

from app.agent.lookup import ShopTools
from app.services.again import Usual
from app.services.catalog import RestaurantMatch, SearchResult
from app.services.errors import ServiceError

type Emit = Callable[[str, dict[str, Any]], Awaitable[None]]


class WatchedShop:
    """The shop, with every tool call reported. Nothing reaches a tool except through here."""

    def __init__(self, shop: ShopTools, emit: Emit) -> None:
        self._shop = shop
        self._emit = emit
        self.calls = 0

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        self.calls += 1
        call_id, started = uuid4().hex[:12], time.monotonic()
        await self._emit("tool.started", {"call_id": call_id, "name": tool, "args": arguments})

        async def finished(ok: bool, summary: str, **more: Any) -> None:
            latency = round((time.monotonic() - started) * 1000)
            result = {"call_id": call_id, "ok": ok, "summary": summary, "latency_ms": latency}
            await self._emit("tool.finished", result | more)

        try:
            result = await self._shop.call(tool, **arguments)
        except ServiceError as error:
            await finished(False, error.message, error_code=error.code)
            raise
        await finished(True, _summary(tool, result))
        if tool == "add_to_cart":
            await self._emit("cart.updated", {"cart": result})
        return result

    async def find_restaurant(self, name: str) -> RestaurantMatch:
        return await self._shop.find_restaurant(name)

    async def browse(self, **wishes: Any) -> SearchResult:
        return await self._shop.browse(**wishes)

    async def find_usual(self, avoid: Iterable[str]) -> Usual | None:
        return await self._shop.find_usual(avoid)


def _summary(tool: str, result: dict[str, Any]) -> str:
    match tool:
        case "search_restaurants":
            shown, total = len(result["restaurants"]), result["total_restaurants"]
            return f"{shown} of {total} matching restaurants"
        case "get_menu":
            dishes = result["dishes"]
            allowed = sum(dish["orderable"] for dish in dishes)
            return f"{allowed} of {len(dishes)} dishes can be ordered"
        case "add_to_cart" | "view_cart":
            count = sum(line["quantity"] for line in result["items"])
            return f"{count} in the cart, ₹{result['total']}" if count else "The cart is empty"
        case "preview_order":
            return f"₹{result['total']}, {result['eta_minutes']} minutes"
        case "place_order":
            return "Placed" if result["status"] == "placed" else "Not placed: ask once more"
        case _:
            return str(result.get("status", "Done"))
