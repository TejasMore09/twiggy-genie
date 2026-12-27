"""What travels through the graph during one turn."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from langgraph.runtime import Runtime
from pydantic import BaseModel

from app.agent.events import Emit, WatchedShop
from app.agent.intent import DietName, Line, Situation, TurnIntent
from app.agent.llm.client import LlmTurn
from app.agent.lookup import Option
from app.agent.policy import Decision
from app.agent.state import Again, ChatState
from app.domain.vocabulary import PaymentMethod

# In `shop` and in `chat`.
MAX_MODEL_CALLS = 3


class Button(BaseModel):
    """Pressed instead of typing. Without an id it only asks for the preview."""

    confirmation_id: str | None = None
    # Chosen on the checkout page.
    payment_method: PaymentMethod | None = None


@dataclass(frozen=True)
class Context:
    """What the nodes work with. It is not part of the state."""

    shop: WatchedShop
    llm: LlmTurn
    emit: Emit


class Turn(TypedDict, total=False):
    # What came in.
    message: str
    button: Button | None
    chat: ChatState
    history: Sequence[tuple[Literal["User", "Genie"], str]]
    # City, diet, allergens and budget. Never the name or the address.
    facts: str
    city: str
    # What the nodes find out.
    cart: Mapping[str, Any]
    situation: Situation
    intent: TurnIntent
    # The diet that this very message states.
    said_diet: DietName | None
    decision: Decision
    choice: Option
    replace_cart: bool
    again: Again
    # The offer to use in the preview, or "none" to take it off.
    offer_code: str
    # A "yes" that comes after the order was placed.
    is_late_yes: bool
    # Said before the main text, such as what Genie assumed.
    note: str
    # What the cart cost before this message.
    total_before: int
    # The most the cart may cost after this request.
    limit: int | None
    next: str
    # The user lives in one city and asks for food in another one.
    asks_about_other_city: bool
    # What comes out.
    text: str
    # Before it was said in Hinglish, for the voice that only speaks English.
    english: str
    memory: ChatState


type Run = Runtime[Context]


def cart_lines(cart: Mapping[str, Any]) -> list[Line]:
    return [Line(row["dish_id"], row["name"], row["quantity"]) for row in cart["items"]]


async def announce(run: Run, kind: str, rule: str, reason: str) -> None:
    await run.context.emit("decision", {"kind": kind, "rule": rule, "reason": reason})


def remember(state: Turn, **changes: Any) -> ChatState:
    return state["memory"].model_copy(update=changes)
