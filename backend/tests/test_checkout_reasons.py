"""When an order needs a second confirmation."""

import pytest

from app.domain.checkout import second_confirmation_reasons
from app.domain.guardrails import EatingRules
from app.domain.vocabulary import Diet

PLAIN = EatingRules(Diet.VEG)


@pytest.mark.parametrize(
    ("total", "budget", "codes"),
    [
        (2_000, None, []),
        (2_001, None, ["HIGH_VALUE"]),
        (500, 500, []),
        (501, 500, ["OVER_BUDGET"]),
        (2_001, 2_000, ["HIGH_VALUE", "OVER_BUDGET"]),
        (2_001, 3_000, ["HIGH_VALUE"]),
    ],
)
def test_limits(total: int, budget: int | None, codes: list[str]) -> None:
    budget_paise = None if budget is None else budget * 100
    reasons = second_confirmation_reasons(total * 100, budget_paise, PLAIN)
    assert [reason.code for reason in reasons] == codes


def test_messages() -> None:
    rules = EatingRules(Diet.VEG, unverified_allergens=frozenset({"sesame", "mustard"}))
    reasons = second_confirmation_reasons(2_280_00, 500_00, rules)
    assert [reason.message for reason in reasons] == [
        "Total ₹2,280 is above ₹2,000.",
        "Total ₹2,280 exceeds the user's budget ₹500.",
        "The menu data does not track mustard, sesame, so no dish can be confirmed free of it.",
    ]
