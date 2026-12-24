"""Answers "what is in it?" with what the menu says about the dish. No model takes part, because
a wrong answer about an allergen can hurt someone."""

from collections.abc import Mapping
from typing import Any

from app.agent import texts
from app.agent.intent import Line, TurnIntent
from app.agent.policy import matching_lines
from app.agent.state import ChatState, Waiting
from app.agent.turn import Run, Turn, cart_lines, remember
from app.domain.profile_words import parse_allergens
from app.services.errors import ServiceError


def dishes_meant(cart: Mapping[str, Any], chat: ChatState, intent: TurnIntent) -> list[Line]:
    """The dishes in the cart or on Genie's last card that the user asks about."""
    offered = [Line(option.dish_id, option.dish) for option in chat.shown]
    is_choosing = chat.pending is not None and chat.pending.waiting is not Waiting.ORDER
    first, second = cart_lines(cart), offered
    if is_choosing:
        first, second = second, first
    name = intent.target or intent.dish
    return matching_lines(name, first) or matching_lines(name, second)


async def about(state: Turn, runtime: Run) -> Turn:
    chat, tools = state["chat"], runtime.context.shop
    wanted = [line.dish_id for line in dishes_meant(state["cart"], state["chat"], state["intent"])]
    known = {row["dish_id"]: row for row in state["cart"]["items"]}
    places = {o.restaurant_id for o in chat.shown if o.dish_id in wanted and o.dish_id not in known}
    try:
        for restaurant_id in sorted(places):
            menu = await tools.call("get_menu", restaurant_id=restaurant_id)
            known |= {dish["id"]: dish for dish in menu["dishes"]}
    except ServiceError as error:
        return {"next": "respond", "text": texts.problem(error)}
    text = texts.sentences(
        *(texts.dish_facts(known[dish_id]) for dish_id in wanted if dish_id in known),
        texts.NO_INGREDIENTS,
        texts.cannot_track_what(parse_allergens(state["situation"].avoid)[1]),
    )
    if chat.pending and chat.pending.waiting is Waiting.ORDER:
        # The question was about this order, so it is shown again and a yes still works.
        return {"next": "preview", "note": text}
    # The offer still stands.
    memory = remember(state, pending=chat.pending, shown=chat.shown)
    return {"next": "respond", "text": text, "memory": memory}
