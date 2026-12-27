"""What Genie remembers between two messages, stored as JSON in `chat_sessions.state`."""

from collections.abc import Iterable
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel

from app.agent.intent import DietName
from app.agent.lookup import Option
from app.domain.profile_words import parse_allergens
from app.domain.vocabulary import PaymentMethod, ReplyLanguage

MAX_UNKNOWN_ALLERGENS = 10


class Waiting(StrEnum):
    """What a "yes" would mean now."""

    # Place the order. The only one that spends money.
    ORDER = "order"
    # Take the first of the dishes that Genie offered.
    CHOICE = "choice"
    # Give up the cart for a dish from another restaurant.
    NEW_CART = "new_cart"
    # Give up the cart for the usual, or for the last order.
    AGAIN = "again"
    # Take out dishes that the user must not have.
    REMOVE = "remove"
    # Cancel an order that was already placed.
    CANCEL = "cancel"
    # Nothing. Genie asked for something that a yes does not answer.
    ANSWER = "answer"


class Again(StrEnum):
    """What the user wants once more."""

    USUAL = "usual"
    LAST = "last"


class Pending(BaseModel):
    """What Genie's last message asked. It is gone after the next message, whatever that says."""

    waiting: Waiting
    confirmation_id: str | None = None
    # For an order over the budget or over 2,000 rupees: the user has said yes once.
    is_second: bool = False
    order_id: str | None = None
    dish_ids: list[str] = []
    again: Again | None = None
    quantity: int | None = None
    # The limit said with the request that this question is about.
    max_total: int | None = None


class ChatState(BaseModel):
    pending: Pending | None = None
    # Of the last answer. "Yes" and "make it two" do not change it.
    language: Literal[ReplyLanguage.ENGLISH, ReplyLanguage.HINGLISH] = ReplyLanguage.ENGLISH
    # The dishes that Genie's last message named.
    shown: list[Option] = []
    # Allergens named in this conversation. They apply until it ends.
    avoid: list[str] = []
    # The strictest diet stated in this conversation, such as "I'm jain today". It applies until
    # the conversation ends, and nothing said later can loosen it.
    stated_diet: DietName | None = None
    # Limits of the request that filled the cart. A swap has to keep them.
    diet: DietName | None = None
    max_total: int | None = None
    # The same limit, but it outlives an edit. "Make it two" may pass it, and then Genie says so.
    said_limit: int | None = None
    # Chosen for this order. Without it, the one from the profile is used.
    payment_method: PaymentMethod | None = None
    # The confirmation of the last order, so that a second press of the button is understood.
    placed: str | None = None
    # Genie's last message was about an order that is already placed. A "yes" or an "okay" to
    # that is answered with its status, and never with a guess of a model.
    about_order: bool = False

    def also_avoiding(self, words: Iterable[str]) -> list[str]:
        known, unknown = parse_allergens([*self.avoid, *words])
        return [*known, *unknown[:MAX_UNKNOWN_ALLERGENS]]
