from collections.abc import Iterable
from typing import Any

import pytest
from starlette.requests import Request

from app.api import rate_limit
from app.api.rate_limit import ChatsPerDay, RateLimiter
from app.services.errors import DailyLimitError, RateLimitedError


def test_limit_applies_per_key_and_ends_after_a_minute() -> None:
    now = 0.0
    limiter = RateLimiter(2, clock=lambda: now)
    limiter.check("a")
    limiter.check("a")
    with pytest.raises(RateLimitedError) as error:
        limiter.check("a")
    assert error.value.retry_after_seconds == 61
    limiter.check("b")
    now = 60.0
    limiter.check("a")


def test_memory_stays_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(rate_limit, "MAX_KEYS", 3)
    limiter = RateLimiter(1, clock=lambda: 0.0)
    for number in range(10):
        limiter.check(str(number))
    assert len(limiter._windows) == 3


def sent(connection: str, visitor: str | None = None) -> Request:
    headers: Iterable[tuple[bytes, bytes]] = [(b"cf-connecting-ip", connection.encode())]
    if visitor:
        headers = [*headers, (b"x-forwarded-for", f"{visitor}, {connection}".encode())]
    scope: dict[str, Any] = {"type": "http", "headers": headers}
    return Request(scope)


def test_one_person_cannot_use_up_the_day() -> None:
    now = 0.0
    chats = ChatsPerDay(clock=lambda: now)
    for _ in range(300):
        chats.check(sent("vercel", "203.0.113.1"))
    with pytest.raises(DailyLimitError):
        chats.check(sent("vercel", "203.0.113.1"))
    # Somebody else behind the same web app is not affected.
    chats.check(sent("vercel", "203.0.113.2"))
    now = 23 * 60 * 60
    with pytest.raises(DailyLimitError):
        chats.check(sent("vercel", "203.0.113.1"))
    now = 24 * 60 * 60
    chats.check(sent("vercel", "203.0.113.1"))


def test_a_new_made_up_address_for_each_message_does_not_help() -> None:
    chats = ChatsPerDay(clock=lambda: 0.0)
    for number in range(450):
        chats.check(sent("198.51.100.7", f"10.0.{number // 250}.{number % 250}"))
    with pytest.raises(DailyLimitError):
        chats.check(sent("198.51.100.7", "10.9.9.9"))
    chats.check(sent("198.51.100.8"))


def test_the_limit_of_a_day_is_not_the_limit_of_a_minute() -> None:
    now = 0.0
    limiter = RateLimiter(1, clock=lambda: now, window_seconds=180)
    limiter.check("a")
    now = 179.0
    with pytest.raises(RateLimitedError):
        limiter.check("a")
    now = 180.0
    limiter.check("a")
