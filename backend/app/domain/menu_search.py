"""Matching a few search words against dish names and cuisines.

Restaurant names say nothing about the food ("Biryani Hub 70" is a healthy-food place), so a
restaurant's name only counts when the whole name is given.
"""

import re
from collections.abc import Iterable
from difflib import get_close_matches

from app.domain.dish_names import CUISINES, DISH_NAMES, SAME_WORD

# Words that carry no information about the dish.
FILLER = frozenset(
    "a an and any dish dishes food for in me meal meals of or please restaurant restaurants "
    "some something the with".split()
)
SIZE = re.compile(r" \((Regular|Large|Combo|Special)\)$")
# High enough that "panner" finds "paneer", and "kadhi" does not find "kathi".
SPELLING_CUTOFF = 0.82
# One letter changes a short word into another one: the "ice" of ice cream is not "rice".
SHORTEST_CORRECTED = 4
# In a long word two slips are still a typing mistake. In a short one they make another word.
LONG_WORD, MAX_SLIPS = 8, 2
SHORTEST_PART = 3


def base_name(dish_name: str) -> str:
    """The dish without its size: "Dal Makhani (Large)" becomes "Dal Makhani"."""
    return SIZE.sub("", dish_name)


def _singular(word: str) -> str:
    return word.removesuffix("s") if len(word) > 3 and not word.endswith("ss") else word


def words(text: str) -> frozenset[str]:
    found = set()
    for word in re.findall(r"\w+", text.casefold()):
        if word in FILLER or word.isdigit():
            continue
        word = _singular(word)
        found.add(SAME_WORD.get(word, word))
    return frozenset(found)


ALL_WORDS = frozenset().union(*(words(name) for name in (*DISH_NAMES, *CUISINES)))


def slips(typed: str, meant: str) -> int:
    """The edit distance: letters added, left out, changed, or swapped with their neighbour."""
    before: list[int] = []
    row = list(range(len(meant) + 1))
    for i, letter in enumerate(typed, 1):
        above, row = row, [i]
        for j, other in enumerate(meant, 1):
            best = min(above[j] + 1, row[j - 1] + 1, above[j - 1] + (letter != other))
            if i > 1 and j > 1 and letter == meant[j - 2] and typed[i - 2] == other:
                best = min(best, before[j - 2] + 1)
            row.append(best)
        before = above
    return row[-1]


def _closest(word: str, known: list[str]) -> str | None:
    """One word that we have for one that we do not have, or None."""
    if len(word) < SHORTEST_CORRECTED:
        return None
    if close := get_close_matches(word, known, 1, SPELLING_CUTOFF):
        return close[0]
    for other in known:
        is_swapped = sorted(word) == sorted(other) and slips(word, other) == 1
        is_long = min(len(word), len(other)) >= LONG_WORD and word[0] == other[0]
        if is_swapped or (is_long and slips(word, other) <= MAX_SLIPS):
            return other
    return None


def _meant(word: str, known: list[str]) -> list[str]:
    """The word itself, a very similar one that we have, or the two words in it: "masaledosa"."""
    if word in known:
        return [word]
    cuts = range(SHORTEST_PART, len(word) - SHORTEST_PART + 1)
    halves = [[SAME_WORD.get(part, part) for part in (word[:cut], word[cut:])] for cut in cuts]
    # "dalmakhani" is also very similar to "makhani", so two right words come first.
    for parts in halves:
        if all(part in known for part in parts):
            return parts
    if close := _closest(word, known):
        return [close]
    for parts in halves:
        found = [part if part in known else _closest(part, known) for part in parts]
        if found[0] and found[1]:
            return [found[0], found[1]]
    return [word]


def correct_spelling(query: Iterable[str], menu_words: Iterable[str] = ()) -> frozenset[str]:
    """Replace a word that no menu has with the word or the two words that were meant."""
    known = sorted(ALL_WORDS.union(menu_words))
    return frozenset(meant for word in query for meant in _meant(word, known))


def in_our_spelling(text: str) -> str:
    """ "chicken biriyani" as "chicken biryani", for a sentence. The rest stays as it was typed."""
    spelled = []
    for typed in text.split():
        known, as_typed = sorted(ALL_WORDS), re.findall(r"\w+", typed.casefold())
        meant = [ours for word in words(typed) for ours in _meant(word, known)]
        is_same = {_singular(word) for word in as_typed} >= set(meant)
        spelled.append(typed if is_same else " ".join(meant))
    return " ".join(spelled)


def dish_in(message: str) -> str | None:
    """The dish of our menus that a message names in full, whatever its spelling."""
    said = correct_spelling(words(message))
    named = [name for name in DISH_NAMES if words(name) <= said]
    # "Mysore masala dosa" is more than a masala dosa.
    return max(named, key=lambda name: len(words(name)), default=None)


def same_name(query: str, restaurant_name: str) -> bool:
    return query.casefold().split() == restaurant_name.casefold().split()
