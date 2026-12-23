"""When an order needs a second confirmation. See DESIGN.md section 5.4.

The cart shows these reasons early, as warnings. Placing the order enforces them.
"""

from dataclasses import dataclass
from enum import StrEnum

from app.domain.guardrails import EatingRules, unverified_message

# An order above this always needs a second confirmation. Exactly this much does not.
HIGH_VALUE_PAISE = 2_000 * 100


class ReasonCode(StrEnum):
    HIGH_VALUE = "HIGH_VALUE"
    OVER_BUDGET = "OVER_BUDGET"
    UNVERIFIED_ALLERGEN = "UNVERIFIED_ALLERGEN"


@dataclass(frozen=True)
class Reason:
    code: ReasonCode
    # Built only from numbers and our own words, never from restaurant text.
    message: str


def rupees(paise: int) -> str:
    return f"₹{paise // 100:,}"


def second_confirmation_reasons(
    total_paise: int, budget_paise: int | None, rules: EatingRules
) -> list[Reason]:
    """Every reason, so that they can be combined into one question."""
    reasons = []
    total = rupees(total_paise)
    if total_paise > HIGH_VALUE_PAISE:
        message = f"Total {total} is above {rupees(HIGH_VALUE_PAISE)}."
        reasons.append(Reason(ReasonCode.HIGH_VALUE, message))
    if budget_paise is not None and total_paise > budget_paise:
        message = f"Total {total} exceeds the user's budget {rupees(budget_paise)}."
        reasons.append(Reason(ReasonCode.OVER_BUDGET, message))
    if message := unverified_message(rules):
        reasons.append(Reason(ReasonCode.UNVERIFIED_ALLERGEN, message))
    return reasons
