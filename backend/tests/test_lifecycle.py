from datetime import UTC, datetime, timedelta

import pytest

from app.domain.lifecycle import Lifecycle, OrderStatus, simulation_note

START = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
FORWARD = [
    OrderStatus.PLACED,
    OrderStatus.ACCEPTED,
    OrderStatus.PREPARING,
    OrderStatus.OUT_FOR_DELIVERY,
    OrderStatus.DELIVERED,
]


def order(
    prep: int = 20, travel: int = 10, speed: int = 6, cancelled_after: float | None = None
) -> Lifecycle:
    cancelled_at = None if cancelled_after is None else after(cancelled_after)
    return Lifecycle(START, prep, travel, speed, cancelled_at)


def after(seconds: float) -> datetime:
    return START + timedelta(seconds=seconds)


@pytest.mark.parametrize(
    ("seconds", "status"),
    [
        (-1, "PLACED"),  # a clock that runs slightly behind
        (0, "PLACED"),
        (19.9, "PLACED"),
        (20, "ACCEPTED"),
        (79.9, "ACCEPTED"),
        (80, "PREPARING"),
        (199.9, "PREPARING"),
        (200, "OUT_FOR_DELIVERY"),
        (299.9, "OUT_FOR_DELIVERY"),
        (300, "DELIVERED"),
        (1_000_000, "DELIVERED"),
    ],
)
def test_status_table_from_the_design(seconds: float, status: str) -> None:
    assert order().status(after(seconds)) == status


# The shortest and longest cooking time in the menu, no ride and a long one, and speeds that
# do not divide a minute evenly.
@pytest.mark.parametrize("prep", [10, 12, 30])
@pytest.mark.parametrize("travel", [0, 1, 45])
@pytest.mark.parametrize("speed", [1, 6, 7, 60])
def test_following_next_change_visits_every_status(prep: int, travel: int, speed: int) -> None:
    """This is how live tracking works: sleep until the next change, then look again."""
    lifecycle = order(prep, travel, speed)
    now = START
    seen = [lifecycle.status(now)]
    left = [lifecycle.minutes_remaining(now)]
    while (change := lifecycle.next_change(now)) is not None:
        # Nothing changes until the very last moment before it.
        assert lifecycle.status(change - timedelta(microseconds=1)) == seen[-1]
        now = change
        seen.append(lifecycle.status(now))
        left.append(lifecycle.minutes_remaining(now))
    if travel == 0:
        # The food leaves and arrives in the same moment.
        assert seen == [status for status in FORWARD if status != "OUT_FOR_DELIVERY"]
    else:
        assert seen == FORWARD
    assert left[0] == prep + travel
    assert left[-1] == 0
    assert left == sorted(left, key=lambda minutes: -(minutes or 0))
    assert [step.status for step in lifecycle.timeline] == FORWARD


def test_minutes_remaining() -> None:
    lifecycle = order()
    remaining = [lifecycle.minutes_remaining(after(s)) for s in (-5, 0, 5, 10, 299, 300, 999)]
    assert remaining == [30, 30, 30, 29, 1, 0, 0]


def test_cancel_is_possible_until_the_kitchen_starts() -> None:
    lifecycle = order()
    assert lifecycle.cancel_before == after(80)
    assert lifecycle.can_cancel(after(0))
    assert lifecycle.can_cancel(after(79.9))
    assert not lifecycle.can_cancel(after(80))
    for seconds in range(400):
        now = after(seconds)
        early = lifecycle.status(now) in (OrderStatus.PLACED, OrderStatus.ACCEPTED)
        assert lifecycle.can_cancel(now) == early


def test_cancelled_is_final() -> None:
    lifecycle = order(cancelled_after=30)
    for seconds in (30, 300, 10_000):
        now = after(seconds)
        assert lifecycle.status(now) == OrderStatus.CANCELLED
        assert not lifecycle.can_cancel(now)
        assert lifecycle.next_change(now) is None
        assert lifecycle.minutes_remaining(now) is None
    assert [(step.status, step.at) for step in lifecycle.timeline] == [
        ("PLACED", after(0)),
        ("ACCEPTED", after(20)),
        ("CANCELLED", after(30)),
    ]


def test_food_cannot_leave_before_the_kitchen_starts() -> None:
    with pytest.raises(ValueError, match="cannot leave"):
        order(prep=8)


def test_simulation_note() -> None:
    assert simulation_note(6) == (
        "Simulated delivery running at 6x speed: 1 real minute = 6 delivery minutes."
    )
    assert simulation_note(1) == "Simulated delivery running in real time."
