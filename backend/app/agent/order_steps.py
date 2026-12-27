"""The nodes that deal with orders. No model takes part in any of them."""

from collections.abc import Callable, Mapping, Sequence
from typing import Any

from app.agent import texts
from app.agent.approval import asks_to_cancel, is_yes
from app.agent.diet_said import suits
from app.agent.intent import Action, Situation
from app.agent.policy import to_you
from app.agent.state import Pending, Waiting
from app.agent.toolbox import NOT_SAID_DIET
from app.agent.turn import Run, Turn, announce, remember
from app.domain.profile_words import parse_allergens
from app.services.errors import ServiceError


def approved_confirmation(state: Turn) -> str | None:
    """The gate: the confirmation that the user approves with this message, if any.

    Genie's previous message must have shown this very preview, and the user must have typed
    an approval or pressed its button. No model is asked."""
    pending = state["chat"].pending
    if pending is None or pending.waiting is not Waiting.ORDER:
        return None
    if button := state["button"]:
        approved = button.confirmation_id == pending.confirmation_id
    else:
        approved = is_yes(state["message"])
    return pending.confirmation_id if approved else None


def allergens_said(row: Mapping[str, Any], avoid: Sequence[str]) -> list[str]:
    """What this dish contains of the allergens that the user named in the chat."""
    contained = set(parse_allergens(avoid)[0]) & set(row["allergens"])
    return sorted(name.replace("_", " ") for name in contained)


def unsafe_dishes(cart: Mapping[str, Any], situation: Situation) -> list[tuple[str, str, str]]:
    """Id, name and reason of each dish in the cart that the user must not have.

    The tools know the saved rules. Only Genie knows an allergen or a diet that was said in the
    chat."""
    found = []
    for row in cart["items"]:
        reasons = [to_you(notice["message"]) for notice in row["blocked_reasons"]]
        names = ", ".join(allergens_said(row, situation.avoid))
        # The tools may have said it already.
        if names and not any(reason.startswith(f"Contains {names},") for reason in reasons):
            reasons.append(f"Contains {names}, which you asked me to avoid.")
        breaks_saved = any(n["code"] == "DIET_CONFLICT" for n in row["blocked_reasons"])
        if not breaks_saved and not suits(row, situation.diet):
            reasons.append(NOT_SAID_DIET[situation.diet])
        if reasons:
            found.append((row["dish_id"], row["name"], " ".join(dict.fromkeys(reasons))))
    return found


async def preview(state: Turn, runtime: Run) -> Turn:
    note, avoid = state["note"], state["situation"].avoid
    if unsafe := unsafe_dishes(state["cart"], state["situation"]):
        waiting = Pending(waiting=Waiting.REMOVE, dish_ids=[dish_id for dish_id, _, _ in unsafe])
        text = texts.not_for_you([(name, reason) for _, name, reason in unsafe])
        memory = remember(state, pending=waiting)
        return {"text": texts.sentences(note, text), "memory": memory}
    wanted: dict[str, Any] = {
        "max_total": state["limit"],
        "offer_code": state.get("offer_code"),
        "payment_method": state["memory"].payment_method,
    }
    given = {name: value for name, value in wanted.items() if value is not None}
    try:
        view = await runtime.context.shop.call("preview_order", **given)
    except ServiceError as error:
        return {"text": texts.sentences(note, texts.problem(error))}
    if "offer_code" in given:
        note = texts.sentences(note, texts.offer_changed(view["cart"]))
        await runtime.context.emit("cart.updated", {"cart": view["cart"]})
    await runtime.context.emit("preview", {"preview": view | {"stage": 1}})
    unknown = texts.cannot_track_what(parse_allergens(avoid)[1])
    above = _above_the_limit(state, view["total"])
    is_big = view["needs_second_confirmation"]
    big = texts.how_much(view["cart"]["items"], view["total"]) if is_big else ""
    waiting = Pending(waiting=Waiting.ORDER, confirmation_id=view["confirmation_id"])
    return {
        "text": texts.sentences(
            note, above, big, unknown, "" if note == texts.SAY_YES else texts.SHALL_I
        ),
        # With the offer that was just used, so that it is not suggested again.
        "cart": view["cart"],
        "memory": remember(state, pending=waiting),
    }


