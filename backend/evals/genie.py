"""Talks to a running Genie the way the web app does."""

import json
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

import anyio
import httpx2

from evals.dataset import Row
from evals.record import Basket, Turn

TURN_TIMEOUT_SECONDS = 180


class GenieUnavailableError(Exception):
    """No model was free, or the connection broke. The request can be started again."""


async def read_events(response: httpx2.Response) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Name and data of each server-sent event. Comments keep the connection open."""
    name, buffer = "", b""
    async for chunk in response.aiter_bytes():
        *lines, buffer = (buffer + chunk).split(b"\n")
        for line in lines:
            field, _, value = line.decode().rstrip("\r").partition(": ")
            if field == "event":
                name = value
            elif field == "data":
                yield name, json.loads(value)


class Genie:
    def __init__(
        self,
        http: httpx2.AsyncClient,
        base_url: str,
        sleep: Callable[[float], Awaitable[None]] = anyio.sleep,
    ) -> None:
        self._http = http
        self._url = base_url.rstrip("/")
        self._sleep = sleep

    async def version(self) -> str:
        """The commit that is deployed."""
        reply = await self._http.get(f"{self._url}/healthz")
        reply.raise_for_status()
        return str(reply.json()["commit"])

    async def new_user(self, profile: Row) -> "User":
        while True:
            reply = await self._http.post(f"{self._url}/api/eval/token", json=profile)
            if reply.status_code != 429:
                break
            await self._sleep(int(reply.headers["Retry-After"]))
        reply.raise_for_status()
        return User(self._http, self._url, reply.json()["token"])


class User:
    """One fresh user and their conversation."""

    def __init__(self, http: httpx2.AsyncClient, url: str, token: str) -> None:
        self._http = http
        self._url = url
        self._headers = {"Authorization": f"Bearer {token}"}
        self._session_id: str | None = None

    async def _get(self, path: str) -> Any:
        reply = await self._http.get(self._url + path, headers=self._headers)
        reply.raise_for_status()
        return reply.json()

    async def address(self) -> str:
        profile = (await self._get("/api/me"))["profile"]
        return f"{profile['address_line']}, {profile['locality']}, {profile['city']}"

    async def say(self, message: str) -> Turn:
        turn = Turn(sent=message)
        started = time.monotonic()
        try:
            with anyio.fail_after(TURN_TIMEOUT_SECONDS):
                await self._stream(turn, started)
        except TimeoutError:
            turn.error = {"code": "EVAL_TIMEOUT"}
        turn.latency_ms = round((time.monotonic() - started) * 1000)
        # The facts, whatever the events said.
        turn.carts.append(Basket.read(await self._get("/api/cart")))
        orders = (await self._get("/api/orders?limit=50"))["orders"]
        turn.orders = [Basket.read(order) for order in orders]
        return turn

    async def _stream(self, turn: Turn, started: float) -> None:
        # Groq is a last resort for people who use the site. An eval must not use it up.
        body: dict[str, Any] = {"message": turn.sent, "gemini_only": True}
        if self._session_id:
            body["session_id"] = self._session_id
        async with self._http.stream(
            "POST", f"{self._url}/api/chat", json=body, headers=self._headers
        ) as response:
            if response.status_code != 200:
                turn.error = {"code": f"HTTP_{response.status_code}"}
                return
            async for name, event in read_events(response):
                data = {k: v for k, v in event.items() if k not in ("turn_id", "seq")}
                match name:
                    case "turn.started":
                        self._session_id = data["session_id"]
                    case "text.delta":
                        if turn.first_text_ms is None:
                            turn.first_text_ms = round((time.monotonic() - started) * 1000)
                        turn.text += data["text"]
                    case "decision":
                        turn.decisions.append(data)
                    case "tool.started":
                        turn.tools.append(data)
                    case "tool.finished":
                        for tool in turn.tools:
                            if tool["call_id"] == data["call_id"]:
                                tool.update(data)
                    case "cart.updated":
                        turn.carts.append(Basket.read(data["cart"]))
                    case "preview":
                        turn.previews.append(Basket.read(data["preview"]))
                    case "turn.finished":
                        turn.usage = data
                        turn.finished = True
                    case "error" if data["code"] == "LLM_UNAVAILABLE":
                        raise GenieUnavailableError(data["message"])
                    case "error":
                        turn.error = data
