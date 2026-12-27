"""Ordering something again: "my usual" and "the same again". Both are understood by a list of
words, and the dishes come from the user's old orders, so no model takes part."""

import re
from collections.abc import Sequence
from typing import Any

from app.agent import texts
from app.agent.approval import plain
from app.agent.diet_said import suits
from app.agent.intent import DietName
from app.agent.policy import Kind, Rule, to_you
from app.agent.state import Again, Pending, Waiting
from app.agent.toolbox import NOT_SAID_DIET
from app.agent.turn import Run, Turn, announce, remember
from app.services.errors import ServiceError

_BEFORE = (
    r"(?:(?:please|pls|hi|hey|ok|okay|yes|haan|genie|can|could|you|i|want|to|id|would|like|ill|"
    r"have|give|get|bring|me|us|lets|just|order|add|mujhe|bhai) )*"
)
_AFTER = (
    r"(?: (?:please|pls|again|for|me|now|today|order|kar|do|de|dijiye|chahiye|bhej|mangwa|hai|"
    r"bhai|yaar|ji|genie|thanks|breakfast|lunch|dinner|tonight))*"
)
_AGAIN = r"(?:again|(?:phir|fir) se|dobara|repeat)"
_LAST = r"(?:(?:my|the|mera|meri|wahi) )?(?:last|previous|pichla) (?:order|one|time)"
# In the spelling of `domain/hindi.py`.
_WISHES = {
    Again.USUAL: r"(?:(?:my|the|mera|meri|apna|wahi) )?"
    r"(?:usual|(?:hamesha|roz) (?:wala|wali|ka|ki|jaisa))"
    r"(?: (?:order|one|food|khana|breakfast|lunch|dinner))?",
    Again.LAST: r"(?:(?:the )?same (?:thing |order |food )?(?:again|as (?:last time|before))"
    rf"|(?:repeat|reorder)(?: {_LAST}| it| that| my order| the order)?"
    rf"|{_LAST} {_AGAIN}|(?:wahi|same) {_AGAIN}|{_AGAIN} (?:wahi|same))",
}


def again_wish(message: str) -> Again | None:
    """None if the message says anything else as well: "my usual, but less spicy" is a request
    that has to be read as a whole, and "what is my usual?" is a question."""
    # "Can I have my usual?" is a wish.
    said = plain(message).removesuffix("?").strip()
    for wish, words in _WISHES.items():
        if re.fullmatch(f"{_BEFORE}{words}{_AFTER}", said):
            return wish
    return None


async def order_again(state: Turn, runtime: Run) -> Turn:
    """Puts the dishes in the cart with today's rules and prices. The preview comes next, and
    nothing is ordered without a yes, as always."""
    wish, shop, situation = state["again"], runtime.context.shop, state["situation"]
    try:
        found = await _dishes(runtime, wish, situation.avoid)
    except ServiceError as error:
        return {"next": "respond", "text": texts.problem(error)}
    if found is None:
        return {"next": "respond", "text": texts.NO_USUAL}
    place_id, place, dishes = found

    replace_cart = state.get("replace_cart", False)
    is_elsewhere = situation.cart_restaurant and situation.cart_restaurant[0] != place_id
    if situation.cart and is_elsewhere and not replace_cart:
        await announce(
            runtime, Kind.ASK, Rule.OTHER_RESTAURANT, "A cart holds dishes of one restaurant."
        )
        memory = remember(state, pending=Pending(waiting=Waiting.AGAIN, again=wish))
        return {"next": "respond", "text": texts.new_cart_for(wish, place), "memory": memory}

    added: list[dict[str, Any]] = []
    left_out: list[str] = []
    cart = state["cart"]
    try:
        unsuitable = await _against_the_diet(runtime, place_id, situation.diet)
    except ServiceError as error:
        return {"next": "respond", "text": texts.problem(error)}
    for dish_id, name, quantity in dishes:
        if dish_id in unsuitable:
            left_out.append(f"{name}: {NOT_SAID_DIET[situation.diet]}")
            continue
        arguments: dict[str, Any] = {
            "dish_id": dish_id,
            "quantity": quantity,
            "mode": "set",
            "exclude_allergens": list(situation.avoid),
        }
        if replace_cart and not added:
            arguments["replace_cart"] = True
        try:
            cart = await shop.call("add_to_cart", **arguments)
            added.append({"name": name, "quantity": quantity})
        except ServiceError as error:
            if error.code not in ("ALLERGEN_CONFLICT", "DIET_CONFLICT"):
                return {"next": "respond", "text": texts.problem(error)}
            left_out.append(f"{name}: {to_you(error.message)}")
    if not added:
        text = f"I can't order that again. {' '.join(left_out)} {texts.WHAT_ELSE}"
        return {"next": "respond", "text": text}
    await announce(runtime, Kind.ACT, Rule.ACT, "The dishes come from the user's own orders.")
    missing = f"I left out {' '.join(left_out)}" if left_out else ""
    memory = state["memory"]
    if replace_cart or not situation.cart:
        # What was said about an earlier cart is not about this one.
        memory = remember(state, diet=None, max_total=None, said_limit=None)
    return {
        "next": "preview",
        "cart": cart,
        "note": texts.sentences(texts.again(wish, added, place), missing),
        "memory": memory,
    }


async def _against_the_diet(runtime: Run, place_id: str, diet: DietName | None) -> set[str]:
    """The dishes of this restaurant that break a diet stated in the chat. The tool that fills the
    cart knows only the saved one."""
    if diet is None:
        return set()
    menu = await runtime.context.shop.call("get_menu", restaurant_id=place_id)
    return {dish["id"] for dish in menu["dishes"] if not suits(dish, diet)}


async def _dishes(
    runtime: Run, wish: Again, avoid: Sequence[str]
) -> tuple[str, str, list[tuple[str, str, int]]] | None:
    """The restaurant's id and name, and the id, name and quantity of each dish."""
    shop = runtime.context.shop
    if wish is Again.LAST:
        order = await shop.call("track_order")
        lines = [(line["dish_id"], line["name"], line["quantity"]) for line in order["items"]]
        return order["restaurant"]["id"], order["restaurant"]["name"], lines
    usual = await shop.find_usual(avoid)
    if usual is None:
        return None
    dishes = [(dish.dish_id, dish.name, dish.quantity) for dish in usual.dishes]
    return usual.restaurant_id, usual.restaurant, dishes
