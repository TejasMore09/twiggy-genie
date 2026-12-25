"""Offers in the chat. "Use the offer" is understood by a list of words, never by a model, because
an offer changes what the user pays. See DESIGN.md section 16.2."""

import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from app.agent import texts
from app.agent.approval import plain
from app.agent.turn import Run, Turn

NO_OFFER = "none"
PLACES_SHOWN = 3

OFFER = frozenset("offer offers discount discounts coupon coupons promo code".split())
CODE = re.compile(r"twiggy\d{3}")
DROP = frozenset("remove drop without cancel skip no not dont hatao hata nahi".split())
ASK = frozenset(
    "any is are there have got what whats which how koi kya konsa kaunsa about ?".split()
)
USE = frozenset("use apply take add get give want try lagao laga lagana lagado".split())
# These change nothing about what is meant.
OTHER = frozenset(
    "the this that a an it my me i you we can could will do to for on of with here now please pls "
    "yes yeah ok okay sure haan ji hai theek thik and also then kar karo karna do de dedo dijiye "
    "bhai yaar order cart off running today available milega".split()
)


class Wish(StrEnum):
    USE = "use"
    DROP = "drop"
    ASK = "ask"


def offer_wish(message: str) -> Wish | None:
    """None if the message is not only about offers. "Biryani with an offer" is a search."""
    said = set(plain(message).replace("?", " ? ").split())
    said = {"code" if CODE.fullmatch(word) else word for word in said}
    if not said & OFFER or said - OFFER - DROP - ASK - USE - OTHER:
        return None
    if said & DROP:
        return Wish.DROP
    # "Can you apply the offer?" is a wish, "is there an offer I can use?" is not.
    if said & USE and not said & (ASK - {"?"}):
        return Wish.USE
    return Wish.ASK


def code_named(message: str) -> str | None:
    found = CODE.search(plain(message))
    return found.group().upper() if found else None


async def about_offers(state: Turn, runtime: Run, wish: Wish) -> Turn:
    """What to do next. Using or dropping an offer always leads to a new preview."""
    cart = state["cart"]
    if not cart["items"]:
        found = await runtime.context.shop.call(
            "search_restaurants", has_offer=True, sort="rating", limit=PLACES_SHOWN
        )
        return {"next": "respond", "text": texts.places_with_offers(found["restaurants"])}
    place, used = cart["restaurant"]["name"], cart["offer"]
    if wish is Wish.DROP:
        if used:
            return {"next": "preview", "offer_code": NO_OFFER}
        return {"next": "preview", "note": texts.NO_OFFER_USED}
    there: Mapping[str, Any] | None = used or next(iter(cart["available_offers"]), None)
    if there is None:
        return {"next": "preview", "note": f"{place} has no offer right now."}
    if wish is Wish.USE and there["applies"]:
        return {"next": "preview", "offer_code": code_named(state["message"]) or there["code"]}
    return {"next": "preview", "note": texts.offer(place, there, is_used=bool(used))}
