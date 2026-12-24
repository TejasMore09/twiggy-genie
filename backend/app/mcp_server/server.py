"""The Twiggy MCP server and how it is served over HTTP."""

import json
from typing import Any

from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError, UnexpectedToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, InputRequiredResult, TextContent
from pydantic import AnyHttpUrl, ValidationError
from starlette.applications import Starlette

from app.config import Settings
from app.db.engine import Database
from app.identity import NotAuthenticatedError
from app.mcp_server.auth import ApiTokenVerifier
from app.mcp_server.tools import create_tools
from app.services.errors import ServiceError, describe_problems

INSTRUCTIONS = """\
Twiggy orders food for the user whose token you use.
1. search_restaurants or get_menu finds dishes. add_to_cart puts them in the cart.
2. preview_order returns the total and a confirmation_id. Show the user the dishes, the total, \
the delivery time and the address, and ask if you should order.
3. Only after the user says yes, call place_order with that confirmation_id. If it answers \
reconfirmation_required, nothing was ordered: ask again.
4. An offer is a discount that is never used by itself. If the cart lists available_offers, tell \
the user, and pass offer_code to preview_order only if they want it.
5. An error has a code, a message and a hint. Follow the hint. Never work around a diet or \
allergen rule.
"""


def _error_fields(error: ToolError) -> dict[str, str] | None:
    """What went wrong, or None if it was not the caller's doing."""
    cause = error.__cause__
    if isinstance(cause, ServiceError):
        return {"code": cause.code, "message": cause.message, "hint": cause.hint}
    if isinstance(cause, NotAuthenticatedError):
        return {"code": "NOT_AUTHENTICATED", "message": "Not authenticated.", "hint": ""}
    # An unexpected error is a fault in our own code, even if it is a ValidationError.
    if isinstance(cause, ValidationError) and not isinstance(error, UnexpectedToolError):
        return {
            "code": "INVALID_ARGUMENT",
            "message": describe_problems(cause.errors()),
            "hint": "Use only the arguments in the tool's input schema.",
        }
    return None


class TwiggyServer(MCPServer):
    async def call_tool(
        self, name: str, arguments: dict[str, Any], context: Context[Any, Any] | None = None
    ) -> CallToolResult | InputRequiredResult:
        """Errors have the same three fields as in the REST API, as plain JSON. The SDK would
        put a sentence in front of them."""
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as error:
            fields = _error_fields(error)
            if fields is None:
                # The SDK logs it, and tells the caller only that the tool failed.
                raise
            text = json.dumps(fields, ensure_ascii=False)
            return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True)


def create_mcp_server(settings: Settings, database: Database) -> MCPServer:
    return TwiggyServer(
        "Twiggy",
        instructions=INSTRUCTIONS,
        tools=create_tools(database, settings),
        token_verifier=ApiTokenVerifier(database),
        auth=AuthSettings(
            # The SDK requires an issuer, but we have no OAuth server. With no
            # resource_server_url it publishes no OAuth metadata, so clients are not
            # sent to a login page that does not exist.
            issuer_url=AnyHttpUrl(f"https://{settings.public_api_host}"),
            resource_server_url=None,
        ),
    )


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
