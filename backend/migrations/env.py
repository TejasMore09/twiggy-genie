"""Runs migrations as the database owner. See MIGRATION_DATABASE_URL in .env.example."""

import asyncio

from alembic import context
from sqlalchemy import Connection, text

from app.config import MigrationSettings
from app.db.engine import create_engine
from app.db.models import Base

# Any fixed number works. It stops two deployments from migrating at the same time.
MIGRATION_LOCK = 20261227


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        connection.execute(text(f"SELECT pg_advisory_xact_lock({MIGRATION_LOCK})"))
        context.run_migrations()


async def main() -> None:
    engine = create_engine(MigrationSettings().migration_database_url)
    async with engine.connect() as connection:
        await connection.run_sync(run_migrations)
    await engine.dispose()


asyncio.run(main())
