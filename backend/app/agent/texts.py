"""What Genie says about money, orders and safety. No model writes these sentences."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.agent.lookup import Option
from app.agent.policy import to_you
from app.agent.state import Again
from app.services.errors import ServiceError

WHAT_TO_EAT = "What would you like to eat?"
EMPTY_CART = f"Your cart is empty. {WHAT_TO_EAT}"
# Nothing is saved, and Genie has to say so.
DIET_NOTED = {
    "eggetarian": "I'll leave out meat, fish and seafood in this chat.",
    "veg": "I'll only suggest vegetarian dishes in this chat.",
    "jain": "I'll only suggest Jain-friendly dishes in this chat, without onion and garlic.",
}
SAVE_IT = "To save that for later, use your account page."
# Instead of what a model wrote, if it cannot be shown.
CANNOT_SAVE = (
    "I can't change your saved diet, allergies or address here. You can do that on your account "
    "page."
)
NOTHING_CHANGED = "Nothing was changed. Name a dish or a cuisine, and I'll find it for you."
FIND_IT = "Name a dish or a cuisine, and I'll find it for you."
LOST_FOR_WORDS = f"Sorry, I have no good answer to that. {FIND_IT}"
CART_FITS = "What is in your cart fits that."
NOT_ORDERED = "Okay, I won't order it. Your cart is still here if you change your mind."
WHAT_INSTEAD = "Okay. What would you like instead?"
SAY_YES = 'To place the order, reply "yes" or press Confirm.'
ALREADY_PLACED = "That order is already placed, so nothing was ordered twice."
NOTHING_ORDERED = 'Nothing in your cart is ordered yet. Say "checkout" to see the order.'
SPICE = ("not spicy", "mild", "medium", "spicy", "very spicy", "extremely spicy")
# After the dishes and the total. The card has the time, the address and the warnings.
SHALL_I = "Shall I place this order?"
HOW_LONG = "It takes about {} min from the moment you order."
WITH_EARLIER = "This is on top of what was already in your cart."
PLACED = "Your order is placed. You can cancel it until the kitchen starts."
NOT_YET = "Nothing is ordered yet."
STILL_WANT = "Do you still want to order?"
ASK_AGAIN = f"{NOT_YET} {STILL_WANT}"
THAT_IS = "That's {} for {}."
THAT_IS_ABOVE = "That's {} for {}, above the {} you mentioned."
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


def again(wish: Again, place: str) -> str:
    """The dishes come right after it, with the total."""
    what = "Your usual" if wish is Again.USUAL else "The same as last time"
    return f"{what}, from {place}."


def new_cart_for(wish: Again, place: str) -> str:
    what = "your usual" if wish is Again.USUAL else "your last order"
    return f"{OTHER_CART} Shall I start a new cart with {what} from {place}?"


def how_much(lines: Iterable[Mapping[str, Any]], total: int, limit: int | None = None) -> str:
    """What a yes would order. With the limit that the user named earlier, if this passes it."""
    if limit is not None:
        return THAT_IS_ABOVE.format(dishes(lines), rupees(total), rupees(limit))
    return THAT_IS.format(dishes(lines), rupees(total))


def ask_again(view: Mapping[str, Any], result: Mapping[str, Any]) -> str:
    """The second question. An allergen that the menu does not track is named here as well, and
    the amounts are on the card."""
    unknown = [r["message"] for r in result["reasons"] if r["code"] == "UNVERIFIED_ALLERGEN"]
    return sentences(NOT_YET, how_much(view["items"], result["total"]), *unknown, STILL_WANT)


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


def open_places(
    places: Sequence[tuple[str, str]], total: int, city: str, cuisine: str, *, is_other: bool
) -> str:
    """How many there are, so that five names never sound like all of them."""
    kind, other = f"{cuisine} restaurant".strip(), "other " if is_other else ""
    if not places:
        return f"No {other}open {kind} in {city} has food for you right now."
    names = listed([f"{name} ({served})" for name, served in places])
    counted = f"{len(places)} of {total} {other}open {kind}s in {city} with food for you"
    return f"{counted}: {names}. {FIND_IT}"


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
