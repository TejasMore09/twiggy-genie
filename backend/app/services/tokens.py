"""API tokens: how an MCP client proves which user it acts for."""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import ApiToken
from app.services.errors import InvalidArgumentError, NotFoundError
from app.services.secrets import hash_token, new_token

PREFIX = "twg_"
LIFETIME = timedelta(days=90)
EVAL_LIFETIME = timedelta(days=30)
MAX_ACTIVE = 10


class TokenView(BaseModel):
    id: UUID
    name: str
    # The first characters, to tell tokens apart. The full token is never shown again.
    prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime


class NewToken(TokenView):
    token: str


class VerifiedToken(BaseModel):
    user_id: UUID
    expires_at: datetime


def _active() -> tuple[ColumnElement[bool], ColumnElement[bool]]:
    return ApiToken.revoked_at.is_(None), ApiToken.expires_at > func.now()


def _view(row: ApiToken) -> TokenView:
    return TokenView.model_validate(row, from_attributes=True)


async def issue(
    session: AsyncSession, user_id: UUID, name: str, lifetime: timedelta = LIFETIME
) -> NewToken:
    """Create a token inside the caller's transaction."""
    token = PREFIX + new_token()
    row = ApiToken(
        user_id=user_id,
        name=name,
        prefix=token[:12],
        token_hash=hash_token(token),
        expires_at=datetime.now(UTC) + lifetime,
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    return NewToken(token=token, **_view(row).model_dump())


async def create_token(database: Database, user_id: UUID, name: str) -> NewToken:
    async with database.for_user(user_id) as session:
        active = await session.scalar(
            select(func.count()).where(ApiToken.user_id == user_id, *_active())
        )
        if active is not None and active >= MAX_ACTIVE:
            raise InvalidArgumentError(
                f"You already have {MAX_ACTIVE} active tokens.", "Revoke one first."
            )
        return await issue(session, user_id, name)


async def list_tokens(database: Database, user_id: UUID) -> list[TokenView]:
    async with database.for_user(user_id) as session:
        rows = await session.scalars(
            select(ApiToken)
            .where(ApiToken.user_id == user_id, *_active())
            .order_by(ApiToken.created_at.desc())
        )
        return [_view(row) for row in rows]


async def revoke_token(database: Database, user_id: UUID, token_id: UUID) -> None:
    async with database.for_user(user_id) as session:
        revoked = await session.scalar(
            update(ApiToken)
            .where(ApiToken.id == token_id, ApiToken.user_id == user_id, *_active())
            .values(revoked_at=func.now())
            .returning(ApiToken.id)
        )
    if revoked is None:
        raise NotFoundError("Token not found.")


async def verify_token(database: Database, token: str) -> VerifiedToken | None:
    async with database.without_user() as session:
        row = await session.scalar(
            select(ApiToken).where(ApiToken.token_hash == hash_token(token), *_active())
        )
        if row is None:
            return None
        # One write every few minutes is enough to show when a token was last used.
        stale = func.now() - timedelta(minutes=5)
        await session.execute(
            update(ApiToken)
            .where(
                ApiToken.id == row.id,
                or_(ApiToken.last_used_at.is_(None), ApiToken.last_used_at < stale),
            )
            .values(last_used_at=func.now())
            .execution_options(synchronize_session=False)
        )
        return VerifiedToken(user_id=row.user_id, expires_at=row.expires_at)
