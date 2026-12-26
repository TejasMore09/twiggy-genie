"""Application factory. Run with: uvicorn app.main:create_app --factory"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx2
from fastapi import FastAPI

from app.agent.genie import Genie
from app.agent.llm.client import create_llm_client
from app.agent.llm.voice import Voice
from app.agent.turns import Turns
from app.api import accounts, cart, catalog, chat, groups, health, home, orders, voice
from app.api.errors import add_error_handlers
from app.api.rate_limit import LimitPerToken, Limits
from app.config import Settings
from app.db.engine import Database, create_engine
from app.mcp_server.server import create_mcp_http_app, create_mcp_server
from app.services.llm_log import DatabaseCallLog
from app.services.weather import WeatherService

# Render stops the process 30 seconds after it has asked it to end.
SHUTDOWN_SECONDS = 20


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    # This only prepares the pool. The first query opens the first connection.
    database = Database(create_engine(settings.database_url))
    mcp = create_mcp_server(settings, database)
    mcp_http_app = create_mcp_http_app(mcp, settings)
    http = httpx2.AsyncClient()
    log = DatabaseCallLog(database)
    llm = create_llm_client(settings, log, http)
    turns = Turns(Genie(database, mcp, llm))

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # A mounted app's own lifespan never runs, so the MCP session manager is
        # started here. Without this, every /mcp request fails.
        async with mcp.session_manager.run():
            yield
            await turns.finish(SHUTDOWN_SECONDS)
        await http.aclose()
        await database.close()

    app = FastAPI(title="Twiggy API", lifespan=lifespan)
    app.state.settings = settings
    app.state.database = database
    app.state.turns = turns
    app.state.voice = Voice(settings.groq_api_key, log, http)
    app.state.weather = WeatherService(http, url) if (url := settings.weather_url) else None
    app.state.limits = limits = Limits()
    add_error_handlers(app)
    app.include_router(health.router)
    app.include_router(accounts.router)
    app.include_router(catalog.router)
    app.include_router(home.router)
    app.include_router(cart.router)
    app.include_router(orders.router)
    app.include_router(groups.router)
    app.include_router(chat.router)
    app.include_router(voice.router)

    # Keep this last. A mount at "/" matches every path, so any route added after it is
    # unreachable. The MCP app itself serves /mcp.
    app.mount("/", LimitPerToken(mcp_http_app, limits.mcp_per_token))
    return app
