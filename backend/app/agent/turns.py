"""Runs turns in the background, so that a lost connection does not lose the answer."""

import asyncio
import logging
import traceback
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID, uuid4

from app.agent.genie import Genie
from app.agent.llm.client import LlmUnavailableError
from app.agent.turn import Button
from app.domain.vocabulary import ReplyLanguage
from app.services.errors import GenieBusyError, ServiceError

logger = logging.getLogger(__name__)

# Longer than any turn should take. Without it, one that hangs would block its user for ever.
MAX_TURN_SECONDS = 120

type Event = tuple[str, dict[str, Any]]


class Turns:
    def __init__(self, genie: Genie) -> None:
        self._genie = genie
        # In memory, because there is one server instance.
        self._running: dict[UUID, asyncio.Task[None]] = {}

    def is_answering(self, user_id: UUID) -> bool:
        return user_id in self._running

    async def start(
        self,
        user_id: UUID,
        message: str | Button,
        chat_id: UUID | None = None,
        gemini_only: bool = False,
        reply_in: ReplyLanguage | None = None,
    ) -> AsyncIterator[Event]:
        """The events of one turn. Whoever stops reading them does not stop the turn.

        A user has one turn at a time. A second message is refused and does not wait, because
        a "yes" would then approve a preview that the user has not seen yet."""
        if user_id in self._running:
            raise GenieBusyError("Genie is still answering your last message.", "Wait for it.")
        events: asyncio.Queue[Event | ServiceError | None] = asyncio.Queue()
        self._running[user_id] = asyncio.create_task(
            self._run(events, user_id, message, chat_id, gemini_only, reply_in)
        )
        first = await events.get()
        if isinstance(first, ServiceError):
            raise first
        return _read(first, events)

    async def _run(
        self,
        events: asyncio.Queue[Event | ServiceError | None],
        user_id: UUID,
        message: str | Button,
        chat_id: UUID | None,
        gemini_only: bool,
        reply_in: ReplyLanguage | None,
    ) -> None:
        turn_id, sent = uuid4(), 0

        async def emit(name: str, data: dict[str, Any]) -> None:
            nonlocal sent
            sent += 1
            events.put_nowait((name, {"turn_id": str(turn_id), "seq": sent} | data))

        try:
            async with asyncio.timeout(MAX_TURN_SECONDS):
                await self._genie.answer(
                    user_id, message, emit, turn_id, chat_id, gemini_only, reply_in
                )
        except ServiceError as error:
            if sent:
                await emit("error", _describe(error))
            else:
                # Nothing was sent yet, so the route can still answer with an HTTP error.
                events.put_nowait(error)
        except Exception as error:
            # The message of an error can repeat what the user wrote, so only the place where
            # it happened is logged.
            place = "".join(traceback.format_tb(error.__traceback__))
            logger.error("Turn %s failed with %s\n%s", turn_id, type(error).__name__, place)
            await emit("error", INTERNAL)
        finally:
            # Before the last event is read, so that the next message is never refused.
            del self._running[user_id]
            events.put_nowait(None)

    async def finish(self, seconds: float) -> None:
        """For the shutdown: lets running turns end, but not for ever."""
        if tasks := list(self._running.values()):
            _, late = await asyncio.wait(tasks, timeout=seconds)
            for task in late:
                task.cancel()
            await asyncio.gather(*late, return_exceptions=True)


async def _read(
    first: Event | None, events: asyncio.Queue[Event | ServiceError | None]
) -> AsyncIterator[Event]:
    event: Event | ServiceError | None = first
    while event is not None:
        if isinstance(event, ServiceError):
            raise RuntimeError("Only the first item can be an error")
        yield event
        event = await events.get()


INTERNAL = {
    "code": "INTERNAL",
    "message": "Something went wrong on our side. Please check your cart and try again.",
    "retryable": True,
}


def _describe(error: ServiceError) -> dict[str, Any]:
    if isinstance(error, LlmUnavailableError):
        text = (
            "Genie is very busy right now. Please try again in a minute."
            if error.is_temporary
            else "Genie has reached its limit for today."
        )
        text += " Your cart, the Confirm button and your orders still work."
        return {"code": error.code, "message": text, "retryable": error.is_temporary}
    return {"code": error.code, "message": error.message, "retryable": False}
