"""The MCP tools. Each one only passes its arguments on to a service."""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from app.config import Settings
from app.db.engine import Database
from app.identity import NotAuthenticatedError, require_user_id
from app.services import checkout
from app.services.checkout import PlaceResult, PreviewView
from app.services.errors import ServiceError
from app.services.profiles import Rupees


@contextmanager
def _current_user() -> Iterator[UUID]:
    """Who is calling. A business error becomes a tool error with the same three fields as in
    the REST API, so the assistant can read the hint and act on it."""
    try:
        yield require_user_id()
    except NotAuthenticatedError as error:
        raise ToolError("Not authenticated.") from error
    except ServiceError as error:
        reply = {"code": error.code, "message": error.message, "hint": error.hint}
        raise ToolError(json.dumps(reply, ensure_ascii=False)) from error


def add_tools(mcp: MCPServer, database: Database, settings: Settings) -> None:
    @mcp.tool(
        description="Check the cart and get a confirmation id for place_order. This does not "
        "order anything. Show the user the dishes, the total, the delivery time and the address, "
        "and wait for their yes.",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
    async def preview_order(
        max_total: Annotated[
            Rupees | None,
            Field(description="The most the user said they want to pay for the whole order."),
        ] = None,
    ) -> PreviewView:
        with _current_user() as user_id:
            return await checkout.preview_order(database, user_id, max_total)

    @mcp.tool(
        description="Place the order that the user just approved. Call this only after the user "
        "said yes to the preview. If the status is reconfirmation_required, nothing was ordered: "
        "ask the user again and follow the message.",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=True,
            open_world_hint=False,
        ),
    )
    async def place_order(
        confirmation_id: Annotated[
            str, Field(description="From preview_order. It works for 10 minutes.")
        ],
    ) -> PlaceResult:
        with _current_user() as user_id:
            return await checkout.place_order(
                database, user_id, confirmation_id, settings.sim_speed
            )
