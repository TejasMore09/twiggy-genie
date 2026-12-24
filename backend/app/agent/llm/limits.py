"""Counts what each model has used, so that we stop before the provider refuses."""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.agent.llm.models import Model

# A little more than a minute, because a request reaches the provider later than we count it.
MINUTE = timedelta(seconds=62)
# "Busy, try again" usually passes quickly and costs less than a second to hear.
FIRST_BUSY_SECONDS = 10
LONGEST_BUSY_SECONDS = 60


# Two requests of the same size at the same moment are still two requests.
@dataclass(eq=False)
class Use:
    """One request. The tokens are an estimate until the answer has arrived."""

    at: datetime
    tokens: int


class ModelLimits:
    def __init__(self, model: Model, clock: Callable[[], datetime]) -> None:
        self.model = model
        self._clock = clock
        self._uses: list[Use] = []
        self._paused_until: datetime | None = None
        self._busy_in_a_row = 0

    def add_earlier(self, uses: Iterable[Use]) -> None:
        """What was used before this process started."""
        self._uses = sorted([*uses, *self._uses], key=lambda use: use.at)

    def seconds_until_free(self, tokens: int) -> float:
        """0 if a request of this size may be sent now. Infinite if it cannot be today."""
        now = self._clock()
        model = self.model
        day_start = model.day_start(now)
        self._uses = [use for use in self._uses if use.at >= min(day_start, now - MINUTE)]
        today = [use for use in self._uses if use.at >= day_start]
        tokens_today = sum(use.tokens for use in today) + tokens
        if (
            len(today) >= model.requests_per_day
            or (model.tokens_per_day is not None and tokens_today > model.tokens_per_day)
            or tokens > model.tokens_per_minute
        ):
            return math.inf

        free_at = max(now, self._paused_until or now)
        recent = [use for use in self._uses if use.at > now - MINUTE]
        requests, used = len(recent), sum(use.tokens for use in recent)
        # Let the oldest requests drop out of the last minute until the new one fits.
        for use in recent:
            if requests < model.requests_per_minute and used + tokens <= model.tokens_per_minute:
                break
            free_at = max(free_at, use.at + MINUTE)
            requests, used = requests - 1, used - use.tokens
        return (free_at - now).total_seconds()

    def reserve(self, tokens: int) -> Use:
        """Count a request before it is sent, so that parallel turns see each other."""
        use = Use(self._clock(), tokens)
        self._uses.append(use)
        return use

    def release(self, use: Use) -> None:
        """The provider refused this request, so it does not count."""
        self._uses.remove(use)

    def answered(self) -> None:
        self._busy_in_a_row = 0

    def busy(self) -> None:
        """The provider could not answer just now. Each failure in a row doubles the pause, so a
        short hiccup does not cost a minute with a slower model, and a long one is left alone."""
        self.pause(min(FIRST_BUSY_SECONDS * 2**self._busy_in_a_row, LONGEST_BUSY_SECONDS))
        self._busy_in_a_row += 1

    def pause(self, seconds: float) -> None:
        until = self._clock() + timedelta(seconds=seconds)
        self._paused_until = max(until, self._paused_until or until)
