"""What routes need: the database, the settings, and who is calling."""

from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request, Response

from app.api.rate_limit import Limits
from app.config import Settings
from app.db.engine import Database
from app.services import accounts, tokens
from app.services.errors import ForbiddenError, NotLoggedInError
from app.services.weather import WeatherService

SESSION_COOKIE = "twiggy_session"


def _settings(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def _database(request: Request) -> Database:
    database: Database = request.app.state.database
    return database


def _limits(request: Request) -> Limits:
    limits: Limits = request.app.state.limits
    return limits


def _weather(request: Request) -> WeatherService | None:
    weather: WeatherService | None = request.app.state.weather
    return weather


SettingsDep = Annotated[Settings, Depends(_settings)]
DatabaseDep = Annotated[Database, Depends(_database)]
LimitsDep = Annotated[Limits, Depends(_limits)]
WeatherDep = Annotated[WeatherService | None, Depends(_weather)]


def require_web_origin(request: Request, settings: SettingsDep) -> None:
    """Refuse a request that another website made the user's browser send.

    Browsers attach the session cookie by themselves, so the cookie alone does not prove that
    the user meant it. They also send Origin, which a web page cannot fake.
    """
    if request.headers.get("origin") != settings.web_origin:
        raise ForbiddenError("This request did not come from the Twiggy web app.")


async def _session_user(request: Request, settings: SettingsDep, database: DatabaseDep) -> UUID:
    if request.method not in ("GET", "HEAD"):
        require_web_origin(request, settings)
    cookie = request.cookies.get(SESSION_COOKIE)
    user_id = await accounts.user_for_session(database, cookie) if cookie else None
    if user_id is None:
        raise NotLoggedInError("You are not logged in.")
    return user_id


async def _any_user(request: Request, settings: SettingsDep, database: DatabaseDep) -> UUID:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if not scheme:
        return await _session_user(request, settings, database)
    verified = await tokens.verify_token(database, token) if scheme.lower() == "bearer" else None
    if verified is None:
        raise NotLoggedInError("The API token is missing, wrong, expired or revoked.")
    return verified.user_id


# Logged in to the web app. Used for changing the profile and for managing tokens, so a
# token given to an assistant can never loosen the user's food rules or create more tokens.
SessionUser = Annotated[UUID, Depends(_session_user)]
# Logged in to the web app, or holding an API token.
AnyUser = Annotated[UUID, Depends(_any_user)]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


# For replies about one user, so that no cache on the way ever keeps them.
PRIVATE = Depends(_no_store)
WEB_ORIGIN_ONLY = Depends(require_web_origin)
