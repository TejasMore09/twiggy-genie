"""What Genie says about money, orders and safety. No model writes these sentences."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.agent.lookup import Option
from app.agent.policy import to_you
from app.agent.state import Again
from app.services.errors import ServiceError

EMPTY_CART = "Your cart is empty. What would you like to eat?"
NOT_ORDERED = "Okay, I won't order it. Your cart is still here if you change your mind."
WHAT_INSTEAD = "Okay. What would you like instead?"
SAY_YES = 'To place the order, reply "yes" or press Confirm.'
ALREADY_PLACED = "That order is already placed, so nothing was ordered twice."
NOTHING_ORDERED = 'Nothing in your cart is ordered yet. Say "checkout" to see the order.'
SPICE = ("not spicy", "mild", "medium", "spicy", "very spicy", "extremely spicy")
# The card next to it has the dishes, the total, the time, the address and the warnings.
SHALL_I = "Shall I place this order?"
HOW_LONG = "It takes about {} min from the moment you order."
ABOVE_LIMIT = "That's {}, above the {} you mentioned."
WITH_EARLIER = "With what was already in your cart, the total is {}."
PLACED = "Your order is placed. You can cancel it until the kitchen starts."
ASK_AGAIN = "Nothing is ordered yet. Do you still want to order?"
ONLY_HERE = "Your address is in {}, so I only looked there."
WELCOME = "You're welcome!"
VEG_TYPE = {"veg": "vegetarian", "egg": "made with egg", "nonveg": "not vegetarian"}
NO_INGREDIENTS = "The menu does not list the other ingredients."
OLD_PREVIEW = "That preview is out of date, so nothing was ordered."
OTHER_CART = "Your cart has dishes from another restaurant, and an order can only be from one."
NO_OFFER_USED = "Your cart uses no offer."
WHAT_ELSE = "What would you like instead?"
NO_USUAL = (
    "I don't see a usual that you can have right now. It takes two delivered orders with the "
    "same dish. What would you like today?"
)
OFFER_OFF = "I took the offer off."
STATUS = {
    "PLACED": "is placed, and the restaurant will accept it soon",
    "ACCEPTED": "is accepted by the restaurant",
    "PREPARING": "is being prepared",
    "OUT_FOR_DELIVERY": "is on its way",
    "DELIVERED": "was delivered",
    "CANCELLED": "was cancelled",
}


def sentences(*parts: str) -> str:
    return " ".join(part for part in parts if part)


def dishes(lines: Iterable[Mapping[str, Any]]) -> str:
    return ", ".join(f"{line['quantity']} x {line['name']}" for line in lines)


def rupees(amount: int) -> str:
    return f"₹{amount:,}"


def again(wish: Again, lines: Iterable[Mapping[str, Any]], place: str) -> str:
    what = "Your usual" if wish is Again.USUAL else "The same as last time"
    return f"{what}: {dishes(lines)} from {place}."


def new_cart_for(wish: Again, place: str) -> str:
    what = "your usual" if wish is Again.USUAL else "your last order"
    return f"{OTHER_CART} Shall I start a new cart with {what} from {place}?"


def cart(view: Mapping[str, Any]) -> str:
    if not view["items"]:
        return EMPTY_CART
    return (
        f"In your cart from {view['restaurant']['name']}: {dishes(view['items'])}. "
        f'Total {rupees(view["total"])}. Say "checkout" to order.'
    )


def offer(place: str, there: Mapping[str, Any], *, is_used: bool) -> str:
    """The offer of the restaurant in the cart, and what the user can do."""
    if there["missing_amount"]:
        return (
            f"{place} has {there['title']}. Add {rupees(there['missing_amount'])} more to use it."
        )
    if is_used:
        return f"You are using {there['title']} from {place}."
    saves = rupees(there["discount"])
    return f'{place} has {there["title"]}. Say "use the offer" and I take off {saves}.'


def offer_changed(cart: Mapping[str, Any]) -> str:
    used = cart["offer"]
    if not used:
        return OFFER_OFF
    return f"I used {used['title']}, so you save {rupees(used['discount'])}."


def places_with_offers(places: Sequence[Mapping[str, Any]]) -> str:
    if not places:
        return "No open restaurant near you has an offer for food you can eat right now."
    names = [
        f"{place['name']} ({place['offer']['title']} from {rupees(place['offer']['min_total'])})"
        for place in places
    ]
    return f"These places have an offer: {listed(names)}. Which one would you like?"


def spice_change(old: int, new: int) -> str:
    return f", which is {SPICE[new]} instead of {SPICE[old]}" if new != old else ""


def picked(choices: Sequence[Option]) -> str:
    """Why this one. The card next to it has the numbers of all of them."""
    if not choices:
        return ""
    pick, *others = choices
    best = all(pick.place_rating >= other.place_rating for other in others)
    distances = [option.distance_km for option in choices if option.distance_km is not None]
    is_closest = len(distances) == len(choices) and pick.distance_km == min(distances)
    why = [name for name, is_true in (("best rated", best), ("closest", is_closest)) if is_true]
    text = f"I picked {pick.dish} from {pick.restaurant}"
    if len({option.restaurant_id for option in choices}) > 1 and why:
        text += f", the {' and '.join(why)} of these"
    return f"{text}."


def placed(result: Mapping[str, Any]) -> str:
    return already_placed(result["order"]) if result["idempotent_replay"] else PLACED


def already_placed(order: Mapping[str, Any]) -> str:
    """For a "yes" or a press of the button that comes after the order."""
    return order_status(order) if order["status"] == "CANCELLED" else ALREADY_PLACED


def order_status(order: Mapping[str, Any]) -> str:
    """The minutes are on the card, which goes on counting."""
    return f"Your order from {order['restaurant']['name']} {STATUS[order['status']]}."


def dish_facts(dish: Mapping[str, Any]) -> str:
    kind = VEG_TYPE[dish["veg_type"]]
    if dish["jain_friendly"]:
        kind += " and Jain-friendly"
    names = sorted(name.replace("_", " ") for name in dish["allergens"])
    contains = f"contains {listed(names)}" if names else "with no allergen on its label"
    return f"{dish['name']} is {kind}, spice {dish['spice_level']} of 5, {contains}."


def listed(names: Sequence[str]) -> str:
    *first, last = names
    return f"{', '.join(first)} and {last}" if first else last


def cannot_track_what(asked_for: Iterable[str]) -> str:
    """The menu data has seven allergens and fish. For anything else, only honesty helps."""
    names = ", ".join(sorted(asked_for))
    return f"The menu does not say which dishes contain {names}, so please check." if names else ""


def not_for_you(lines: Sequence[tuple[str, str]]) -> str:
    """Dishes in the cart that the user must not have, each with the reason."""
    why = " ".join(f"{name}: {reason}" for name, reason in lines)
    them = "it" if len(lines) == 1 else "them"
    return f"I can't order this cart. {why} Shall I take {them} out?"


def problem(error: ServiceError) -> str:
    """The tools write for an assistant, so only the message is shown, not the hint."""
    match error.code:
        case "CART_EMPTY":
            return EMPTY_CART
        case "ORDER_NOT_FOUND":
            return "You have not ordered anything yet."
        case "OFFER_NOT_FOUND":
            return "That offer is not from the restaurant in your cart, so I did not use it."
        case "CART_RESTAURANT_CONFLICT":
            return OTHER_CART
        case "RESTAURANT_CLOSED":
            return "That restaurant has just closed. Would you like something from another one?"
        case _:
            return to_you(error.message)
