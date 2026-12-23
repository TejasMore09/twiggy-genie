"""Order status, calculated from the time instead of stored.

Nothing has to run in the background to move an order along, so the status is still right
after the server sleeps or restarts. Deliveries are simulated: `sim_speed` says how many
delivery minutes pass in one real minute.
"""

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

ACCEPTED_AFTER_MINUTES = 2
PREPARING_AFTER_MINUTES = 8


class OrderStatus(StrEnum):
    PLACED = "PLACED"
    ACCEPTED = "ACCEPTED"
    PREPARING = "PREPARING"
    OUT_FOR_DELIVERY = "OUT_FOR_DELIVERY"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


@dataclass(frozen=True)
class Step:
    status: OrderStatus
    at: datetime


@dataclass(frozen=True)
class Lifecycle:
    """One order's schedule. All its times are real times; minutes are delivery minutes."""

    placed_at: datetime
    prep_minutes: int
    travel_minutes: int
    sim_speed: int
    cancelled_at: datetime | None = None

    def __post_init__(self) -> None:
        if self.prep_minutes <= PREPARING_AFTER_MINUTES:
            raise ValueError("The food cannot leave before the kitchen starts on it")

    def _real_time(self, minutes: int) -> datetime:
        return self.placed_at + timedelta(minutes=minutes) / self.sim_speed

    def _planned(self) -> list[Step]:
        total = self.prep_minutes + self.travel_minutes
        return [
            Step(OrderStatus.PLACED, self.placed_at),
            Step(OrderStatus.ACCEPTED, self._real_time(ACCEPTED_AFTER_MINUTES)),
            Step(OrderStatus.PREPARING, self._real_time(PREPARING_AFTER_MINUTES)),
            Step(OrderStatus.OUT_FOR_DELIVERY, self._real_time(self.prep_minutes)),
            Step(OrderStatus.DELIVERED, self._real_time(total)),
        ]

    @property
    def timeline(self) -> list[Step]:
        """Every step, past and future. A cancelled order ends at the cancellation."""
        if self.cancelled_at is None:
            return self._planned()
        done = [step for step in self._planned() if step.at < self.cancelled_at]
        return [*done, Step(OrderStatus.CANCELLED, self.cancelled_at)]

    @property
    def cancel_before(self) -> datetime:
        """The kitchen starts at this moment, and from then on the order cannot be cancelled."""
        return self._real_time(PREPARING_AFTER_MINUTES)

    def status(self, now: datetime) -> OrderStatus:
        if self.cancelled_at is not None:
            return OrderStatus.CANCELLED
        reached = [step.status for step in self._planned() if step.at <= now]
        # A clock that runs slightly behind must not leave a new order without a status.
        return reached[-1] if reached else OrderStatus.PLACED

    def can_cancel(self, now: datetime) -> bool:
        return self.cancelled_at is None and now < self.cancel_before

    def next_change(self, now: datetime) -> datetime | None:
        """When live tracking should look again. None once nothing more can happen."""
        if self.cancelled_at is not None:
            return None
        return next((step.at for step in self._planned() if step.at > now), None)

    def minutes_remaining(self, now: datetime) -> int | None:
        """Delivery minutes until the food arrives. None if the order was cancelled."""
        if self.cancelled_at is not None:
            return None
        # Asked first, because rounded times could otherwise leave a delivered order with a
        # minute to go.
        if self.status(now) is OrderStatus.DELIVERED:
            return 0
        total = self.prep_minutes + self.travel_minutes
        passed = (now - self.placed_at) * self.sim_speed / timedelta(minutes=1)
        return min(total, math.ceil(total - passed))


def simulation_note(sim_speed: int) -> str:
    """Without this, an assistant would tell the user to wait half an hour for an order that
    arrives in five minutes."""
    if sim_speed == 1:
        return "Simulated delivery running in real time."
    return (
        f"Simulated delivery running at {sim_speed}x speed: "
        f"1 real minute = {sim_speed} delivery minutes."
    )
