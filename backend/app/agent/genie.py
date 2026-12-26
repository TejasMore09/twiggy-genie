"""Runs one turn: loads the conversation, walks through the graph and saves the result."""

import time
from collections.abc import Sequence
from typing import Any, Literal
from uuid import UUID

from langsmith import tracing_context
from mcp import Client
from mcp.server import MCPServer

from app.agent.events import Emit, WatchedShop
from app.agent.graph import MAX_STEPS, build_graph
from app.agent.language import language_for
from app.agent.llm.client import LlmClient
from app.agent.shop import Shop
from app.agent.state import ChatState
from app.agent.turn import Button, Context, Turn
from app.db.engine import Database
from app.domain.vocabulary import ReplyLanguage
from app.identity import acting_as
from app.services.chats import Said, open_chat, save_turn
from app.services.profiles import ProfileView, get_profile

HISTORY_MESSAGES = 6
# Enough to understand "the second one", without paying for a long answer again and again.
HISTORY_CHARACTERS = 500
# Kept with the answer, so that a reloaded page can show the cards and the steps again.
KEPT_EVENTS = {
    "decision",
    "tool.started",
    "tool.finished",
    "comparison",
    "dishes",
    "preview",
    "order.updated",
    "suggestions",
}


class Genie:
    def __init__(self, database: Database, mcp: MCPServer, llm: LlmClient) -> None:
        self._database = database
        self._mcp = mcp
        self._llm = llm
        self._graph = build_graph()

    async def answer(
        self,
        user_id: UUID,
        message: str | Button,
        emit: Emit,
        turn_id: UUID,
        chat_id: UUID | None = None,
        gemini_only: bool = False,
        reply_in: ReplyLanguage | None = None,
    ) -> UUID:
        """Returns the id of the conversation. If a model is needed and none is free, this
        raises LlmUnavailableError and the conversation stays as it was. `reply_in` replaces
        the language that is saved in the profile."""
        started = time.monotonic()
        chat = await open_chat(self._database, user_id, chat_id, HISTORY_MESSAGES)
        profile = await get_profile(self._database, user_id)
        await emit("turn.started", {"session_id": str(chat.id)})

        kept: list[dict[str, Any]] = []

        async def watch(name: str, data: dict[str, Any]) -> None:
            if name in KEPT_EVENTS:
                kept.append({"event": name, "data": data})
            await emit(name, data)

        llm = self._llm.turn(user_id, gemini_only, turn_id)
        button = message if isinstance(message, Button) else None
        said, state = "" if button else str(message), ChatState.model_validate(chat.state)
        state.language = language_for(reply_in or profile.reply_language, said, state.language)
        turn = Turn(
            message=said,
            button=button,
            chat=state,
            history=_history(chat.messages),
            facts=_facts(profile),
            city=profile.city,
        )
        failure: Exception | None = None
        # The identity has to be set before the client starts its own task. LangSmith must never
        # see a conversation, and this setting wins over every other one it has.
        with acting_as(user_id), tracing_context(enabled=False):
            async with Client(self._mcp) as client:
                shop = WatchedShop(Shop(client, self._database, user_id), watch)
                try:
                    result = await self._graph.ainvoke(
                        turn, {"recursion_limit": MAX_STEPS}, context=Context(shop, llm, watch)
                    )
                except Exception as error:
                    # The client would pack it into an ExceptionGroup, and nobody could tell a
                    # busy model from a mistake in our code.
                    failure = error
        if failure:
            raise failure

        usage = {
            "tool_calls": shop.calls,
            "llm_calls": llm.calls,
            "input_tokens": llm.input_tokens,
            "output_tokens": llm.output_tokens,
            "cost_usd": float(llm.cost_usd),
            "latency_ms": round((time.monotonic() - started) * 1000),
            "model": llm.model,
        }
        await save_turn(
            self._database,
            user_id,
            chat.id,
            said=message if isinstance(message, str) else _pressed(message),
            answer=result["text"],
            state=result["memory"].model_dump(mode="json"),
            trace={"events": kept, "usage": usage, "english": result["english"]},
        )
        await emit("turn.finished", usage)
        return chat.id


def _pressed(button: Button) -> str:
    return "Confirm" if button.confirmation_id else "Show my order"


def _history(messages: Sequence[Said]) -> list[tuple[Literal["User", "Genie"], str]]:
    return [
        ("User" if said.role == "user" else "Genie", said.content[:HISTORY_CHARACTERS])
        for said in messages
    ]


def _facts(profile: ProfileView) -> str:
    """What a model may know about the user. The name and the address are left out."""
    allergies = ", ".join([*profile.allergens, *profile.unverified_allergens]) or "none"
    budget = f"₹{profile.budget}" if profile.budget else "none"
    return f"City: {profile.city}\nDiet: {profile.diet}\nAllergies: {allergies}\nBudget: {budget}"
