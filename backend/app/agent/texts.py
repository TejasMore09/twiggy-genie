"""What Genie says about money, orders and safety. No model writes these sentences."""

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from app.agent.policy import to_you
from app.services.errors import ServiceError

EMPTY_CART = "Your cart is empty. What would you like to eat?"
NOT_ORDERED = "Okay, I won't order it. Your cart is still here if you change your mind."
WHAT_INSTEAD = "Okay. What would you like instead?"
SAY_YES = 'To place the order, reply "yes" or press Confirm.'
ALREADY_PLACED = "That order was already placed, so nothing was ordered twice."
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


def preview(view: Mapping[str, Any]) -> str:
    # The address is on the card. It is not in the text, because the text goes to a model
    # as part of the conversation.
    text = (
        f"Here is your order from {view['cart']['restaurant']['name']}: "
        f"{dishes(view['cart']['items'])}. Total {rupees(view['total'])}, about "
        f"{view['eta_minutes']} minutes, to your saved address."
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
        return ALREADY_PLACED
    return (
        f"Your order from {order['restaurant']['name']} is placed: {dishes(order['items'])} for "
        f"{rupees(order['total'])}. It should take about {order['eta_minutes']} minutes, and you "
        "can cancel until the kitchen starts."
    )


def order_status(order: Mapping[str, Any]) -> str:
    text = f"Your order from {order['restaurant']['name']} {STATUS[order['status']]}."
    if order["minutes_remaining"]:
        text += f" About {order['minutes_remaining']} minutes left."
    return text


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
