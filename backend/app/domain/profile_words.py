"""Turn the words people use for diets, cities and allergens into Twiggy's own words.

An unknown diet or city is an error, because guessing one would be unsafe or useless. An
unknown allergen is kept: we cannot check it, so the user must be told that at checkout.
"""

import re
from collections.abc import Iterable
from enum import StrEnum

from app.domain.hindi import one_spelling
from app.domain.vocabulary import Allergen, City, Diet

DIETS = {
    "vegetarian": Diet.VEG,
    "pure veg": Diet.VEG,
    "egg": Diet.EGGETARIAN,
    "ovo vegetarian": Diet.EGGETARIAN,
    "non veg": Diet.NONVEG,
    "non vegetarian": Diet.NONVEG,
    "nonvegetarian": Diet.NONVEG,
}

CITIES = {
    "bangalore": City.BENGALURU,
    "bombay": City.MUMBAI,
    "madras": City.CHENNAI,
    "new delhi": City.DELHI,
    "poona": City.PUNE,
}

# English and Hindi words that mean each allergen, in the spelling of `one_spelling`. "Nuts" is
# ambiguous, so it is listed under both kinds.
ALLERGEN_WORDS = {
    Allergen.DAIRY: "milk lactose cheese butter ghee paneer curd doodh dahi makhan malai".split(),
    Allergen.EGG: ["eggs", "anda", "ande"],
    Allergen.FISH: ["seafood", "machli"],
    Allergen.GLUTEN: ["wheat", "gehun", "maida"],
    Allergen.PEANUT: [
        "peanuts",
        "groundnut",
        "groundnuts",
        "nut",
        "nuts",
        "mungfali",
    ],
    Allergen.SHELLFISH: [
        "shell fish",
        "prawn",
        "prawns",
        "shrimp",
        "shrimps",
        "crab",
        "lobster",
        "seafood",
        "jhinga",
    ],
    Allergen.SOY: ["soya", "soybean", "soybeans"],
    Allergen.TREE_NUT: [
        "tree nuts",
        "treenut",
        "treenuts",
        "almond",
        "almonds",
        "cashew",
        "cashews",
        "hazelnut",
        "hazelnuts",
        "pistachio",
        "pistachios",
        "walnut",
        "walnuts",
        "badam",
        "kaju",
        "akhrot",
        "pista",
        "nut",
        "nuts",
    ],
}
NO_ALLERGIES = {"", "none", "no", "nil", "na"}


def _plain(word: str) -> str:
    """ " Tree_Nuts " and "tree-nuts" both become "tree nuts"."""
    return re.sub(r"[\s_-]+", " ", word).strip().lower()


def _parse[Word: StrEnum](text: str, words: type[Word], aliases: dict[str, Word]) -> Word:
    plain = _plain(text)
    for word in words:
        if plain == _plain(word):
            return word
    if plain in aliases:
        return aliases[plain]
    raise ValueError(f"Unknown {words.__name__.lower()}. Use one of: {', '.join(words)}")


def parse_diet(text: str) -> Diet:
    return _parse(text, Diet, DIETS)


def parse_city(text: str) -> City:
    return _parse(text, City, CITIES)


def parse_phone(text: str) -> str | None:
    """An Indian mobile number as +91 and ten digits. Empty means no number."""
    plain = re.sub(r"[\s()-]", "", text)
    if not plain:
        return None
    match = re.fullmatch(r"(?:\+?91|0)?([6-9][0-9]{9})", plain)
    if match is None:
        raise ValueError("Enter an Indian mobile number with 10 digits")
    return f"+91{match[1]}"


def parse_allergens(texts: Iterable[str]) -> tuple[list[Allergen], list[str]]:
    """Split into the allergens we can check and the ones we cannot."""
    known: set[Allergen] = set()
    unverified: set[str] = set()
    for text in texts:
        plain = _plain(one_spelling(text))
        matches = {a for a in Allergen if plain == _plain(a) or plain in ALLERGEN_WORDS[a]}
        if matches:
            known |= matches
        elif plain not in NO_ALLERGIES:
            unverified.add(plain)
    return sorted(known), sorted(unverified)
