"""The Twiggy MCP server and how it is served over HTTP."""

from uuid import UUID

from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import AnyHttpUrl, BaseModel
from starlette.applications import Starlette

from app.config import Settings
from app.db.engine import Database
from app.identity import NotAuthenticatedError, require_user_id
from app.mcp_server.auth import ApiTokenVerifier
from app.mcp_server.tools import add_tools


class WhoAmI(BaseModel):
    user_id: UUID


def create_mcp_server(settings: Settings, database: Database) -> MCPServer:
    mcp = MCPServer(
        "Twiggy",
        token_verifier=ApiTokenVerifier(database),
        auth=AuthSettings(
            # The SDK requires an issuer, but we have no OAuth server. With no
            # resource_server_url it publishes no OAuth metadata, so clients are not
            # sent to a login page that does not exist.
            issuer_url=AnyHttpUrl(f"https://{settings.public_api_host}"),
            resource_server_url=None,
        ),
    )

    @mcp.tool(
        description="Skeleton tool: returns the user id behind the bearer token.",
        annotations=ToolAnnotations(
            read_only_hint=True, idempotent_hint=True, open_world_hint=False
        ),
    )
    def whoami() -> WhoAmI:
        try:
            return WhoAmI(user_id=require_user_id())
        except NotAuthenticatedError as error:
            raise ToolError("Not authenticated.") from error

    add_tools(mcp, database, settings)
    return mcp


def create_mcp_http_app(mcp: MCPServer, settings: Settings) -> Starlette:
    hosts = [settings.public_api_host, f"{settings.public_api_host}:*"]
    if settings.environment == "development":
        hosts += ["localhost:*", "127.0.0.1:*"]
    return mcp.streamable_http_app(
        stateless_http=True,
        json_response=True,
        transport_security=TransportSecuritySettings(
            allowed_hosts=hosts,
            allowed_origins=[settings.web_origin],
        ),
    )
