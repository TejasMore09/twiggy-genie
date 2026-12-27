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
from app.agent.about_step import about, dishes_meant
from app.agent.again_step import again_wish, order_again
from app.agent.approval import (
    asks_to_cancel,
    begins_with_yes,
    is_no,
    is_thanks,
    is_yes,
    wants_checkout,
)
from app.agent.cart_steps import edit, kind_of_edit, possible_swaps, shop, take
from app.agent.chat_step import chat
from app.agent.diet_said import (
    also_avoided,
    diet_said,
    is_onion_or_garlic,
    strictest,
)
from app.agent.hinglish import in_hinglish
from app.agent.intent import (
    Action,
    DietName,
    Edit,
    Line,
    Situation,
    TurnIntent,
    asks_how_long,
    interpret,
    is_adding,
    names_any_food,
    names_other_city,
)
from app.agent.lookup import Option
from app.agent.offer_step import about_offers, offer_wish
from app.agent.order_steps import (
    approved_confirmation,
    confirm,
    order_ops,
    preview,
    unsafe_dishes,
)
from app.agent.places_step import open_places, open_places_wish
from app.agent.policy import PLACES, Kind, Rule, consider, matching_lines
from app.agent.state import Pending, Waiting
from app.agent.turn import Context, Run, Turn, announce, cart_lines, remember
from app.domain.menu_search import words
from app.domain.roman import romanize
from app.domain.vocabulary import ReplyLanguage

# The longest way through the graph has seven nodes. This stops a mistake in the edges.
MAX_STEPS = 12


async def load(state: Turn, runtime: Run) -> Turn:
    chat = state["chat"]
    cart = await runtime.context.shop.call("view_cart")
    place = cart["restaurant"]
    forgotten: dict[str, Any] = {"pending": None, "shown": [], "about_order": False}
    if not cart["items"]:
        # The limit was for what is gone.
        forgotten["said_limit"] = None
    return {
        "cart": cart,
        "total_before": cart["total"],
        "situation": Situation(
            city=state["city"],
            cart=cart_lines(cart),
            cart_restaurant=(place["id"], place["name"]) if place else None,
            shown=[Line(option.dish_id, option.dish) for option in chat.shown],
            history=state["history"],
            avoid=chat.avoid,
            diet=chat.stated_diet,
            already_asked=bool(chat.pending and chat.pending.waiting is Waiting.ANSWER),
            message=state["message"],
        ),
        # What was pending or shown counts for this message only.
        "memory": chat.model_copy(update=forgotten),
        "note": "",
        "limit": None,
    }


# Nothing is open that a yes could approve. This leads to the status of the order, not to the gate.
LATE_YES: Turn = {"next": "order_ops", "is_late_yes": True}


async def fast_path(state: Turn, runtime: Run) -> Turn:
    if approved_confirmation(state):
        return {"next": "confirm"}
    chat, message = state["chat"], state["message"]
    if button := state["button"]:
        if button.confirmation_id is None:
            chosen = button.payment_method or chat.payment_method
            return {"next": "preview", "memory": remember(state, payment_method=chosen)}
        if button.confirmation_id == chat.placed:
            return LATE_YES
        return {"next": "preview", "note": texts.OLD_PREVIEW}
    pending = chat.pending
    if pending and pending.waiting is not Waiting.ANSWER:
        # "Cancel it" is a no to anything except the question whether to cancel an order.
        cancels = pending.waiting is Waiting.CANCEL and asks_to_cancel(message)
        if cancels or is_yes(message):
            return _accept(state, pending)
        if is_no(message):
            return await _decline(runtime, pending)
    # With something new in the cart, a yes means that, and leads to its preview.
    has_cart = bool(state["situation"].cart)
    if pending is None and chat.about_order and not has_cart and is_yes(message):
        return LATE_YES
    if is_thanks(message):
        if pending and pending.waiting is Waiting.ORDER:
            # "Okay, thanks" could mean yes. So Genie asks for a clear one.
            return {"next": "preview", "note": texts.SAY_YES}
        memory = remember(state, about_order=chat.about_order)
        return {"next": "respond", "text": texts.WELCOME, "memory": memory}
    if again := again_wish(message):
        return {"next": "again", "again": again}
    if wish := offer_wish(message):
        return await about_offers(state, runtime, wish)
    if (cuisine := open_places_wish(message, state["city"])) is not None:
        return await open_places(state, runtime, cuisine)
    if wants_checkout(message) and has_cart:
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
        case Waiting.AGAIN if pending.again:
            return {"next": "again", "again": pending.again, "replace_cart": True}
        case Waiting.REMOVE:
            return {"next": "edit"}
        case Waiting.CANCEL:
            return {"next": "order_ops"}
        case _:
            return {"next": "preview", "note": texts.SAY_YES}


