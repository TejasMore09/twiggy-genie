"""The offers of our restaurants. They are made up, and always the same for a restaurant.

There are no dates, so a test finds the same offer every day. See DESIGN.md section 16.2.
"""

import hashlib
from dataclasses import dataclass

from app.domain.pricing import OfferTerms


@dataclass(frozen=True)
class Terms:
    min_total_paise: int
    percent: int | None = None
    max_discount_paise: int | None = None
    amount_paise: int | None = None


def _percent(percent: int, up_to: int, from_total: int) -> Terms:
    return Terms(from_total * 100, percent=percent, max_discount_paise=up_to * 100)


def _flat(amount: int, from_total: int) -> Terms:
    return Terms(from_total * 100, amount_paise=amount * 100)


# In rupees.
KINDS = (
    _percent(10, up_to=60, from_total=199),
    _percent(20, up_to=80, from_total=299),
    _percent(25, up_to=120, from_total=499),
    _flat(40, from_total=249),
    _flat(75, from_total=449),
)
# Of every twelve restaurants, about five have an offer.
SHARE = (5, 12)


def offer_of(restaurant_id: str) -> Terms | None:
    """Python's own hash() changes with every start, so it cannot be used here."""
    number = int.from_bytes(hashlib.sha256(restaurant_id.encode()).digest()[:4])
    having, of = SHARE
    if number % of >= having:
        return None
    return KINDS[number // of % len(KINDS)]


def code_of(restaurant_id: str) -> str:
    """R017 has TWIGGY017. There is one offer for each restaurant, so the code is unique."""
    return f"TWIGGY{restaurant_id.removeprefix('R')}"


def title(offer: OfferTerms) -> str:
    if offer.percent is None:
        return f"₹{(offer.amount_paise or 0) // 100} off"
    text = f"{offer.percent}% off"
    if offer.max_discount_paise is not None:
        text += f" up to ₹{offer.max_discount_paise // 100}"
    return text
