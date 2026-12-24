"""What time of day it is in India, where all our cities are."""

from datetime import datetime, timedelta, timezone
from enum import StrEnum

INDIA = timezone(timedelta(hours=5, minutes=30))


class DayPart(StrEnum):
    MORNING = "morning"
    LUNCH = "lunch"
    SNACK = "snack"
    DINNER = "dinner"
    LATE_NIGHT = "late_night"


# The hour at which each part begins. Before the first one it is still late night.
_BEGINS = [
    (5, DayPart.MORNING),
    (11, DayPart.LUNCH),
    (16, DayPart.SNACK),
    (19, DayPart.DINNER),
    (23, DayPart.LATE_NIGHT),
]


def day_part(now: datetime) -> DayPart:
    hour = now.astimezone(INDIA).hour
    begun = [part for begins, part in _BEGINS if begins <= hour]
    return begun[-1] if begun else DayPart.LATE_NIGHT