async def _decline(runtime: Run, pending: Pending | None) -> Turn:
    kept = pending and pending.waiting is Waiting.ORDER
    if kept:
        await announce(runtime, "confirm", "DECLINED", "The user said no to this preview.")
    return {"next": "respond", "text": texts.NOT_ORDERED if kept else texts.WHAT_INSTEAD}


async def read(state: Turn, runtime: Run) -> Turn:
    message = state["message"]
    intent = await interpret(runtime.context.llm, message, state["situation"])
    said_diet = diet_said(intent, message)
    diet = strictest(state["chat"].stated_diet, said_diet)
    if diet == "jain":
        # The Jain-friendly dishes have neither, so nobody has to check that.
        left = [word for word in intent.avoid if not is_onion_or_garlic(word)]
        intent = intent.model_copy(update={"avoid": left})
    avoid = state["chat"].also_avoiding([*intent.avoid, *also_avoided(message)])
    pending = state["chat"].pending
    new_cart = (
        pending is not None
        and pending.waiting is Waiting.NEW_CART
        and begins_with_yes(state["message"])
    )
    return {
        "intent": intent,
        "said_diet": said_diet,
        "situation": replace(state["situation"], avoid=avoid, diet=diet, may_replace_cart=new_cart),
        "memory": remember(state, avoid=avoid, stated_diet=diet),
        "asks_about_other_city": intent.action in (Action.ORDER, Action.CHAT)
        and names_other_city(state["message"], state["city"]),
    }


async def decide(state: Turn, runtime: Run) -> Turn:
    intent, situation, chat = state["intent"], state["situation"], state["chat"]
    pending = chat.pending
    if _spoils_the_cart(state):
        return {"next": "preview"}
    if diet := _only_a_diet(state):
        note = texts.DIET_NOTED[diet]
        if situation.cart:
            return {"next": "preview", "note": texts.sentences(note, texts.CART_FITS)}
        return {"next": "respond", "text": texts.sentences(note, texts.SAVE_IT, texts.WHAT_TO_EAT)}
    match intent.action:
        case Action.AGREE:
            if pending and pending.waiting is not Waiting.ANSWER:
                return _accept(state, pending)
            if chat.about_order and not situation.cart:
                return LATE_YES
            if chat.shown:
                return _accept(state, Pending(waiting=Waiting.CHOICE))
            return {"next": "preview" if situation.cart else "chat"}
        case Action.DECLINE:
            return await _decline(runtime, pending)
        case Action.ABOUT:
            meant = dishes_meant(state["cart"], chat, intent)
            return {"next": "about" if meant else "chat"}
        case Action.VIEW_CART if not situation.cart:
            # An empty cart is a good moment for a few ideas.
            nothing = TurnIntent(action=Action.ORDER)
            fresh = replace(situation, already_asked=False)
            ideas = await consider(runtime.context.shop, nothing, fresh)
            ideas = replace(ideas, text=f"Your cart is empty. {ideas.text}")
            return {"next": "ask", "decision": ideas, "intent": nothing}
        case Action.VIEW_CART:
            return {"next": "respond", "text": texts.cart(state["cart"])}
        case Action.CANCEL if pending and pending.waiting is Waiting.ORDER:
            return await _decline(runtime, pending)
        case Action.TRACK | Action.CHAT if _asks_about_the_preview(state):
            note = texts.HOW_LONG.format(state["cart"]["eta_minutes"])
            return {"next": "preview", "note": note}
        case Action.TRACK | Action.CANCEL:
            return {"next": "order_ops"}
        case Action.CHAT:
            return {"next": "chat"}

    offered = pending is not None and pending.waiting in (Waiting.CHOICE, Waiting.NEW_CART)
    if pending and offered and intent.action is Action.EDIT and not intent.target:
        if kind_of_edit(intent) is Edit.QUANTITY and begins_with_yes(state["message"]):
            # "Yes, make it two" is about the offer, not about what is in the cart.
            return _accept(state, pending)
    named = _one_of(chat.shown, intent)
    if named and pending and pending.waiting is Waiting.ORDER and _is_instead(state):
        # Genie showed its pick next to others, and the user prefers one of those.
        quantity = intent.quantity or situation.cart[0].quantity
        chosen = intent.model_copy(update={"quantity": quantity})
        return {"next": "take", "choice": named, "replace_cart": True, "intent": chosen}
    if named and intent.action is Action.ORDER:
        return {"next": "take", "choice": named}
    if not named and intent.action is Action.ORDER:
        intent = by_name(chat.shown, intent, pending.quantity if pending and offered else None)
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


