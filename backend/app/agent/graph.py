"""One turn of a conversation, as a graph. See DESIGN.md section 9.1.

A model takes part in three nodes: `interpret` reads the message, `shop` picks one of the
dishes that the rules allow, and `chat` answers questions. Each edge is chosen by code. Only
`fast_path` leads to `confirm`, so no model's answer can place an order.
"""

from collections.abc import Sequence
from dataclasses import replace
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.agent import cards, texts
from app.agent.approval import begins_with_yes, is_no, is_yes, wants_checkout
from app.agent.cart_steps import edit, kind_of_edit, shop, take
from app.agent.chat_step import chat
from app.agent.intent import Action, Edit, Line, Situation, TurnIntent, interpret
from app.agent.lookup import Option
from app.agent.order_steps import (
    approved_confirmation,
    confirm,
    order_ops,
    preview,
    unsafe_dishes,
)
from app.agent.policy import Kind, Rule, consider, matching_lines
from app.agent.state import Pending, Waiting
from app.agent.turn import Context, Run, Turn, announce, cart_lines, remember

# The longest way through the graph has seven nodes. This stops a mistake in the edges.
MAX_STEPS = 12


async def load(state: Turn, runtime: Run) -> Turn:
    chat = state["chat"]
    cart = await runtime.context.shop.call("view_cart")
    place = cart["restaurant"]
    return {
        "cart": cart,
        "situation": Situation(
            city=state["city"],
            cart=cart_lines(cart),
            cart_restaurant=(place["id"], place["name"]) if place else None,
            shown=[Line(option.dish_id, option.dish) for option in chat.shown],
            history=state["history"],
            avoid=chat.avoid,
            already_asked=bool(chat.pending and chat.pending.waiting is Waiting.ANSWER),
        ),
        # What was pending or shown counts for this message only.
        "memory": chat.model_copy(update={"pending": None, "shown": []}),
        "note": "",
        "limit": None,
    }


async def fast_path(state: Turn, runtime: Run) -> Turn:
    if approved_confirmation(state):
        return {"next": "confirm"}
    chat, message = state["chat"], state["message"]
    if button := state["button"]:
        if button.confirmation_id is None:
            return {"next": "preview"}
        if button.confirmation_id == chat.placed:
            return {"next": "respond", "text": texts.ALREADY_PLACED}
        return {"next": "preview", "note": texts.OLD_PREVIEW}
    pending = chat.pending
    if pending and pending.waiting is not Waiting.ANSWER:
        if is_yes(message):
            return _accept(state, pending)
        if is_no(message):
            return _decline(pending)
    if wants_checkout(message) and state["situation"].cart:
        return {"next": "preview"}
    return {"next": "interpret"}


def _accept(state: Turn, pending: Pending) -> Turn:
    """A yes to anything except an order, which only the gate can place."""
    match pending.waiting:
        case Waiting.CHOICE | Waiting.NEW_CART:
            first, *others = state["chat"].shown
            return {
                "next": "take",
                "choice": first,
                "replace_cart": pending.waiting is Waiting.NEW_CART,
                "note": f"I took {first.dish}." if others else "",
            }
        case Waiting.REMOVE:
            return {"next": "edit"}
        case Waiting.CANCEL:
            return {"next": "order_ops"}
        case _:
            return {"next": "preview", "note": texts.SAY_YES}


def _decline(pending: Pending | None) -> Turn:
    kept = pending and pending.waiting is Waiting.ORDER
    return {"next": "respond", "text": texts.NOT_ORDERED if kept else texts.WHAT_INSTEAD}


async def read(state: Turn, runtime: Run) -> Turn:
    intent = await interpret(runtime.context.llm, state["message"], state["situation"])
    avoid = state["chat"].also_avoiding(intent.avoid)
    pending = state["chat"].pending
    new_cart = (
        pending is not None
        and pending.waiting is Waiting.NEW_CART
        and begins_with_yes(state["message"])
    )
    return {
        "intent": intent,
        "situation": replace(state["situation"], avoid=avoid, may_replace_cart=new_cart),
        "memory": remember(state, avoid=avoid),
    }


