"""What a cart costs. The cart, the preview and the order all use this result."""

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Bill:
    subtotal_paise: int
    # Always 0 until offers exist. See DESIGN.md section 16.2.
    discount_paise: int = 0

    @property
    def total_paise(self) -> int:
        """What the user pays. There is no delivery fee or tax (DESIGN.md, D2)."""
        return self.subtotal_paise - self.discount_paise


def bill(lines: Iterable[tuple[int, int]]) -> Bill:
    """`lines` are quantities with the price of one."""
    return Bill(sum(quantity * price_paise for quantity, price_paise in lines))
