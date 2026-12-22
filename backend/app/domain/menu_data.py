"""Corrections and checks for the provided menu data. Used once, by the seed."""

import re

from app.domain.vocabulary import Allergen


def complete_allergens(dish_name: str, labelled: list[Allergen]) -> list[Allergen]:
    """Add the allergen the dataset has no label for: every Fish Fry is missing "fish"."""
    allergens = set(labelled)
    if re.search(r"\bfish\b", dish_name, re.IGNORECASE):
        allergens.add(Allergen.FISH)
    return sorted(allergens)


def has_unexpected_text(description: str, cuisine: str, city: str) -> bool:
    """True if a description says anything beyond the dataset's one standard sentence.

    All eight prompt injections were added after that sentence. This is only for reports and
    tests. Safety does not depend on it, because no description ever reaches a model.
    """
    return description != f"{cuisine} favourites in {city}, cooked fresh."