def _above_the_limit(state: Turn, total: int) -> str:
    """Said once, by the message that takes the cart over a limit the user named earlier."""
    said = state["memory"].said_limit
    if said is None or not state["total_before"] <= said < total:
        return ""
    return texts.ABOVE_LIMIT.format(texts.rupees(total), texts.rupees(said))


async def confirm(state: Turn, runtime: Run) -> Turn:
    """The only place that orders. It asks the gate itself and does not trust the edge."""
    confirmation_id = approved_confirmation(state)
    if confirmation_id is None:
        raise RuntimeError("An order needs the user's approval")
    if unsafe_dishes(state["cart"], state["situation"]):
        # The tools would not refuse this, because they do not know what was said in the chat.
        return {"next": "preview"}
    tools, emit = runtime.context.shop, runtime.context.emit
    await announce(runtime, "confirm", "CONFIRM", "The user approved this preview.")
    try:
        result = await tools.call("place_order", confirmation_id=confirmation_id)
    except ServiceError as error:
        if error.code in ("CART_CHANGED", "CONFIRMATION_EXPIRED", "CONFIRMATION_INVALID"):
            # Nothing was ordered, and the user gets to see what is true now.
            return {"next": "preview", "note": f"{to_you(error.message)} Nothing was ordered."}
        return {"next": "respond", "text": texts.problem(error)}
    if result["status"] == "placed":
        await emit("order.updated", {"order": result["order"]})
        await emit("cart.updated", {"cart": await tools.call("view_cart")})
        return {
            "next": "respond",
            "text": texts.placed(result),
            "memory": remember(
                state,
                placed=confirmation_id,
                about_order=True,
                diet=None,
                max_total=None,
                said_limit=None,
                payment_method=None,
            ),
        }
    # Approved, but this order needs a second yes. The same card is shown with the new id.
    cart = state["cart"]
    fields = ("confirmation_id", "expires_at", "total", "reasons", "payment_method")
    again = {name: result[name] for name in fields}
    kept = {name: cart[name] for name in ("eta_minutes", "delivery_address")}
    second = {"stage": 2, "needs_second_confirmation": False, "message": texts.ASK_AGAIN}
    await emit("preview", {"preview": {"cart": cart} | again | kept | second})
    waiting = Pending(
        waiting=Waiting.ORDER, confirmation_id=result["confirmation_id"], is_second=True
    )
    return {
        "next": "respond",
        "text": texts.ask_again(cart, result),
        "memory": remember(state, pending=waiting),
    }


async def order_ops(state: Turn, runtime: Run) -> Turn:
    """Tracking and cancelling an order that was placed."""
    if state.get("is_late_yes"):
        return await order_facts(state, runtime, texts.already_placed)
    tools, emit, pending = runtime.context.shop, runtime.context.emit, state["chat"].pending
    is_clear = is_yes(state["message"]) or asks_to_cancel(state["message"])
    agreed = pending.order_id if pending and is_clear else None
    try:
        order = await tools.call("track_order", **({"order_id": agreed} if agreed else {}))
        wants_to_cancel = "intent" not in state or state["intent"].action is not Action.TRACK
        if wants_to_cancel and order["can_cancel"]:
            if not agreed and not asks_to_cancel(state["message"]):
                waiting = Pending(waiting=Waiting.CANCEL, order_id=order["id"])
                question = f"Shall I cancel your order from {order['restaurant']['name']}?"
                return {"text": question, "memory": remember(state, pending=waiting)}
            order = await tools.call("cancel_order", order_id=order["id"])
    except ServiceError as error:
        return {"text": texts.problem(error)}
    await emit("order.updated", {"order": order})
    text = texts.order_status(order)
    if wants_to_cancel and order["status"] != "CANCELLED":
        text += " It can't be cancelled any more."
    return {"text": text, "memory": remember(state, about_order=True)}


async def order_facts(
    state: Turn, runtime: Run, say: Callable[[Mapping[str, Any]], str] = texts.order_status
) -> Turn:
    """The latest order as it is now, in our own words and with its card."""
    try:
        order = await runtime.context.shop.call("track_order")
    except ServiceError as error:
        return {"text": texts.problem(error)}
    await runtime.context.emit("order.updated", {"order": order})
    return {"text": say(order), "memory": remember(state, about_order=True)}
