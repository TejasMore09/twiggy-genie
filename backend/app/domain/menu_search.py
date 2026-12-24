"""Matching a few search words against dish names and cuisines.

Restaurant names say nothing about the food ("Biryani Hub 70" is a healthy-food place), so a
restaurant's name only counts when the whole name is given.
"""

import re
from collections.abc import Iterable
from difflib import get_close_matches

# Words that carry no information about the dish.
FILLER = frozenset(
    "a an and any dish dishes food for in me meal meals of or please restaurant restaurants "
    "some something the with".split()
)
SAME_WORD = {"sweet": "dessert", "idly": "idli"}
SIZE = re.compile(r" \((Regular|Large|Combo|Special)\)$")
# High enough that "panner" finds "paneer", and "kadhi" does not find "kathi".
SPELLING_CUTOFF = 0.82
# One letter changes a short word into another one: the "ice" of ice cream is not "rice".
SHORTEST_CORRECTED = 4


def base_name(dish_name: str) -> str:
    """The dish without its size: "Dal Makhani (Large)" becomes "Dal Makhani"."""
    return SIZE.sub("", dish_name)


def words(text: str) -> frozenset[str]:
    found = set()
    for word in re.findall(r"\w+", text.casefold()):
        if word in FILLER or word.isdigit():
            continue
        if len(word) > 3 and not word.endswith("ss"):
            word = word.removesuffix("s")
        found.add(SAME_WORD.get(word, word))
    return frozenset(found)


def correct_spelling(query: frozenset[str], menu_words: Iterable[str]) -> frozenset[str]:
    """Replace a word the menu does not have with a very similar one that it does have."""
    known = sorted(set(menu_words))
    corrected = set()
    for word in query:
        is_right = word in known or len(word) < SHORTEST_CORRECTED
        close = [] if is_right else get_close_matches(word, known, 1, SPELLING_CUTOFF)
        corrected.add(close[0] if close else word)
    return frozenset(corrected)


def same_name(query: str, restaurant_name: str) -> bool:
    return query.casefold().split() == restaurant_name.casefold().split()
