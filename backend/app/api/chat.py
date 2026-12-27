"""Genie over HTTP. One request is one turn, and its reply is a stream of events.

See DESIGN.md section 10.
"""

from collections.abc import AsyncIterator
from typing import Annotated, Literal, Self
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.agent.state import ChatState
from app.agent.turn import Button
from app.agent.turns import Event, Turns
from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep, LimitsDep
from app.api.streaming import LIVE_STREAM
from app.domain.vocabulary import PaymentMethod, ReplyLanguage
from app.services import chats
from app.services.chats import SavedMessage

router = APIRouter(prefix="/api/chat", tags=["chat"])

MAX_MESSAGE_CHARACTERS = 1000


class ChatRequest(BaseModel):
    """Either a message or a button."""

    model_config = ConfigDict(extra="forbid")

    # Left out for a new conversation.
    session_id: UUID | None = None
    message: Annotated[
        str | None,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARACTERS),
        # Postgres cannot store this character.
        Field(pattern=r"^[^\x00]*$"),
    ] = None
    action: Literal["preview", "confirm"] | None = None
    # The preview that the user saw when they pressed Confirm.
    confirmation_id: Annotated[str | None, Field(max_length=100)] = None
    # Only with the action preview, from the checkout page.
    payment_method: PaymentMethod | None = None
    # For this answer only, instead of the saved one. The shared demo accounts need it, because
    # there each browser keeps its own choice.
    reply_in: ReplyLanguage | None = None
    # Set by the eval runner, so that it never uses up the last fallback.
    gemini_only: bool = False

    @model_validator(mode="after")
    def one_thing_at_a_time(self) -> Self:
        if (self.message is None) == (self.action is None):
            raise ValueError("Send either a message or an action.")
        if (self.action == "confirm") != (self.confirmation_id is not None):
            raise ValueError("Send a confirmation_id with the action confirm, and only then.")
        if self.payment_method is not None and self.action != "preview":
            raise ValueError("Send a payment_method only with the action preview.")
        return self


class Conversation(BaseModel):
    session_id: UUID
    # Oldest first.
    messages: list[SavedMessage]
    # The only preview that Confirm would order now.
    confirmation_id: str | None
    # A turn is still running, so there will be more messages soon.
    is_answering: bool


def _turns(request: Request) -> Turns:
    turns: Turns = request.app.state.turns
    return turns


TurnsDep = Annotated[Turns, Depends(_turns)]


async def _start(
    body: ChatRequest, request: Request, user_id: AnyUser, turns: TurnsDep, limits: LimitsDep
) -> AsyncIterator[Event]:
    """Runs before the reply begins, so a refusal is an ordinary HTTP error."""
    if body.message is None:
        # Not limited: no model takes part, and ordering must work when they are used up.
        button = Button(confirmation_id=body.confirmation_id, payment_method=body.payment_method)
        return await turns.start(user_id, button, body.session_id, reply_in=body.reply_in)
    limits.chat_per_user.check(str(user_id))
    limits.chats_per_day.check(request)
    return await turns.start(
        user_id, body.message, body.session_id, body.gemini_only, body.reply_in
    )


@router.post("", response_class=EventSourceResponse, dependencies=[LIVE_STREAM])
async def chat(
    events: Annotated[AsyncIterator[Event], Depends(_start)],
) -> AsyncIterator[ServerSentEvent]:
    async for name, data in events:
        yield ServerSentEvent(event=name, data=data)


@router.get("/{session_id}", dependencies=[PRIVATE])
async def read_chat(
    session_id: UUID, user_id: AnyUser, database: DatabaseDep, turns: TurnsDep
) -> Conversation:
    """For a page that was reloaded, or that lost its connection."""
    # Asked first. The other way round, a turn that ends in between would be missed.
    is_answering = turns.is_answering(user_id)
    saved = await chats.read_chat(database, user_id, session_id)
    pending = ChatState.model_validate(saved.state).pending
    return Conversation(
        session_id=session_id,
        messages=list(saved.messages),
        confirmation_id=pending.confirmation_id if pending else None,
        is_answering=is_answering,
    )
