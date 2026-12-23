import pytest

from app.api import rate_limit
from app.api.rate_limit import RateLimiter
from app.services.errors import RateLimitedError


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
