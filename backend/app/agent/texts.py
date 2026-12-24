"""What Genie says about money, orders and safety. No model writes these sentences."""

import math
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.agent.lookup import Option
from app.agent.policy import to_you
from app.services.errors import ServiceError

EMPTY_CART = "Your cart is empty. What would you like to eat?"
NOT_ORDERED = "Okay, I won't order it. Your cart is still here if you change your mind."
WHAT_INSTEAD = "Okay. What would you like instead?"
SAY_YES = 'To place the order, reply "yes" or press Confirm.'
ALREADY_PLACED = "That order is already placed, so nothing was ordered twice."
NOTHING_ORDERED = 'Nothing in your cart is ordered yet. Say "checkout" to see the order.'
# Texts with the address are saved like this, because a model reads them later as part of the
# conversation. Only the user sees the real one, see `with_address`.
ADDRESS = "your saved address"
SPICE = ("not spicy", "mild", "medium", "spicy", "very spicy", "extremely spicy")
OLD_PREVIEW = "That preview is out of date, so nothing was ordered."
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


def cart(view: Mapping[str, Any]) -> str:
    if not view["items"]:
        return EMPTY_CART
    return (
        f"In your cart from {view['restaurant']['name']}: {dishes(view['items'])}. "
        f'Total {rupees(view["total"])}. Say "checkout" to order.'
    )


def with_address(text: str, address: Mapping[str, str]) -> str:
    where = f"{address['address_line']}, {address['locality']}, {address['city']}"
    return text.replace(ADDRESS, where)


def spice_change(old: int, new: int) -> str:
    return f", which is {SPICE[new]} instead of {SPICE[old]}"


def picked(choices: Sequence[Option]) -> str:
    """Why this one, in numbers from the menu: what another restaurant would do better."""
    if not choices:
        return ""
    pick, *others = choices
    text = f"I picked {pick.dish} from {pick.restaurant}"
    if pick.distance_km is None or not all(other.distance_km for other in others):
        return f"{text}."
    text += f", rated {pick.place_rating} and {pick.distance_km} km away."
    for other in others:
        better = other.place_rating - pick.place_rating
        further = (other.distance_km or 0) - pick.distance_km
        facts = f"{other.place_rating}, {other.distance_km} km"
        if better > 0 and further > 0:
            return f"{text} {other.restaurant} is rated higher but further away ({facts})."
        if better < 0 and further < 0:
            return f"{text} {other.restaurant} is closer but rated lower ({facts})."
    return text


def preview(view: Mapping[str, Any]) -> str:
    text = (
        f"Here is your order from {view['cart']['restaurant']['name']}: "
        f"{dishes(view['cart']['items'])}. Total {rupees(view['total'])}, about "
        f"{view['eta_minutes']} minutes, to {ADDRESS}."
    )
    warning = reasons(view["reasons"])
    if warning:
        warning += " So I will ask once more before I order."
    return sentences(text, warning, "Shall I place it?")


def reasons(notices: Iterable[Mapping[str, Any]]) -> str:
    return " ".join(to_you(notice["message"]) for notice in notices)


def ask_again(result: Mapping[str, Any]) -> str:
    return f"Nothing is ordered yet. {reasons(result['reasons'])} Do you still want to order?"


def placed(result: Mapping[str, Any]) -> str:
    order = result["order"]
    if result["idempotent_replay"]:
        return already_placed(order)
    return sentences(
        f"Your order from {order['restaurant']['name']} is placed: {dishes(order['items'])} for "
        f"{rupees(order['total'])}, to {ADDRESS}.",
        minutes_left(order),
        "You can cancel until the kitchen starts.",
    )


def already_placed(order: Mapping[str, Any]) -> str:
    """For a "yes" or a press of the button that comes after the order."""
    if order["status"] == "CANCELLED":
        return order_status(order)
    return sentences(ALREADY_PLACED, order_status(order))


def minutes_left(order: Mapping[str, Any]) -> str:
    """The same number as on the tracking card at this moment. The card goes on counting."""
    minutes, speed = order["minutes_remaining"], order["simulation_speed"]
    if not minutes:
        return ""
    text = f"About {_minutes(minutes)} left right now."
    if speed > 1:
        real = _minutes(math.ceil(minutes / speed))
        text += f" The delivery is simulated at {speed}x speed, so that is about {real} for you."
    return text


def _minutes(number: int) -> str:
    return "1 minute" if number == 1 else f"{number} minutes"


def order_status(order: Mapping[str, Any]) -> str:
    text = f"Your order from {order['restaurant']['name']} {STATUS[order['status']]}."
    return sentences(text, minutes_left(order))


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
        case "CART_RESTAURANT_CONFLICT":
            return (
                "Your cart has dishes from another restaurant, and an order can only be from one."
            )
        case "RESTAURANT_CLOSED":
            return "That restaurant has just closed. Would you like something from another one?"
        case _:
            return to_you(error.message)
