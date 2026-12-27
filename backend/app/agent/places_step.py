"""Answers "which other restaurants are open?" from the database. No model takes part, because one
named five places as if they were all, and among them the one the user had just ordered from."""

from app.agent import texts
from app.agent.approval import plain
from app.agent.turn import Run, Turn
from app.domain.dish_names import CUISINES
from app.domain.menu_search import correct_spelling, words
from app.services.errors import ServiceError

PLACES_SHOWN = 5

_OPEN = frozenset("open opened khula khule khuli available".split())
_PLACES = frozenset("restaurants places hotels outlets".split())
_PLACE = frozenset("restaurant place hotel outlet jagah".split())
_WHICH = frozenset("which what any kaun kaunse kaunsa kaunsi konse konsa".split())
_OTHER = frozenset(
    "other others another else more aur dusra dusre dusri alag baaki elsewhere".split()
)
# These change nothing about what is meant.
_REST = frozenset(
    "is are there the a all of list show me tell give see right now currently today abhi still "
    "near nearby me my i can we you do have food khana here in around please pls bhai yaar ji ok "
    "okay and also so hai hain kya se mein ke ko batao dikhao".split()
)


def _said(message: str) -> set[str]:
    return set(plain(message).replace("?", " ").split())


def asks_for_other_places(message: str) -> bool:
    said = _said(message)
    return bool(said & _OTHER and said & (_PLACES | _PLACE))


def open_places_wish(message: str, city: str) -> str | None:
    """The cuisine that is asked for, "" for all of them, and None if the message is about
    something else. "Is this restaurant open?" and "which place has the best dosa?" are."""
    said = _said(message) - {city.casefold()}
    asks_for_places = said & _PLACES or (said & _PLACE and said & (_WHICH | _OTHER))
    if not said & _OPEN or not (asks_for_places or "else" in said):
        return None
    left = said - _OPEN - _PLACES - _PLACE - _WHICH - _OTHER - _REST
    if not left:
        return ""
    wanted = correct_spelling(words(" ".join(left)))
    return next((name for name in CUISINES if wanted and wanted == words(name)), None)


async def places_to_skip(state: Turn, runtime: Run) -> set[str]:
    """The restaurant in the cart, and the one of the order that was placed in this chat."""
    skipped = set()
    if place := state["cart"]["restaurant"]:
        skipped.add(place["id"])
    if state["chat"].placed:
        try:
            order = await runtime.context.shop.call("track_order")
            skipped.add(order["restaurant"]["id"])
        except ServiceError:
            # Without an order there is nothing to leave out.
            pass
    return skipped


async def open_places(state: Turn, runtime: Run, cuisine: str) -> Turn:
    is_other = bool(_said(state["message"]) & _OTHER)
    situation = state["situation"]
    skipped = await places_to_skip(state, runtime) if is_other else set()
    found = await runtime.context.shop.browse(
        cuisine=cuisine or None,
        # Every restaurant that has egg dishes has vegetarian ones as well.
        veg_only=situation.diet is not None,
        jain_only=situation.diet == "jain",
        exclude_allergens=list(situation.avoid),
        sort="rating",
    )
    places = [(row.name, row.cuisine) for row in found.restaurants if row.id not in skipped]
    text = texts.open_places(
        places[:PLACES_SHOWN], len(places), state["city"], cuisine, is_other=is_other
    )
    return {"next": "respond", "text": text}
