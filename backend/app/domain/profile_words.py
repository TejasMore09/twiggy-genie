"""Turn the words people use for diets, cities and allergens into Twiggy's own words.

An unknown diet or city is an error, because guessing one would be unsafe or useless. An
unknown allergen is kept: we cannot check it, so the user must be told that at checkout.
"""

import re
from collections.abc import Iterable
from difflib import get_close_matches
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

# What people call each allergen, in English and Hindi, in the spelling of `one_spelling`. These
# are also found inside longer words, such as "cashewnut" and "milkshake", and in the plural.
# "Nut" alone can mean both kinds, so it is listed twice. When in doubt, more is blocked.
ALLERGEN_WORDS = {
    Allergen.DAIRY: "milk lactose cheese butter ghee paneer panner curd yogurt yoghurt cream whey "
    "casein khoya mawa diary doodh dahi makhan malai lassi chaas chaach rabri kulfi".split(),
    Allergen.EGG: ["egg", "anda", "ande", "omelette"],
    Allergen.FISH: [
        "fish",
        "machli",
        "macchi",
        "machhi",
        "tuna",
        "salmon",
        "seafood",
        "sea food",
    ],
    Allergen.GLUTEN: "wheat maida gehun atta aata ata semolina sooji suji rava barley rye".split(),
    Allergen.PEANUT: [
        "peanut butter",
        "peanutbutter",
        "peanut",
        "pea nut",
        "groundnut",
        "ground nut",
        "mungfali",
        "mungphalli",
        "moong phali",
        "mung phali",
        "singdana",
        "shengdana",
        "nut",
    ],
    Allergen.SHELLFISH: [
        "shellfish",
        "shell fish",
        "prawn",
        "shrimp",
        "crab",
        "lobster",
        "crustacean",
        "jhinga",
        "jhinge",
        "zinga",
        "chingri",
        "kolambi",
        "kekda",
        "seafood",
        "sea food",
    ],
    Allergen.SOY: ["soy", "soya", "tofu", "edamame"],
    Allergen.TREE_NUT: [
        "tree nut",
        "treenut",
        "dry fruit",
        "almond",
        "cashew",
        "hazelnut",
        "pistachio",
        "pista",
        "walnut",
        "pecan",
        "macadamia",
        "pine nut",
        "brazil nut",
        "badam",
        "kaju",
        "akhrot",
        "nut",
    ],
}
# These hold the name of an allergen and are something else. The menu data does not track them.
OTHER_FOODS = (
    "eggplant|egg plant|veggie|buckwheat|coconut|nutmeg|butternut|doughnut|donut|minute|nutrition"
)
# Short enough to be a part of any other word, such as the "atta" in "wattage".
_WHOLE_WORDS = {
    "atta",
    "aata",
    "ata",
    "rava",
    "suji",
    "mawa",
    "chaas",
    "rye",
    "ande",
    "anda",
    "pista",
    "crab",
    "cream",
    "khoya",
}
# Around the name of an allergen these say nothing about which one it is.
_NOISE = frozenset(
    "a all allergen allergens allergic allergies allergy am and any anything avoid bad bina "
    "containing contains do eat flour food foods free from hai have hoon i im in intolerance "
    "intolerant is it item items ka ke ki known kind kinds ko life mein mild mujhe my nahi no "
    "not of or other please product products sauce se sensitive sensitivity severe the to type "
    "types very with without aur ya bhi cannot cant threatening boiled cow fresh raw roasted "
    "salted none nil na nothing".split()
)
_NOTHING = frozenset("none no nil na nothing nahi".split())
# How alike two words are if one is a typing mistake of the other, such as "penut".
_TYPO = 0.85
_SHORTEST_TYPO = 5


def _spelled_like(name: str) -> str:
    """The pattern of one name. After a kind of nut, "nut" does not mean the other kinds."""
    is_kind_of_nut = name in ALLERGEN_WORDS[Allergen.TREE_NUT] and name != "nut"
    pattern = re.escape(name) + (r"(?:s? ?nuts?)?" if is_kind_of_nut else "") + r"(?:e?s\b)?"
    return rf"\b{pattern}\b" if name in _WHOLE_WORDS else pattern


_NAMES = sorted(
    {name for names in ALLERGEN_WORDS.values() for name in names}
    | {allergen.replace("_", " ") for allergen in ALLERGEN_WORDS},
    key=len,
    reverse=True,
)
# The longest name first, so that "peanut butter" is no butter and "shellfish" is no fish.
_NAMED = re.compile(
    rf"\b(?P<other>(?:{OTHER_FOODS})s?)\b|" + "|".join(f"({_spelled_like(n)})" for n in _NAMES)
)
# For the rules that look for "no milk" in a message.
ANY_ALLERGEN = "|".join(_spelled_like(name) for name in _NAMES)


def _meaning(name: str) -> set[Allergen]:
    return {a for a, names in ALLERGEN_WORDS.items() if name in names or name == _plain(a)}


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


def _allergens_in(text: str) -> tuple[set[Allergen], list[str]]:
    """The allergens that one entry names, and its words that we do not know."""
    # The vowel signs of Hindi are no letters for `\w`, but they belong to the word.
    plain = _plain(re.sub(r"[^\w\s\u0900-\u0963-]", " ", one_spelling(text)))
    known: set[Allergen] = set()
    is_known = [False] * len(plain)
    for match in _NAMED.finditer(plain):
        if match["other"]:
            continue
        # The first group is `other`, so the names begin at the second.
        known |= _meaning(_NAMES[(match.lastindex or 0) - 2])
        is_known[match.start() : match.end()] = [True] * len(match[0])
    unknown = []
    for word in re.finditer(r"\S+", plain):
        if any(is_known[word.start() : word.end()]) or word[0] in _NOISE:
            continue
        close = get_close_matches(word[0], _NAMES, 1, _TYPO)
        if close and len(word[0]) >= _SHORTEST_TYPO and not _NAMED.fullmatch(word[0]):
            known |= _meaning(close[0])
        else:
            unknown.append(word[0])
    return known, unknown


def parse_allergens(texts: Iterable[str]) -> tuple[list[Allergen], list[str]]:
    """Split into the allergens we can check and the ones we cannot.

    People write "peanut allergy", "Ground nuts" or "lactose intolerant", so an allergen is found
    anywhere in the text. What is left over is kept in the words of the user, because the warning
    at checkout has to name it. Nothing is ever dropped without a word."""
    known: set[Allergen] = set()
    unverified: dict[str, str] = {}
    for text in texts:
        found, unknown = _allergens_in(text)
        known |= found
        typed = " ".join(text.replace("_", " ").split())
        if found and unknown:
            typed = " ".join(unknown)
        elif found or not typed.strip("- "):
            continue
        elif not unknown and _NOTHING & set(_plain(one_spelling(text)).split()):
            # "None" or "no allergies".
            continue
        unverified.setdefault(typed.casefold(), typed)
    return sorted(known), sorted(unverified.values(), key=str.casefold)
