"""The fingerprint changes with everything the user agreed to, and with nothing else."""

from dataclasses import replace
from typing import Any

import pytest

from app.domain.cart_hash import CartSnapshot, cart_hash
from app.domain.guardrails import EatingRules
from app.domain.vocabulary import Allergen, Diet

RULES = EatingRules(Diet.VEG, frozenset({Allergen.PEANUT, Allergen.SOY}), frozenset({"sesame"}))
SNAPSHOT = CartSnapshot(
    cart_id="cart",
    restaurant_id="R001",
    lines=[("D0001", 2, 34300), ("D0002", 1, 20000)],
    offer_code=None,
    discount_paise=0,
    address_line="12 MG Road",
    locality="Indiranagar",
    city="Bengaluru",
    lat=12.97,
    lng=77.59,
    rules=RULES,
)
CHANGES: list[dict[str, Any]] = [
    {"cart_id": "other"},
    {"restaurant_id": "R002"},
    {"lines": [("D0001", 2, 34300)]},
    {"lines": [("D0001", 3, 34300), ("D0002", 1, 20000)]},
    {"lines": [("D0001", 2, 34400), ("D0002", 1, 20000)]},
    {"lines": [("D0003", 2, 34300), ("D0002", 1, 20000)]},
    # The same dishes and numbers, but the quantities are the other way round.
    {"lines": [("D0001", 1, 34300), ("D0002", 2, 20000)]},
    {"discount_paise": 100},
    {"offer_code": "TWIGGY001"},
    {"address_line": "13 MG Road"},
    {"locality": "Koramangala"},
    {"city": "Pune"},
    {"lat": 12.98},
    {"lng": 77.6},
    {"rules": replace(RULES, diet=Diet.JAIN)},
    {"rules": replace(RULES, allergens=RULES.allergens | {Allergen.EGG})},
    {"rules": replace(RULES, unverified_allergens=frozenset())},
]


def test_every_change_gives_another_hash() -> None:
    hashes = {cart_hash(replace(SNAPSHOT, **change)) for change in CHANGES}
    assert len(hashes | {cart_hash(SNAPSHOT)}) == len(CHANGES) + 1
    assert {name for change in CHANGES for name in change} == set(vars(SNAPSHOT))


@pytest.mark.parametrize("allergens", [["soy", "peanut"], ["peanut", "soy"]])
def test_order_does_not_matter(allergens: list[str]) -> None:
    rules = replace(RULES, allergens=frozenset(Allergen(word) for word in allergens))
    same = replace(SNAPSHOT, lines=SNAPSHOT.lines[::-1], rules=rules)
    assert cart_hash(same) == cart_hash(SNAPSHOT)
