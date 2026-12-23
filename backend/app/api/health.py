"""Health checks. They are separate on purpose: only /readyz touches the database."""

from functools import cache

from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi import APIRouter, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.dependencies import SettingsDep
from app.config import REPO_ROOT
from app.db.engine import Database

router = APIRouter()


@cache
def expected_revision() -> str | None:
    """The newest migration in this version of the code."""
    config = Config(REPO_ROOT / "backend" / "alembic.ini")
    return ScriptDirectory.from_config(config).get_current_head()


@router.get("/healthz")
async def healthz(settings: SettingsDep) -> dict[str, str]:
    """The keepalive ping calls this. A database query here would stop Neon from sleeping
    and use up its free hours."""
    return {"status": "ok", "commit": settings.render_git_commit[:7]}


@router.get("/readyz")
async def readyz(request: Request, response: Response) -> dict[str, str]:
    """For checking a deployment by hand: is the database reachable and up to date?"""
    database: Database = request.app.state.database
    try:
        async with database.without_user() as session:
            revision = await session.scalar(text("SELECT version_num FROM alembic_version"))
            has_menu = await session.scalar(text("SELECT EXISTS (SELECT FROM dishes)"))
    except (SQLAlchemyError, OSError):
        response.status_code = 503
        return {"status": "database unavailable"}
    if revision != expected_revision():
        response.status_code = 503
        return {"status": "migrations pending"}
    if not has_menu:
        response.status_code = 503
        return {"status": "menu not seeded"}
    return {"status": "ok"}
