"""What a cart costs. The cart, the preview and the order all use this result."""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Protocol


class OfferTerms(Protocol):
    """A percentage with a cap, or a fixed amount. One of the two is None."""

    @property
    def percent(self) -> int | None: ...
    @property
    def max_discount_paise(self) -> int | None: ...
    @property
    def amount_paise(self) -> int | None: ...
    @property
    def min_total_paise(self) -> int: ...


@dataclass(frozen=True)
class Bill:
    subtotal_paise: int
    discount_paise: int = 0

    @property
    def total_paise(self) -> int:
        """What the user pays. There is no delivery fee or tax (DESIGN.md, D2)."""
        return self.subtotal_paise - self.discount_paise


def missing_paise(subtotal_paise: int, offer: OfferTerms) -> int:
    """How much more has to be in the cart before the offer gives anything."""
    return max(offer.min_total_paise - subtotal_paise, 0)


def discount_paise(subtotal_paise: int, offer: OfferTerms) -> int:
    if missing_paise(subtotal_paise, offer):
        return 0
    if offer.percent is not None:
        found = subtotal_paise * offer.percent // 100
        if offer.max_discount_paise is not None:
            found = min(found, offer.max_discount_paise)
    else:
        found = offer.amount_paise or 0
    # Never more than half, so nothing is ever free. Prices are whole rupees.
    return min(found, subtotal_paise // 2) // 100 * 100


def bill(lines: Iterable[tuple[int, int]], offer: OfferTerms | None = None) -> Bill:
    """`lines` are quantities with the price of one. `offer` is the one the user chose."""
    subtotal = sum(quantity * price_paise for quantity, price_paise in lines)
    return Bill(subtotal, discount_paise(subtotal, offer) if offer else 0)
