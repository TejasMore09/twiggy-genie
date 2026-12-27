"""Only a search may say that something is not there.

A model once wrote that there is no "masaledosa", although fifteen masala dosas were on sale. So
when an answer in `chat` says that food is not available, code looks for it, and the user reads
what the menus say. If they have it, Genie shows it.
"""

import re

from app.agent.intent import Action, Situation, TurnIntent
from app.agent.lookup import Findings, ShopTools, different_dishes, look_up, suited
from app.agent.policy import Decision, Kind, Rule, decide_order
from app.domain.menu_search import ALL_WORDS, correct_spelling, dish_in, in_our_spelling, words
from app.domain.profile_words import parse_allergens
from app.domain.roman import romanize

_X = r"([\w'-]+(?: [\w'-]+){0,7}?)"
_NOW = r"(?:(?:currently|actually|really|right now|now|abhi|filhal|yahan|wahan|bhi|to) )*"
_THERE = r"(?:available|found|listed|offered|served|sold|open|on (?:the|any|our|their|its) menus?)"
_NOT = r"(?:n[']t| not)"
_DENIALS = [
    re.compile(pattern, re.IGNORECASE)
    for pattern in (
        rf"\bno {_X} (?:(?:is|are|was|were) )?{_NOW}{_THERE}\b",
        rf"\bthere(?: is|[']s| are| was| were) (?:currently )?(?:no|not any) {_X}(?=$|[^\w' -]|"
        r" (?:in|at|on|near|right|that|which|for|with|available)\b)",
        rf"\bthere (?:is|are){_NOT} (?:currently )?any {_X}(?=$|[^\w' -]|"
        r" (?:in|at|on|near|right|that|which|for|with|available)\b)",
        rf"\b{_X} (?:is|are|was|were){_NOT} {_NOW}{_THERE}\b",
        rf"\b{_X} (?:is|are) {_NOW}(?:unavailable|sold out|out of stock)\b",
        r"\b(?:could|can|did|do|was|am)(?:n[']t| ?not|[']t)(?: able to)? (?:find|locate|see) "
        rf"(?:any |a |an )?{_X}(?=$|[^\w' -]| (?:in|at|on|near|right|that|which|for|with)\b)",
        rf"\b{_X} {_NOW}(?:available|mil\w*|maujood) nahi\b",
        rf"\b{_X} {_NOW}nahi (?:mil\w*|available|maujood)\b",
        rf"\bkoi {_X} nahi hai\b",
        rf"\b(nothing|none) (?:(?:is|was|else|of \w+) )*{_NOW}(?:{_THERE}|match\w*)\b",
    )
]
# "It does not have peanuts" is about what is in a dish. "We don't have biryani" is a denial.
_HAS_NONE = re.compile(
    rf"\b(?:do|does){_NOT} (?:have|offer|serve|sell|carry) (?:any |a |an )?{_X}"
    r"(?=$|[^\w' -]| (?:in|at|on|near|right|that|which|for|with|available)\b)",
    re.IGNORECASE,
)
_OTHER_TOPICS = words(
    "offer discount coupon deal charge fee allergen allergy ingredient information info detail way "
    "need problem issue order refund payment cash card upi address profile account delivery limit "
    "access data tracking status label onion garlic"
)
# These say that nothing at all is there.
_ANY_FOOD = frozenset(
    "nothing none anything restaurant restaurants place places dish dishes food option options "
    "item items match matches cuisine cuisines result results outlets khana jagah".split()
)


# "There is no dairy in it" is about a dish that is there.
_IN_A_DISH = re.compile(r"\s*in (?:it|this|that|these|them|the dish|your)\b", re.IGNORECASE)
# "No place near you serves dosa", "none of them have dosa".
_NOBODY = re.compile(
    r"\b(?:none of|no (?:other )?(?:open )?(?:restaurants?|places?))\b[\w' ]{0,40}? "
    rf"(?:open|(?:has|have|serves?|offers?|sells?) (?:any |a )?{_X})"
    r"(?=$|[^\w' -]| (?:in|at|right|now)\b)",
    re.IGNORECASE,
)
_IS_NOT = re.compile(rf"(?:^|[.!?,] |\bmein |\bpar ){_X} nahi hai\b", re.IGNORECASE)


def denied_food(text: str) -> str | None:
    """What this answer says is not available, in the words of the answer. None if it says no
    such thing."""
    said = romanize(text).replace("\u2019", "'")
    for pattern in _DENIALS:
        for match in pattern.finditer(said):
            is_other = words(match[1]) & _OTHER_TOPICS or _IN_A_DISH.match(said, match.end())
            if not is_other:
                return match[1].strip()
    if nobody := _NOBODY.search(said):
        return (nobody[1] or "restaurants").strip()
    for match in _HAS_NONE.finditer(said):
        if correct_spelling(words(match[1])) & ALL_WORDS and not _is_ingredient(match[1]):
            return match[1].strip()
    for match in _IS_NOT.finditer(said):
        name = re.sub(r"^.* (?:mein|par) ", "", match[1]).strip()
        # "Masala dosa spicy nahi hai" says what it is like, and not that there is none.
        if correct_spelling(words(name)) <= ALL_WORDS and not _is_ingredient(name):
            return name
    return None


def _is_ingredient(name: str) -> bool:
    known, others = parse_allergens([name])
    return bool(known) and not others


def _wish(denied: str, intent: TurnIntent, message: str) -> TurnIntent | None:
    """What to search for. The words of the user come before those of a model."""
    wish = intent.model_copy(update={"action": Action.ORDER, "edit": None, "target": None})
    if dish := dish_in(message):
        return wish.model_copy(update={"dish": dish, "cuisine": None})
    if intent.names_food:
        return wish
    asked, meant = correct_spelling(words(message)), correct_spelling(words(denied))
    if dish := dish_in(denied):
        return wish.model_copy(update={"dish": dish})
    if meant and meant <= asked and not set(denied.casefold().split()) & _ANY_FOOD:
        return wish.model_copy(update={"dish": in_our_spelling(denied)})
    said = set(re.findall(r"\w+", denied.casefold()))
    return wish if said & _ANY_FOOD else None


async def what_the_menus_say(
    shop: ShopTools, denied: str, intent: TurnIntent, situation: Situation
) -> tuple[Decision, TurnIntent] | None:
    """None if the answer was not about food that anybody could search for."""
    wish = _wish(denied, intent, situation.message)
    if wish is None:
        return None
    findings = await look_up(shop, wish, situation)
    if findings.options:
        return _it_is_there(wish, situation, findings), wish
    # Zero results, after the spelling was corrected. Only now is it true.
    return decide_order(wish, situation, findings), wish


def _it_is_there(wish: TurnIntent, situation: Situation, findings: Findings) -> Decision:
    choices = different_dishes(suited(findings.options, wish))
    name = in_our_spelling(wish.dish or "") or "food"
    where = f"at {wish.restaurant}" if wish.restaurant else f"in {situation.city}"
    one, *others = choices
    text = f"There is {name} {where} right now. "
    text += "How about one of these?" if others else f"How about {one}?"
    reason = f"{len(findings.options)} dishes fit, whatever the model said."
    return Decision(Kind.OFFER, Rule.IS_AVAILABLE, reason, text, choices)
