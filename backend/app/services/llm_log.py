"""One row for every model call: cost and speed, never any text."""

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol
from uuid import UUID

from sqlalchemy import func, insert, select
from sqlalchemy.exc import SQLAlchemyError

from app.db.engine import Database
from app.db.models import LlmCall

logger = logging.getLogger(__name__)


class CallStatus(StrEnum):
    OK = "ok"
    # Answered, but with something we could not use.
    INVALID_REPLY = "invalid_reply"
    RATE_LIMITED = "rate_limited"
    # Our request was wrong, or the key is.
    REFUSED = "refused"
    PROVIDER_ERROR = "provider_error"
    TIMEOUT = "timeout"


@dataclass(frozen=True)
class CallRecord:
    user_id: UUID
    turn_id: UUID
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    cost_usd: Decimal
    latency_ms: int
    status: CallStatus
    created_at: datetime


class CallLog(Protocol):
    async def add(self, record: CallRecord) -> None: ...

    async def used_since(self, model: str, start: datetime) -> Sequence[tuple[datetime, int]]:
        """Time and tokens of every call that counts towards the provider's limits."""
        ...


class DatabaseCallLog:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def add(self, record: CallRecord) -> None:
        try:
            async with self._database.without_user() as session:
                await session.execute(insert(LlmCall).values(**vars(record)))
        except (SQLAlchemyError, OSError):
            # The model has already answered. A lost row must not lose the answer too.
            logger.exception("a model call was not logged")

    async def used_since(self, model: str, start: datetime) -> Sequence[tuple[datetime, int]]:
        query = select(LlmCall.created_at, LlmCall.input_tokens + LlmCall.output_tokens).where(
            LlmCall.model == model,
            LlmCall.created_at >= start,
            LlmCall.status != CallStatus.RATE_LIMITED,
        )
        async with self._database.without_user() as session:
            return [(at, tokens) for at, tokens in await session.execute(query)]

    async def answered_for(self, user_id: UUID, model: str, start: datetime) -> int:
        query = (
            select(func.count())
            .select_from(LlmCall)
            .where(
                LlmCall.user_id == user_id,
                LlmCall.model == model,
                LlmCall.created_at >= start,
                LlmCall.status == CallStatus.OK,
            )
        )
        async with self._database.without_user() as session:
            return await session.scalar(query) or 0
