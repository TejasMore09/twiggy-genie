"""Request limits, kept in memory. That is enough because there is one server instance."""

import time
from collections.abc import Callable

from fastapi import Request
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Receive, Scope, Send

from app.services.errors import RateLimitedError
from app.services.secrets import hash_token

WINDOW_SECONDS = 60
MAX_KEYS = 10_000


class RateLimiter:
    """Allows `limit` calls per key in each one-minute window."""

    def __init__(self, limit: int, clock: Callable[[], float] = time.monotonic) -> None:
        self._limit = limit
        self._clock = clock
        self._windows: dict[str, tuple[float, int]] = {}

    def check(self, key: str) -> None:
        now = self._clock()
        started, count = self._windows.get(key, (now, 0))
        if now - started >= WINDOW_SECONDS:
            started, count = now, 0
        if count >= self._limit:
            raise RateLimitedError(int(started + WINDOW_SECONDS - now) + 1)
        if key not in self._windows and len(self._windows) >= MAX_KEYS:
            self._forget_old(now)
        self._windows[key] = (started, count + 1)

    def _forget_old(self, now: float) -> None:
        """Keep memory bounded when many different keys arrive."""
        self._windows = {k: w for k, w in self._windows.items() if now - w[0] < WINDOW_SECONDS}
        while len(self._windows) >= MAX_KEYS:
            self._windows.pop(next(iter(self._windows)))


class Limits:
    def __init__(self) -> None:
        # Password guessing against one account, from any number of addresses.
        self.login_per_email = RateLimiter(10)
        # The same for someone who found an open browser and wants to delete the account.
        self.password_per_user = RateLimiter(5)
        # Everyone who uses the web app reaches us through a few Vercel addresses, so this
        # one has to be generous.
        self.accounts_per_address = RateLimiter(60)
        self.eval_per_address = RateLimiter(60)
        # One message needs two to four model calls, and a free model allows 15 a minute.
        self.chat_per_user = RateLimiter(12)
        # A page opens one stream for each order it shows, and again after a lost connection.
        self.tracking_per_user = RateLimiter(60)
        # A script that calls one tool after another reaches about 400 a minute on the live site.
        self.mcp_per_token = RateLimiter(600)


class LimitPerToken:
    """Wraps the MCP app, which is not a FastAPI route. Genie does not pass through here."""

    def __init__(self, app: ASGIApp, limiter: RateLimiter) -> None:
        self._app = app
        self._limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            authorization = Headers(scope=scope).get("authorization", "")
            # The scheme is left out of the key: "bearer" and "Bearer" are the same token.
            if token := authorization[len("Bearer ") :]:
                self._limiter.check(hash_token(token).hex())
        await self._app(scope, receive, send)


def client_address(request: Request) -> str:
    # Render sits behind Cloudflare, which sets this header itself. X-Forwarded-For is not
    # used, because a caller can put any address in it.
    address = request.headers.get("cf-connecting-ip")
    return address or (request.client.host if request.client else "unknown")
