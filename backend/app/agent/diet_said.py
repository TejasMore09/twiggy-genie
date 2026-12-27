"""A diet that the user states in the chat: "I'm jain today", "no onion no garlic please".

It counts until the conversation ends, and it can only make the saved diet stricter. What a model
reports is used as well, but a clear statement must not depend on a model noticing it.
"""

import re
from collections.abc import Mapping
from typing import Any

from app.agent.intent import Action, DietName, TurnIntent
from app.domain.hindi import one_spelling
from app.domain.menu_search import words
from app.domain.roman import romanize

# The strictest one last. "Nonveg" is no restriction, so it is not on the list.
_STRICTNESS: tuple[DietName, ...] = ("eggetarian", "veg", "jain")
_KINDS: dict[DietName, tuple[str, ...]] = {
    "eggetarian": ("veg", "egg"),
    "veg": ("veg",),
    "jain": ("veg",),
}


def strictest(*diets: DietName | None) -> DietName | None:
    return max((diet for diet in diets if diet), key=_STRICTNESS.index, default=None)


def suits(dish: Mapping[str, Any], diet: DietName | None) -> bool:
    """May somebody with this diet have the dish? A dish without the facts is refused."""
    if diet is None:
        return True
    return dish["veg_type"] in _KINDS[diet] and (diet != "jain" or bool(dish["jain_friendly"]))


_JAIN = r"(?:jain|jains|jainism)"
_VEG = r"(?:veg|veggie|vegetarian|shakahari|shaakaahaaree|shaakaahari)"
_NO = r"(?:no|not|non|without|avoid|skip|bina|nahi|mat|never|dont|free)"
_WHO = (
    r"(?:i|im|am|we|were|my|our|us|me|main|hum|mera|meri|mere|hoon|hu|hun|she|he|they|everyone|"
    r"everybody|friend|family|wife|husband|mother|mom|father|dad|sister|brother|guests?)"
)
_QUESTION = re.compile(
    r"^(?:is|are|does|do|which|what|whats|how|why|can|kya|tell)\b|\?|\bkya$|\bkya hot[ai]\b"
)
_MAKE_IT_JAIN = re.compile(r"\b(?:make|keep|want|need|have) (?:it|this|that|everything|all)\b")
_ALLIUMS = (
    re.compile(r"\bonions?\b|\bp[iy]+a+z\b|\bkanda\b"),
    re.compile(r"\bgarlic\b|\bl[ae]h?a?su+n\b"),
)
# "I'm veg today" is about the person, and "I'm craving veg biryani" is about a dish.
_AFTER_VEG = (
    r"(?= *(?:$|[?]|today|now|only|this|and|but|so|for|on|since|by|person|hoon|hu|aaj|please|too)\b"
    r"| *$)"
)
_IS_VEG = re.compile(
    rf"\b(?:am|im|are|were|is|main|hum|turned|going|eat|eating|khata|khati|khate)"
    rf"(?: (?!not\b|non\b)[a-z]+){{0,3}} (?<!non )(?<!not ){_VEG}{_AFTER_VEG}"
    # "Change my diet to vegetarian". Only the account page can save it, but the chat follows it.
    rf"|\b(?:diet|preference|profile)\b(?: (?!not\b|non\b)[a-z]+){{0,4}} (?<!non )(?<!not ){_VEG}\b"
    rf"|(?<!non )\b{_VEG} (?:hoon|hu|hun|hain?)\b"
    rf"|\b(?:pure|only|strictly|strict|sirf|everything|all|completely|fully)"
    rf"(?: (?!not\b|non\b)[a-z]+){{0,2}} (?<!non )(?<!not ){_VEG}\b"
)
_NO_NONVEG = re.compile(
    r"\b(?:no|without|avoid|bina|(?:dont|not|cant|cannot|never) (?:eat|have|want)) (?:any )?"
    r"non ?veg(?:etarian)?\b|\bnon ?veg (?:nahi|mat)\b"
)
_NO_MEAT = re.compile(
    r"\b(?:no|without|avoid|bina|(?:dont|not|cant|cannot|never) (?:eat|have|want)) (?:any )?"
    r"(?:chicken or |fish or )?meat\b|\bmeat (?:nahi|mat)\b"
)
_VEGAN = re.compile(r"\bvegan\b")


def _plainly(message: str) -> str:
    text = re.sub(r"['\u2019]", "", one_spelling(romanize(message)))
    return " ".join(re.sub(r"[^\w?]+", " ", text).replace("?", " ? ").split())


def is_onion_or_garlic(word: str) -> bool:
    return any(pattern.search(_plainly(word)) for pattern in _ALLIUMS)


def leaves_out_onion_and_garlic(message: str) -> bool:
    """The menus mark such dishes as Jain-friendly, and in no other way."""
    said = _plainly(message)
    names_both = all(pattern.search(said) for pattern in _ALLIUMS)
    return names_both and bool(re.search(rf"\b{_NO}\b", said))


def stated_in(message: str) -> DietName | None:
    """What the words of the message say about the eater, or about everything they want."""
    said = _plainly(message)
    is_question = bool(_QUESTION.search(said))
    is_personal = bool(re.search(rf"\b{_WHO}\b", said) or _MAKE_IT_JAIN.search(said))
    found: list[DietName] = []
    denies_jain = re.search(rf"\b(?:not|non)(?: a)? {_JAIN}\b|\b{_JAIN} nahi\b", said)
    if re.search(rf"\b{_JAIN}\b", said) and not denies_jain and (is_personal or not is_question):
        found.append("jain")
    if leaves_out_onion_and_garlic(message):
        found.append("jain")
    if _IS_VEG.search(said) or _NO_NONVEG.search(said):
        found.append("veg")
    if re.search(r"\beggetarian\b", said) and (is_personal or not is_question):
        found.append("eggetarian")
    if _VEGAN.search(said) and (is_personal or not is_question):
        found.append("veg")
    if _NO_MEAT.search(said):
        found.append("eggetarian")
    return strictest(*found)


def denies(message: str, diet: DietName) -> bool:
    """ "I'm not jain" can sound to a model like "jain"."""
    name = {"jain": _JAIN, "veg": _VEG, "eggetarian": "eggetarian"}[diet]
    said = _plainly(message)
    return bool(re.search(rf"\b(?:not|non)(?: a)? {name}\b|\b{name} nahi\b", said))


def _describes_the_dish(intent: TurnIntent, message: str) -> bool:
    """The "veg" of a veg biryani belongs to that dish. Somebody who orders one may order chicken
    next to it. Jain is never only a kind of dish."""
    named = words(f"{intent.dish or ''} {intent.cuisine or ''}")
    if intent.diet == "jain" or not named:
        return False
    after = re.findall(rf"\b{_VEG} (\w+)", _plainly(message))
    return any(words(word) & named for word in after) or "veg" in named


def diet_said(intent: TurnIntent, message: str) -> DietName | None:
    """The diet that counts from this message on. None if it states none."""
    reported = intent.diet
    if (
        reported is None
        or intent.action not in (Action.ORDER, Action.EDIT)
        or denies(message, reported)
        or _describes_the_dish(intent, message)
    ):
        # "Is this jain?" asks about a dish.
        reported = None
    return strictest(reported, stated_in(message))


def also_avoided(message: str) -> list[str]:
    """A vegan has no dairy either. The diets of Twiggy do not know that."""
    said = _plainly(message)
    is_personal = re.search(rf"\b{_WHO}\b", said) or not _QUESTION.search(said)
    return ["dairy"] if _VEGAN.search(said) and is_personal else []