def _spoils_the_cart(state: Turn) -> bool:
    """ "Wait, I'm allergic to dairy" can make the cart unsafe, whatever a model takes it for. Then
    Genie first asks to take the dish out. A message that says what to do instead is followed, and
    `preview` checks the cart again."""
    intent, cart = state["intent"], state["situation"].cart
    # With several dishes, an edit that names none does not say which one has to go.
    is_unclear = intent.action is Action.EDIT and not intent.target and len(cart) > 1
    says_a_rule = intent.avoid or state["said_diet"]
    if not says_a_rule or (intent.action in SAYS_WHAT_TO_DO and not is_unclear):
        return False
    unsafe = [
        Line(dish_id, name) for dish_id, name, _ in unsafe_dishes(state["cart"], state["situation"])
    ]
    wants_other = intent.action is Action.ORDER and intent.dish is not None
    return bool(unsafe) and not (wants_other and not matching_lines(intent.dish, unsafe))


def _only_a_diet(state: Turn) -> DietName | None:
    """ "I'm jain today" or "no onion no garlic please" asks for no dish. Whatever a model takes it
    for, nothing is added to a cart that fits, and nothing in it is swapped."""
    intent, said = state["intent"], state["said_diet"]
    wants_food = intent.names_food or intent.restaurant or intent.also or intent.target
    wants_more = (
        intent.has_limits or intent.light or intent.cheaper or intent.quantity or intent.avoid
    )
    if not said or wants_food or wants_more or intent.edit is Edit.REMOVE:
        return None
    # "Something jain" is a wish, with a cart and without one.
    is_wish = intent.action in (Action.ORDER, Action.EDIT) and names_any_food(state["message"])
    is_other = intent.action in (Action.TRACK, Action.CANCEL, Action.VIEW_CART)
    has_cart = bool(state["situation"].cart)
    starts_an_order = intent.action in (Action.ORDER, Action.EDIT) and not has_cart
    return None if is_wish or is_other or starts_an_order else said


SAYS_WHAT_TO_DO = (Action.EDIT, Action.DECLINE, Action.TRACK, Action.CANCEL)


def _asks_about_the_preview(state: Turn) -> bool:
    """ "How long will it take?" is about the order that is still open, unless there is an earlier
    one that it could be about."""
    chat = state["chat"]
    is_open = chat.pending is not None and chat.pending.waiting is Waiting.ORDER
    return is_open and chat.placed is None and asks_how_long(state["message"])


def _is_instead(state: Turn) -> bool:
    """Is a dish that the user names now meant instead of the pick, which is all there is?"""
    cart, shown = state["situation"].cart, state["chat"].shown
    is_only_pick = len(cart) == 1 and bool(shown) and cart[0].dish_id == shown[0].dish_id
    edits = state["intent"].action is Action.EDIT and kind_of_edit(state["intent"]) is Edit.SWAP
    return is_only_pick and (
        edits or (state["intent"].action is Action.ORDER and not is_adding(state["message"]))
    )


