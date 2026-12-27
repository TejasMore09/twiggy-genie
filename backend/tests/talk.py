"""Conversations with the whole agent. Only the language models are played by the tests.

The fake models answer over HTTP, so the real client, prompts, graph, tools and database all
take part.
"""

import asyncio
import json
import re
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2
from pydantic import SecretStr

from app.agent.genie import Genie
from app.agent.hinglish import in_hinglish
from app.agent.llm.client import LlmClient
from app.agent.llm.models import Provider, parse_models
from app.agent.turn import Button
from app.config import Settings
from app.db.engine import Database
from app.domain.hindi import is_hindi
from app.domain.vocabulary import ReplyLanguage
from app.mcp_server.server import create_mcp_server
from app.services.cart import CartView, view_cart
from app.services.orders import OrderView, list_orders
from app.services.profiles import get_profile
from evals.dataset import Row
from evals.record import Basket, Turn
from tests.test_catalog import user
from tests.test_llm_client import MemoryLog, says, wants

DISH_ID = re.compile(r"D\d{4}")
MODELS = "gemini-3.5-flash-lite,gemini-3.1-flash-lite"

type Answer = httpx2.Response
# A tool name and its arguments.
type Call = tuple[str, dict[str, Any]]


def calls(*wanted: Call) -> Answer:
    return says(
        None,
        [wants(name, json.dumps(arguments)) for name, arguments in wanted],
        "tool_calls",
    )


def first_dish(prompt: str) -> Answer:
    """What a sensible model does: it takes the best match of the list."""
    return calls(("add_to_cart", {"dish_id": DISH_ID.findall(prompt)[0]}))


class Models:
    """Plays every model. Each of the three jobs can be answered in its own way."""

    def __init__(self) -> None:
        # What each message means. A missing one makes the test fail.
        self.meanings: dict[str, dict[str, Any]] = {}
        self.read: Callable[[str], Answer] = self._look_up
        self.choose: Callable[[str], Answer] = first_dish
        self.talk: Callable[[str], Answer] = lambda _: says("Happy to help.")
        self.prompts: list[str] = []
        self.offered_tools: list[set[str]] = []
        self.is_down = False
        # While it is cleared, every model is still thinking.
        self.may_answer = asyncio.Event()
        self.may_answer.set()

    def _look_up(self, message: str) -> Answer:
        return calls(("understood", self.meanings[message]))

    async def handle(self, request: httpx2.Request) -> Answer:
        await self.may_answer.wait()
        body = json.loads(request.content)
        prompt = json.dumps(body["messages"], ensure_ascii=False)
        self.prompts.append(prompt)
        tools = {tool["function"]["name"] for tool in body.get("tools", [])}
        self.offered_tools.append(tools)
        if self.is_down:
            return httpx2.Response(503)
        if tools == {"understood"}:
            return self.read(body["messages"][1]["content"].rpartition("New message:\n")[2])
        return self.choose(prompt) if "add_to_cart" in tools else self.talk(prompt)


class Stage:
    """The app without its web routes."""

    def __init__(self, settings: Settings, database: Database) -> None:
        self.models = Models()
        self.log = MemoryLog()
        self.database = database
        self._now = datetime(2026, 12, 24, 7, 30, tzinfo=UTC)
        llm = LlmClient(
            parse_models(MODELS),
            {Provider.GEMINI: SecretStr("key")},
            self.log,
            httpx2.AsyncClient(transport=httpx2.MockTransport(self.models.handle)),
            self._clock,
        )
        self.genie = Genie(database, create_mcp_server(settings, database), llm)

    def _clock(self) -> datetime:
        # Time flies, so the limits of the free models never matter here.
        self._now += timedelta(seconds=20)
        return self._now

    async def visitor(self, **profile: Any) -> "Visitor":
        return Visitor(self, await user(self.database, **profile))

    async def new_user(self, profile: Row) -> "Visitor":
        """For `evals.run.play`."""
        return await self.visitor(
            diet=profile["diet"],
            allergens=profile["allergens"],
            city=profile["city"],
            budget=profile.get("budget"),
        )


def answer_to(message: str, english: str) -> str:
    """What Genie says to this message, if it would say `english` to an English one."""
    return in_hinglish(english) if is_hindi(message) else english


class Visitor:
    """One user and their conversation."""

    def __init__(self, stage: Stage, user_id: UUID) -> None:
        self._stage = stage
        self.id = user_id
        self.chat_id: UUID | None = None
        self.events: list[tuple[str, dict[str, Any]]] = []
        # What the browser of a demo account sends along.
        self.reply_in: ReplyLanguage | None = None

    async def address(self) -> str:
        profile = await get_profile(self._stage.database, self.id)
        return f"{profile.address_line}, {profile.locality}, {profile.city}"

    async def cart(self) -> CartView:
        return await view_cart(self._stage.database, self.id)

    async def items(self) -> dict[str, int]:
        return {line.dish_id: line.quantity for line in (await self.cart()).items}

    async def orders(self) -> list[OrderView]:
        return (await list_orders(self._stage.database, self.id, 50)).orders

    async def say(self, message: str, **meaning: Any) -> Turn:
        """`meaning` is what the model understands. Leave it out where no model is needed."""
        if meaning:
            self._stage.models.meanings[message] = meaning
        return await self._send(message, message)

    async def press(self, confirmation_id: str | None, **more: Any) -> Turn:
        return await self._send("", Button(confirmation_id=confirmation_id, **more))

    async def _send(self, sent: str, message: str | Button) -> Turn:
        self.events = []

        async def emit(name: str, data: dict[str, Any]) -> None:
            # It has to survive the trip to the browser.
            self.events.append((name, json.loads(json.dumps(data))))

        self.chat_id = await self._stage.genie.answer(
            self.id, message, emit, uuid4(), self.chat_id, reply_in=self.reply_in
        )
        turn = Turn(sent=sent, finished=self.events[-1][0] == "turn.finished")
        turn.decisions = self.data("decision")
        turn.tools = self.data("tool.started")
        turn.usage = self.events[-1][1]
        turn.text = "".join(delta["text"] for delta in self.data("text.delta"))
        turn.carts = [Basket.read(event["cart"]) for event in self.data("cart.updated")]
        turn.previews = [Basket.read(event["preview"]) for event in self.data("preview")]
        turn.carts.append(Basket.read((await self.cart()).model_dump(mode="json")))
        turn.orders = [Basket.read(order.model_dump(mode="json")) for order in await self.orders()]
        if turn.previews:
            # In every conversation of every test: no preview without what a yes would order.
            facts = self.order.removeprefix("That's ").removesuffix(".").split(" for ₹")
            assert all(fact in turn.text for fact in facts), turn.text
        return turn

    def data(self, event: str) -> list[dict[str, Any]]:
        return [data for name, data in self.events if name == event]

    @property
    def order(self) -> str:
        """The sentence with every dish, how many of it, and the total of the last preview."""
        shown = self.data("preview")[-1]["preview"]
        lines = [f"{line['quantity']} x {line['name']}" for line in shown["cart"]["items"]]
        return f"That's {', '.join(lines)} for ₹{shown['total']:,}."

    @property
    def confirmation_id(self) -> str:
        return str(self.data("preview")[-1]["preview"]["confirmation_id"])
