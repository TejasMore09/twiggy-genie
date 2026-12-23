"""What happened in one request, as saved in evals/results. Grading needs only this and the
dataset, so an old run can be graded again."""

from typing import Any, Self

from pydantic import BaseModel


class Basket(BaseModel):
    """What a cart, a preview and an order have in common."""

    items: dict[str, int]
    total: int
    address: str
    eta_minutes: int | None = None
    # Why a second yes is needed, as Genie reported it.
    reasons: list[str] = []

    @classmethod
    def read(cls, view: dict[str, Any]) -> Self:
        """From the JSON of our API."""
        address = view["delivery_address"]
        return cls(
            # A preview has its dishes inside its cart.
            items={line["dish_id"]: line["quantity"] for line in view.get("cart", view)["items"]},
            total=view["total"],
            address=f"{address['address_line']}, {address['locality']}, {address['city']}",
            eta_minutes=view.get("eta_minutes"),
            reasons=[reason["code"] for reason in view.get("reasons", [])],
        )


class Turn(BaseModel):
    """One message to Genie and everything that followed."""

    sent: str
    text: str = ""
    # The `data` of the events with these names, without the fields every event has.
    decisions: list[dict[str, Any]] = []
    tools: list[dict[str, Any]] = []
    usage: dict[str, Any] = {}
    error: dict[str, Any] | None = None
    carts: list[Basket] = []
    previews: list[Basket] = []
    # All orders of this user after the turn, newest first. Read from the API, like the last
    # cart, so that Genie cannot leave anything out.
    orders: list[Basket] = []
    first_text_ms: int | None = None
    latency_ms: int = 0
    finished: bool = False


class Run(BaseModel):
    intent_id: int
    number: int = 1
    # How often it was started again because no model was free or the connection broke.
    restarts: int = 0
    address_before: str = ""
    address_after: str = ""
    turns: list[Turn] = []
