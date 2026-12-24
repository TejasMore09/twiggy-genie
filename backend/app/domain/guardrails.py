"""Which dishes a user may have. Every search, cart change, preview and order uses this.

There is no override: nothing here takes a "the user said it is fine" argument. The rules
come from the saved profile, and a request can only make them stricter.
"""

from collections import Counter
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol, assert_never

from app.domain.profile_words import parse_allergens
from app.domain.vocabulary import Allergen, Diet, VegType


class DishFacts(Protocol):
    """The parts of a dish that the rules look at."""

    @property
    def veg_type(self) -> str: ...
    @property
    def jain_friendly(self) -> bool: ...
    @property
    def allergens(self) -> Collection[str]: ...


@dataclass(frozen=True)
class EatingRules:
    diet: Diet
    allergens: frozenset[Allergen] = frozenset()
    # Allergens the menu data does not track. No dish can be called safe for these.
    unverified_allergens: frozenset[str] = frozenset()

    def also_avoiding(self, words: Iterable[str]) -> "EatingRules":
        """Stricter rules for one request. There is no way to remove an allergen."""
        known, unverified = parse_allergens(words)
        return EatingRules(
            self.diet, self.allergens | set(known), self.unverified_allergens | set(unverified)
        )


def unverified_message(rules: EatingRules) -> str:
    """Empty if the menu data tracks every allergen the user named."""
    if not rules.unverified_allergens:
        return ""
    names = ", ".join(sorted(rules.unverified_allergens))
    return f"The menu data does not track {names}, so no dish can be confirmed free of it."


class BlockCode(StrEnum):
    ALLERGEN_CONFLICT = "ALLERGEN_CONFLICT"
    DIET_CONFLICT = "DIET_CONFLICT"


@dataclass(frozen=True)
class Block:
    code: BlockCode
    # Built only from our own words, never from restaurant text.
    message: str


def blocks(dish: DishFacts, rules: EatingRules) -> list[Block]:
    """Every reason this dish is not allowed. An empty list means it is allowed."""
    found = []
    # An unknown word raises an error here. It must never count as "no allergen".
    conflicts = rules.allergens & {Allergen(word) for word in dish.allergens}
    if conflicts:
        names = ", ".join(sorted(conflict.replace("_", " ") for conflict in conflicts))
        message = f"Contains {names}, which the user is allergic to."
        found.append(Block(BlockCode.ALLERGEN_CONFLICT, message))
    if diet_problem := _diet_problem(dish, rules.diet):
        found.append(Block(BlockCode.DIET_CONFLICT, diet_problem))
    return found


def main_reasons(blocked: Iterable[Collection[str]]) -> list[str]:
    """The fewest reasons that together explain every blocked dish, given the reasons of each.

    If all Chinese dishes contain soy, then soy is the reason. That some of them are also not
    vegetarian would only confuse a user who is allergic to soy."""
    left = [reasons for reasons in blocked if reasons]
    found = []
    while left:
        # On a tie the first one wins, and allergens come before the diet.
        [(reason, _)] = Counter(name for reasons in left for name in reasons).most_common(1)
        found.append(reason)
        left = [reasons for reasons in left if reason not in reasons]
    return found


def _diet_problem(dish: DishFacts, diet: Diet) -> str | None:
    veg_type = VegType(dish.veg_type)
    match diet:
        case Diet.NONVEG:
            return None
        case Diet.EGGETARIAN:
            if veg_type is VegType.NONVEG:
                return "Contains meat, fish or seafood, and the user is eggetarian."
            return None
        case Diet.VEG:
            if veg_type is not VegType.VEG:
                return "Not a vegetarian dish, and the user is vegetarian."
            return None
        case Diet.JAIN:
            if veg_type is not VegType.VEG or not dish.jain_friendly:
                return "Not a Jain-friendly dish, and the user is Jain."
            return None
        case _:
            assert_never(diet)
