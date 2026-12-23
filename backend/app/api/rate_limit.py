"""Request limits, kept in memory. That is enough because there is one server instance."""

import time
from collections.abc import Callable

from fastapi import Request

from app.services.errors import RateLimitedError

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
        # Everyone who uses the web app reaches us through a few Vercel addresses, so this
        # one has to be generous.
        self.accounts_per_address = RateLimiter(60)
        self.eval_per_address = RateLimiter(60)


def client_address(request: Request) -> str:
    # Render sits behind Cloudflare, which sets this header itself. X-Forwarded-For is not
    # used, because a caller can put any address in it.
    address = request.headers.get("cf-connecting-ip")
    return address or (request.client.host if request.client else "unknown")
