"""A fingerprint of everything the user agreed to when they saw a preview.

`place_order` calculates it again. If anything is different by then, the old confirmation no
longer fits, and nobody has to remember to cancel it. See DESIGN.md section 5.2.
"""

import hashlib
import json
from dataclasses import asdict, dataclass

from app.domain.guardrails import EatingRules


@dataclass(frozen=True)
class CartSnapshot:
    cart_id: str
    restaurant_id: str
    # Dish id, quantity and the price of one in paise.
    lines: list[tuple[str, int, int]]
    # The offer the user chose, and what it gives.
    offer_code: str | None
    discount_paise: int
    address_line: str
    locality: str
    city: str
    lat: float
    lng: float
    rules: EatingRules


def cart_hash(snapshot: CartSnapshot) -> str:
    content = asdict(snapshot)
    # Neither order means anything, so it must not change the result.
    content["lines"] = sorted(snapshot.lines)
    content["rules"] = {
        "diet": snapshot.rules.diet,
        "allergens": sorted(snapshot.rules.allergens),
        "unverified_allergens": sorted(snapshot.rules.unverified_allergens),
    }
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()
