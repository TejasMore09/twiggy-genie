"""Database connections and the transactions that carry the user's identity."""

import ssl
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from pydantic import SecretStr
from sqlalchemy import func, select
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DataError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.services.errors import InvalidArgumentError

# Settings that Neon puts in its connection strings. They are meant for libpq, and asyncpg
# does not accept them.
LIBPQ_ONLY = ("sslmode", "channel_binding")


def create_engine(database_url: SecretStr) -> AsyncEngine:
    """Build an engine from a connection string pasted unchanged from Neon."""
    url = make_url(database_url.get_secret_value())
    wants_tls = url.query.get("sslmode", "disable") != "disable"
    return create_async_engine(
        url.set(drivername="postgresql+asyncpg").difference_update_query(LIBPQ_ONLY),
        # The default context checks the certificate and the host name. libpq's
        # sslmode=require would encrypt without checking who is at the other end.
        connect_args={"ssl": ssl.create_default_context()} if wants_tls else {},
        # Neon closes connections when it goes to sleep. Test each one before using it.
        pool_pre_ping=True,
        # Keep emails, addresses and hashes out of error messages and logs.
        hide_parameters=True,
        pool_size=5,
        max_overflow=5,
    )


class Database:
    """The only way the app opens a transaction, so a caller must choose who it acts for."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[AsyncSession]:
        try:
            async with self._sessions.begin() as session:
                yield session
        except DataError as error:
            # Postgres text cannot contain the NUL character, and any text field may carry it.
            if "0x00" in str(error.orig):
                raise InvalidArgumentError("Text must not contain NUL characters.") from error
            raise

    @asynccontextmanager
    async def for_user(self, user_id: UUID) -> AsyncIterator[AsyncSession]:
        """A transaction in which row-level security shows only this user's rows."""
        async with self._transaction() as session:
            # The last argument makes the setting local to this transaction, so it cannot
            # leak to the next user of the pooled connection.
            await session.execute(select(func.set_config("app.user_id", str(user_id), True)))
            yield session

    @asynccontextmanager
    async def without_user(self) -> AsyncIterator[AsyncSession]:
        """A transaction for the catalogue and for login. Reading a user's rows here fails."""
        async with self._transaction() as session:
            yield session

    async def close(self) -> None:
        await self._engine.dispose()
