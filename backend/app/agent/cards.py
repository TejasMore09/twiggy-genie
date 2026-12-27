"""What the chat shows next to Genie's text. Everything here comes from the tools."""

from collections.abc import Collection, Mapping, Sequence
from enum import StrEnum
from typing import Any

from pydantic import BaseModel

from app.agent.events import Emit
from app.agent.lookup import Option
from app.agent.state import ChatState, Waiting


class Chip(BaseModel):
    """A short answer that the user can tap. The message is sent as if it had been typed."""

    label: str
    message: str


class Swap(StrEnum):
    CHEAPER = "cheaper"
    LESS_SPICY = "less_spicy"


YES, NO = "yes", "no"
USE_OFFER = "Use the offer"
MAKE_IT_TWO = "Make it two"
CHEAPER = "Swap it for something cheaper"
LESS_SPICY = "Swap it for something less spicy"
CHIP_MESSAGES = {YES, NO, USE_OFFER, MAKE_IT_TWO, CHEAPER, LESS_SPICY}
MAX_CHIPS = 3


async def show_options(emit: Emit, options: Sequence[Option], has_pick: bool = False) -> None:
    """The dishes that Genie's text names: side by side if they come from several restaurants,
    otherwise as the dishes of one. With `has_pick`, the first one is already in the cart."""
    rows = [
        {
            "restaurant": {
                "id": option.restaurant_id,
                "name": option.restaurant,
                "cuisine": option.cuisine,
                "rating": option.place_rating,
                "distance_km": option.distance_km,
            },
            "dish": {
                "id": option.dish_id,
                "name": option.dish,
                "veg_type": option.veg_type,
                "spice_level": option.spice_level,
                "price": option.price,
                "rating": option.rating,
                "allergens": option.allergens,
            },
            "eta_minutes": option.eta_minutes,
            "is_pick": has_pick and option is options[0],
        }
        for option in options
    ]
    if len({option.restaurant_id for option in options}) > 1:
        await emit("comparison", {"rows": rows})
    elif rows:
        more = ("eta_minutes", "is_pick")
        dishes = [row["dish"] | {name: row[name] for name in more} for row in rows]  # type: ignore[operator]
        await emit("dishes", {"restaurant": rows[0]["restaurant"], "dishes": dishes})


def chips(now: ChatState, cart: Mapping[str, Any], swaps: Collection[Swap]) -> list[Chip]:
    """At most three. Each one is something that Genie can do next, so `swaps` are the wishes
    that another dish of the same menu would meet."""
    if now.pending is None:
        return []
    match now.pending.waiting:
        case Waiting.ORDER if now.pending.is_second:
            # The card has the two buttons that matter now.
            return []
        case Waiting.ORDER:
            return _changes(cart, swaps)
        case Waiting.NEW_CART | Waiting.AGAIN:
            return _yes_or_no("Start a new cart", "Keep my cart")
        case Waiting.REMOVE:
            return _yes_or_no("Yes, take it out", "No")
        case Waiting.CANCEL:
            return _yes_or_no("Yes, cancel it", "Keep the order")
        case Waiting.CHOICE if len(now.shown) == 1:
            return _yes_or_no("Yes, please", "No, thanks")
        case Waiting.CHOICE | Waiting.ANSWER:
            return [Chip(label=option.dish, message=option.dish) for option in now.shown[:3]]


def _yes_or_no(yes: str, no: str) -> list[Chip]:
    return [Chip(label=yes, message=YES), Chip(label=no, message=NO)]


def _changes(cart: Mapping[str, Any], swaps: Collection[Swap]) -> list[Chip]:
    """An offer that would work now, and changes to a single dish. With several dishes, Genie would
    have to ask which one is meant."""
    found = [
        Chip(label=f"Use {offer['title']}", message=USE_OFFER)
        for offer in cart["available_offers"]
        if offer["applies"]
    ]
    if len(cart["items"]) != 1:
        return found
    [line] = cart["items"]
    if line["quantity"] == 1:
        found.append(Chip(label="Make it two", message=MAKE_IT_TWO))
    if Swap.CHEAPER in swaps:
        found.append(Chip(label="Something cheaper", message=CHEAPER))
    if Swap.LESS_SPICY in swaps:
        found.append(Chip(label="Less spicy", message=LESS_SPICY))
    return found[:MAX_CHIPS]
