"""Who is making the current call.

Tools can be reached through two doors, and each one proves identity differently:

* over HTTP, the MCP SDK checks the bearer token and stores the result for the request;
* inside this process, Genie has already logged the user in, so it calls `acting_as`.

Services only ever ask `require_user_id()`. With no identity it raises, so a caller that
forgets to say who they are gets nothing.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID

from mcp.server.auth.middleware.auth_context import get_access_token

_in_process_user_id: ContextVar[UUID | None] = ContextVar("in_process_user_id", default=None)


class NotAuthenticatedError(Exception):
    """No user is attached to the current call."""


@contextmanager
def acting_as(user_id: UUID) -> Iterator[None]:
    """Run in-process tool calls as this user."""
    reset_token = _in_process_user_id.set(user_id)
    try:
        yield
    finally:
        _in_process_user_id.reset(reset_token)


def require_user_id() -> UUID:
    # A verified HTTP token always wins over the in-process value.
    access_token = get_access_token()
    if access_token and access_token.subject:
        return UUID(access_token.subject)
    user_id = _in_process_user_id.get()
    if access_token or user_id is None:
        raise NotAuthenticatedError
    return user_id
