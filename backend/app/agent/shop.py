"""Genie's only way to restaurants, carts and orders: the same MCP tools that other assistants
use, called inside this process. It has no other way to change anything.
"""

import json
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from mcp import Client
from mcp.types import CallToolResult

from app.db.engine import Database
from app.services import again, catalog
from app.services.again import Usual
from app.services.catalog import BrowseInput, RestaurantMatch, SearchResult
from app.services.errors import ServiceError


class ToolFailedError(ServiceError):
    """A tool refused. The code, message and hint are the tool's own."""

    def __init__(self, code: str, message: str, hint: str) -> None:
        super().__init__(message, hint)
        self.code = code


class Shop:
    """For one user. The client must have been opened inside `acting_as` for the same user."""

    def __init__(self, client: Client, database: Database, user_id: UUID) -> None:
        self._client = client
        self._database = database
        self._user_id = user_id

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        result = await self._client.call_tool(tool, arguments)
        if not isinstance(result, CallToolResult) or result.structured_content is None:
            raise _failure(result)
        content: dict[str, Any] = result.structured_content
        return content

    async def find_restaurant(self, name: str) -> RestaurantMatch:
        """Read-only, and not a tool, because the eight tools are fixed."""
        return await catalog.find_restaurant(self._database, self._user_id, name)

    async def browse(self, **wishes: Any) -> SearchResult:
        """Every open restaurant of the city at once. The tool returns at most ten, which is too
        few to say how many there are."""
        wanted = BrowseInput.model_validate(wishes)
        return await catalog.search_restaurants(self._database, self._user_id, wanted)

    async def find_usual(self, avoid: Iterable[str]) -> Usual | None:
        """Read-only as well. Its dishes go into the cart through the tool, like any other."""
        return await again.find_usual(self._database, self._user_id, avoid)


def _failure(result: Any) -> ToolFailedError:
    try:
        return ToolFailedError(**json.loads(result.content[0].text))
    except (AttributeError, IndexError, TypeError, ValueError):
        return ToolFailedError("INTERNAL", "Something went wrong.", "Try again.")