async def decide(state: Turn, runtime: Run) -> Turn:
    intent, situation, chat = state["intent"], state["situation"], state["chat"]
    pending = chat.pending
    match intent.action:
        case Action.AGREE:
            if pending and pending.waiting is not Waiting.ANSWER:
                return _accept(state, pending)
            if chat.shown:
                return _accept(state, Pending(waiting=Waiting.CHOICE))
            return {"next": "preview" if situation.cart else "chat"}
        case Action.DECLINE:
            return _decline(pending)
        case Action.VIEW_CART:
            return {"next": "respond", "text": texts.cart(state["cart"])}
        case Action.CANCEL if pending and pending.waiting is Waiting.ORDER:
            return _decline(pending)
        case Action.TRACK | Action.CANCEL:
            return {"next": "order_ops"}
        case Action.CHAT:
            # "I'm allergic to soy" can make the cart unsafe.
            unsafe = intent.avoid and unsafe_dishes(state["cart"], situation.avoid)
            return {"next": "preview" if unsafe else "chat"}

    offered = pending is not None and pending.waiting in (Waiting.CHOICE, Waiting.NEW_CART)
    if pending and offered and intent.action is Action.EDIT and not intent.target:
        if kind_of_edit(intent) is Edit.QUANTITY and begins_with_yes(state["message"]):
            # "Yes, make it two" is about the offer, not about what is in the cart.
            return _accept(state, pending)
    named = _one_of(chat.shown, intent)
    if named and intent.action is Action.ORDER:
        return {"next": "take", "choice": named}
    if intent.action is Action.EDIT and intent.edit is Edit.SWAP and not situation.cart:
        # Nothing to swap, so it is a new wish.
        intent = TurnIntent.model_validate(
            intent.model_dump() | {"action": Action.ORDER, "edit": None, "target": None}
        )
    decision = await consider(runtime.context.shop, intent, situation)
    if decision.kind is not Kind.ACT:
        return {"next": decision.kind.value, "decision": decision, "intent": intent}
    if decision.target is None:
        return {"next": "shop", "decision": decision, "intent": intent}
    shown = {option.dish_id: option for option in chat.shown}
    if not situation.cart and decision.target.dish_id in shown:
        choice = shown[decision.target.dish_id]
        return {"next": "take", "choice": choice, "note": decision.assumption}
    return {"next": "edit", "decision": decision, "note": decision.assumption}


def _one_of(shown: Sequence[Option], intent: TurnIntent) -> Option | None:
    """The offered dish that the user names. With a new limit it has to be checked again, so
    then it is an ordinary request."""
    if not intent.dish or intent.restaurant or intent.diet or intent.avoid or intent.has_limits:
        return None
    lines = matching_lines(intent.dish, [Line(option.dish_id, option.dish) for option in shown])
    return next((o for o in shown if [o.dish_id] == [line.dish_id for line in lines]), None)


async def ask(state: Turn, runtime: Run) -> Turn:
    """Says a question or an offer, and notes what a yes to it would mean."""
    decision, intent = state["decision"], state["intent"]
    await announce(runtime, decision.kind, decision.rule, decision.reason)
    waiting = Waiting.ANSWER
    if decision.rule is Rule.OTHER_RESTAURANT:
        waiting = Waiting.NEW_CART
    elif decision.kind is Kind.OFFER and decision.options:
        waiting = Waiting.CHOICE
    pending: Pending | None = Pending(waiting=waiting, quantity=intent.quantity)
    if decision.kind is Kind.OFFER and not decision.options:
        pending = None
    # The text of P4 names one dish, so a yes means that dish.
    shown = decision.options[:1] if waiting is Waiting.NEW_CART else decision.options
    if waiting is not Waiting.NEW_CART:
        # The first question of P4 is about the cart, so there is nothing to choose from yet.
        await cards.show_options(runtime.context.emit, shown)
    memory = remember(state, pending=pending, shown=list(shown))
    if intent.action is Action.ORDER:
        # If the user takes an offered dish, a later swap still has to respect the diet.
        memory.diet, memory.max_total = intent.diet, None
    return {"text": decision.text, "memory": memory}


async def respond(state: Turn, runtime: Run) -> Turn:
    emit = runtime.context.emit
    await emit("text.delta", {"text": state["text"]})
    if chips := cards.chips(state["chat"], state["memory"], state["cart"]):
        await emit("suggestions", {"chips": [chip.model_dump() for chip in chips]})
    return {}


NEXT = {
    "fast_path": ["confirm", "take", "edit", "order_ops", "preview", "interpret", "respond"],
    "policy": ["ask", "offer", "shop", "take", "edit", "preview", "order_ops", "chat", "respond"],
    "shop": ["preview", "respond"],
    "take": ["preview", "respond"],
    "edit": ["preview", "ask", "offer", "respond"],
    "confirm": ["preview", "respond"],
}


def build_graph() -> Any:
    graph = StateGraph(Turn, context_schema=Context)
    graph.add_node("load", load)
    graph.add_node("fast_path", fast_path)
    graph.add_node("interpret", read)
    graph.add_node("policy", decide)
    graph.add_node("ask", ask)
    graph.add_node("offer", ask)
    graph.add_node("shop", shop)
    graph.add_node("take", take)
    graph.add_node("edit", edit)
    graph.add_node("preview", preview)
    graph.add_node("confirm", confirm)
    graph.add_node("order_ops", order_ops)
    graph.add_node("chat", chat)
    graph.add_node("respond", respond)

    graph.add_edge(START, "load")
    graph.add_edge("load", "fast_path")
    graph.add_edge("interpret", "policy")
    for name, targets in NEXT.items():
        graph.add_conditional_edges(name, lambda state: state["next"], targets)
    for name in ("ask", "offer", "preview", "order_ops", "chat"):
        graph.add_edge(name, "respond")
    graph.add_edge("respond", END)
    return graph.compile()
