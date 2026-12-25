"""Conversations with Genie. A turn is saved as a whole, or not at all."""

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import select

from app.db.engine import Database
from app.db.models import ChatMessage, ChatSession
from app.services.clock import utc_now
from app.services.errors import NotFoundError

MAX_SHOWN_MESSAGES = 100


class Said(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class SavedMessage(Said):
    created_at: datetime
    # For an answer: its events, and what it cost.
    trace: dict[str, Any] | None


class SavedChat(BaseModel):
    state: dict[str, Any]
    messages: Sequence[SavedMessage]


class Chat(BaseModel):
    id: UUID
    state: dict[str, Any]
    # The last few messages, oldest first.
    messages: Sequence[Said]


def _not_found() -> NotFoundError:
    return NotFoundError("There is no such conversation.", "Leave the id out to start a new one.")


async def open_chat(
    database: Database, user_id: UUID, chat_id: UUID | None, last_messages: int
) -> Chat:
    """Without an id, a new conversation."""
    async with database.for_user(user_id) as session:
        if chat_id is None:
            chat = ChatSession(id=uuid4(), user_id=user_id, state={})
            session.add(chat)
            return Chat(id=chat.id, state={}, messages=[])
        found = await session.scalar(
            select(ChatSession).where(ChatSession.id == chat_id, ChatSession.user_id == user_id)
        )
        if found is None:
            raise _not_found()
        newest_first = await session.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == chat_id)
            .order_by(ChatMessage.id.desc())
            .limit(last_messages)
        )
        messages = [Said.model_validate(row, from_attributes=True) for row in newest_first]
        return Chat(id=found.id, state=found.state, messages=messages[::-1])


async def read_chat(database: Database, user_id: UUID, chat_id: UUID) -> SavedChat:
    """The conversation as the user saw it, or the end of it if it is very long."""
    async with database.for_user(user_id) as session:
        found = await session.scalar(
            select(ChatSession).where(ChatSession.id == chat_id, ChatSession.user_id == user_id)
        )
        if found is None:
            raise _not_found()
        newest_first = await session.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == chat_id)
            .order_by(ChatMessage.id.desc())
            .limit(MAX_SHOWN_MESSAGES)
        )
        messages = [_as_shown(row) for row in newest_first]
        return SavedChat(state=found.state, messages=messages[::-1])


async def last_answer(database: Database, user_id: UUID, chat_id: UUID) -> SavedMessage:
    """What Genie said last, as it is stored: without the user's address, see `_as_shown`."""
    async with database.for_user(user_id) as session:
        found = await session.scalar(
            select(ChatMessage)
            .where(
                ChatMessage.session_id == chat_id,
                ChatMessage.user_id == user_id,
                ChatMessage.role == "assistant",
            )
            .order_by(ChatMessage.id.desc())
            .limit(1)
        )
        if found is None:
            raise _not_found()
        return SavedMessage.model_validate(found, from_attributes=True)


def _as_shown(row: ChatMessage) -> SavedMessage:
    """Until 24 December, texts could name the address. Those are saved twice: without it, for the
    models that read the conversation later, and as the user saw it."""
    message = SavedMessage.model_validate(row, from_attributes=True)
    trace = dict(message.trace or {})
    shown = trace.pop("shown", message.content)
    return message.model_copy(update={"content": shown, "trace": trace or None})


async def save_turn(
    database: Database,
    user_id: UUID,
    chat_id: UUID,
    said: str,
    answer: str,
    state: dict[str, Any],
    trace: dict[str, Any],
) -> None:
    async with database.for_user(user_id) as session:
        chat = await session.scalar(
            select(ChatSession)
            .where(ChatSession.id == chat_id, ChatSession.user_id == user_id)
            .with_for_update()
        )
        if chat is None:
            raise _not_found()
        chat.state = state
        # Set here, because two turns can leave the same state.
        chat.updated_at = utc_now()
        rows: list[tuple[str, str, dict[str, Any] | None]] = [
            ("user", said, None),
            ("assistant", answer, trace),
        ]
        for role, content, details in rows:
            session.add(
                ChatMessage(
                    session_id=chat_id, user_id=user_id, role=role, content=content, trace=details
                )
            )
            # One at a time, so that the ids are in the order of the conversation.
            await session.flush()
