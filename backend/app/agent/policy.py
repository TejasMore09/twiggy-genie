"""Decides whether Genie asks, offers something else, or acts. See DESIGN.md section 9.2.

A wrong preview costs the user one sentence, and nothing has been ordered. So Genie acts when
there is anything to choose by, and asks only when a guess would be arbitrary. No model takes
part: the same intent and the same menu always lead to the same decision, and the texts here
contain only facts from the menu.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.agent.intent import Action, Edit, Line, Situation, TurnIntent
from app.agent.lookup import (
    Findings,
    Option,
    Problem,
    ShopTools,
    look_up,
    suited,
    varied,
)
from app.domain.menu_search import base_name, correct_spelling, dish_in, in_our_spelling, words


class Kind(StrEnum):
    ASK = "ask"
    OFFER = "offer"
    ACT = "act"


class Rule(StrEnum):
    """The numbers of the table in DESIGN.md. The chat shows them, and the evals read them."""

    NOTHING_TO_EDIT = "P1"
    WHICH_LINE = "P2"
    UNKNOWN_RESTAURANT = "P3"
    OTHER_RESTAURANT = "P4"
    TOO_VAGUE = "P5"
    NOT_SAFE = "P6"
    NOT_AVAILABLE = "P7"
    ACT = "P8"
    # Not in the table: a model said "not available", and the search found it.
    IS_AVAILABLE = "P9"


@dataclass(frozen=True)
class Decision:
    kind: Kind
    rule: Rule
    # One line for the trace.
    reason: str
    # What Genie says, for a question or an offer.
    text: str = ""
    # For an order: what to choose from, best first. Otherwise the dishes that `text` names.
    options: Sequence[Option] = ()
    # For an edit: the dish that changes.
    target: Line | None = None
    # What Genie has to say about its guess.
    assumption: str = ""


async def consider(shop: ShopTools, intent: TurnIntent, situation: Situation) -> Decision:
    """The decision for a message that wants food or changes the cart."""
    if intent.action is Action.EDIT:
        if situation.cart or situation.shown or not (intent.dish or intent.target):
            return decide_edit(intent, situation)
        # "Make it two dosas" with nothing there is simply an order.
        intent = intent.model_copy(
            update={"action": Action.ORDER, "dish": intent.dish or intent.target}
        )
    findings = await look_up(shop, intent, situation)
    if findings.problem is Problem.MISSING and (named := _misread(intent, situation.message)):
        meant = intent.model_copy(update={"dish": named, "cuisine": None})
        found = await look_up(shop, meant, situation)
        if found.options or found.problem is not Problem.MISSING:
            intent, findings = meant, found
    assumption = ""
    if findings.problem is Problem.UNKNOWN_RESTAURANT and situation.already_asked:
        assumption = f"There is no {intent.restaurant} in {situation.city}, so I looked elsewhere."
        intent = intent.model_copy(update={"restaurant": None})
        findings = await look_up(shop, intent, situation)
    return decide_order(intent, situation, findings, assumption)


def _misread(intent: TurnIntent, message: str) -> str | None:
    """The dish that the user named, if the model wrote down one that nobody mentioned."""
    named, said = dish_in(message), correct_spelling(words(message))
    is_invented = bool(intent.dish) and not correct_spelling(words(intent.dish or "")) <= said
    return named if is_invented else None


def decide_edit(intent: TurnIntent, situation: Situation) -> Decision:
    lines = situation.cart
    if not lines and intent.edit is not Edit.REMOVE:
        lines = situation.shown
    if not lines:
        quantity = intent.quantity
        text = (
            f"{COUNT.get(quantity, str(quantity))} of what?"
            if quantity
            else "Your cart is empty. What would you like to order?"
        )
        return Decision(Kind.ASK, Rule.NOTHING_TO_EDIT, "There is nothing to change yet.", text)

    matching = matching_lines(intent.target, lines)
    if len(matching) == 1:
        [target] = matching
        return Decision(Kind.ACT, Rule.ACT, f"Changes {target.name}.", target=target)
    if situation.already_asked:
        target = (matching or list(lines))[-1]
        return Decision(
            Kind.ACT,
            Rule.ACT,
            f"Still unclear after one question, so {target.name}.",
            target=target,
            assumption=f"I took it to mean {target.name}.",
        )
    names = _either([line.name for line in matching or lines])
    if matching:
        text, reason = f"Which one do you mean: {names}?", "Several dishes could be meant."
    else:
        text = f"I don't see {intent.target} here. Do you mean {names}?"
        reason = "No dish matches."
    return Decision(Kind.ASK, Rule.WHICH_LINE, reason, text)


def matching_lines(target: str | None, lines: Sequence[Line]) -> list[Line]:
    if not target:
        return list(lines)
    if (place := PLACES.get(" ".join(words(target) - {"one"}))) is not None:
        # "The second one". Beyond the end of the list, nothing matches.
        return list(lines[place:][:1])
    names = {line.dish_id: words(line.name) for line in lines}
    wanted = correct_spelling(words(target), frozenset().union(*names.values()))
    exact = [line for line in lines if words(base_name(line.name)) == wanted]
    return exact or [line for line in lines if wanted and wanted <= names[line.dish_id]]


def decide_order(
    intent: TurnIntent, situation: Situation, findings: Findings, assumption: str = ""
) -> Decision:
    """The rules in the order of the table. `findings` say what the menu has."""
    if findings.problem is Problem.UNKNOWN_RESTAURANT:
        text = f"I can't find {intent.restaurant} in {situation.city}. "
        text += (
            f"Do you mean {_either(findings.similar_names)}?"
            if findings.similar_names
            else "What would you like to eat instead?"
        )
        reason = "No restaurant in this city has exactly this name."
        return Decision(Kind.ASK, Rule.UNKNOWN_RESTAURANT, reason, text)

    options, current = findings.options, situation.cart_restaurant
    if (
        intent.has_signal
        and options
        and current
        and situation.cart
        and not situation.may_replace_cart
        and current[0] not in {option.restaurant_id for option in options}
    ):
        text = (
            f"Your cart has dishes from {current[1]}, and {options[0].dish} would come from "
            f"{options[0].restaurant}. Shall I start a new cart?"
        )
        reason = "A cart holds dishes of one restaurant."
        return Decision(Kind.ASK, Rule.OTHER_RESTAURANT, reason, text, options)

    if not intent.has_signal and not situation.already_asked:
        ideas = varied(suited(options, intent))
        text = "What are you in the mood for?" if ideas else "What would you like to eat?"
        return Decision(Kind.ASK, Rule.TOO_VAGUE, "Nothing to choose by.", text, ideas)

    if options:
        if not intent.has_signal:
            assumption = assumption or "You left the choice to me."
        reason = f"{len(options)} dishes fit."
        return Decision(Kind.ACT, Rule.ACT, reason, options=options, assumption=assumption)
    return _offer(intent, situation, findings)


def _offer(intent: TurnIntent, situation: Situation, findings: Findings) -> Decision:
    wanted, city = _wish(intent), situation.city
    rule = Rule.NOT_AVAILABLE
    match findings.problem:
        case Problem.BLOCKED | Problem.LIMITS | Problem.MISSING if not findings.complete:
            # Something may be among the results that the search left out.
            text = f"I haven't found {wanted or 'a dish'} that fits among the closest matches in "
            text += f"{city}. A dish or a cuisine would help me look further."
            reason = "The search was cut off, so this is not a 'there is none'."
        case Problem.BLOCKED:
            rule = Rule.NOT_SAFE
            why = " ".join(to_you(reason) for reason in findings.reasons)
            text, reason = (
                f"I can't order {wanted or 'that'} for you. {why}",
                "Blocked by the food rules.",
            )
        case Problem.CLOSED:
            text = f"{intent.restaurant} is not open right now."
            reason = "The restaurant is closed."
        case Problem.LIMITS:
            text = f"I couldn't find anything in {city} that fits all of that."
            if intent.names_food:
                text = f"There is {wanted} in {city}, but not within your limits."
            reason = "Dishes exist, but not within the limits."
        case _:
            place = f"at {intent.restaurant}" if intent.restaurant else f"in {city}"
            text = f"There is no {wanted or 'dish like that'} available {place} right now."
            reason = "Nothing on the menus matches."
    if findings.alternatives:
        if findings.beyond_limits:
            text += " Nothing else is within your limits either."
        # Several are shown on a card, so the text does not repeat them.
        one, *others = findings.alternatives
        text += " How about one of these?" if others else f" How about {one}?"
    return Decision(Kind.OFFER, rule, reason, text, findings.alternatives)


def _wish(intent: TurnIntent) -> str:
    """ "chinese" alone is no noun, and "dessert" is."""
    cuisine = intent.cuisine or ""
    if words(cuisine) and words(cuisine) <= ADJECTIVES:
        cuisine = f"{cuisine.title()} food"
    return in_our_spelling(intent.dish or cuisine)


ADJECTIVES = words("chinese indian north south healthy italian thai mexican punjabi")
PLACES = {"first": 0, "second": 1, "third": 2, "last": -1}
COUNT: dict[int | None, str] = {1: "One", 2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}


def _either(names: Sequence[str]) -> str:
    """ "a", "a or b", "a, b or c"."""
    *first, last = names
    return f"{', '.join(first)} or {last}" if first else last


def to_you(reason: str) -> str:
    """The tools write their reasons for an assistant. Genie says them to the user."""
    for theirs, ours in (("the user is", "you are"), ("the user's", "your")):
        reason = reason.replace(theirs, ours)
    return reason