def _one_of(shown: Sequence[Option], intent: TurnIntent) -> Option | None:
    """The offered dish that the user names, by itself or by its restaurant. With a new limit it
    has to be checked again, so then it is an ordinary request."""
    if intent.diet or intent.avoid or intent.has_limits or intent.cuisine or intent.light:
        return None
    if intent.restaurant:
        place = words(intent.restaurant)
        shown = [option for option in shown if words(option.restaurant) == place]
        if not intent.dish:
            return shown[0] if len(shown) == 1 else None
    if not intent.dish:
        return None
    lines = matching_lines(intent.dish, [Line(option.dish_id, option.dish) for option in shown])
    return next((o for o in shown if [o.dish_id] == [line.dish_id for line in lines]), None)


def by_name(shown: Sequence[Option], intent: TurnIntent, quantity: int | None) -> TurnIntent:
    """ "The second one, if it is under 300" is checked like any other request, and no menu has a
    dish called "second one"."""
    if not intent.dish or not words(intent.dish) & PLACES.keys():
        return intent
    lines = matching_lines(intent.dish, [Line(option.dish_id, option.dish) for option in shown])
    for option in shown:
        if [option.dish_id] == [line.dish_id for line in lines]:
            meant = {"dish": option.dish, "restaurant": option.restaurant}
            return intent.model_copy(update=meant | {"quantity": intent.quantity or quantity})
    return intent


async def ask(state: Turn, runtime: Run) -> Turn:
    """Says a question or an offer, and notes what a yes to it would mean."""
    decision, intent = state["decision"], state["intent"]
    await announce(runtime, decision.kind, decision.rule, decision.reason)
    waiting = Waiting.ANSWER
    if decision.rule is Rule.OTHER_RESTAURANT:
        waiting = Waiting.NEW_CART
    elif decision.kind is Kind.OFFER and decision.options:
        waiting = Waiting.CHOICE
    pending: Pending | None = Pending(
        waiting=waiting, quantity=intent.quantity, max_total=intent.max_total
    )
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
    emit, english = runtime.context.emit, state["text"]
    if state.get("asks_about_other_city"):
        english = texts.sentences(texts.ONLY_HERE.format(state["city"]), english)
    text = in_hinglish(english) if state["memory"].language is ReplyLanguage.HINGLISH else english
    # Whatever a model wrote, no Hindi letter reaches the user.
    text = romanize(text)
    await emit("text.delta", {"text": text})
    swaps = await possible_swaps(state, runtime)
    if chips := cards.chips(state["memory"], state["cart"], swaps):
        await emit("suggestions", {"chips": [chip.model_dump() for chip in chips]})
    return {"text": text, "english": english}


NEXT = {
    "fast_path": [
        "confirm",
        "take",
        "again",
        "edit",
        "order_ops",
        "preview",
        "interpret",
        "respond",
    ],
    "policy": [
        "ask",
        "offer",
        "shop",
        "take",
        "again",
        "edit",
        "preview",
        "order_ops",
        "about",
        "chat",
        "respond",
    ],
    "about": ["preview", "respond"],
    "chat": ["ask", "offer", "respond"],
    "shop": ["preview", "respond"],
    "take": ["preview", "respond"],
    "again": ["preview", "respond"],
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
    graph.add_node("again", order_again)
    graph.add_node("edit", edit)
    graph.add_node("preview", preview)
    graph.add_node("confirm", confirm)
    graph.add_node("order_ops", order_ops)
    graph.add_node("about", about)
    graph.add_node("chat", chat)
    graph.add_node("respond", respond)

    graph.add_edge(START, "load")
    graph.add_edge("load", "fast_path")
    graph.add_edge("interpret", "policy")
    for name, targets in NEXT.items():
        graph.add_conditional_edges(name, lambda state: state["next"], targets)
    for name in ("ask", "offer", "preview", "order_ops"):
        graph.add_edge(name, "respond")
    graph.add_edge("respond", END)
    return graph.compile()
