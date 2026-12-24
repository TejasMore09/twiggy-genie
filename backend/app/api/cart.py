"""The user's cart."""

from typing import Annotated

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep
from app.services import cart
from app.services.cart import CartChange, CartView

router = APIRouter(prefix="/api/cart", tags=["cart"], dependencies=[PRIVATE])


class OfferChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # None takes the offer off.
    code: Annotated[str | None, Field(max_length=40)]


@router.get("")
async def view_cart(user_id: AnyUser, database: DatabaseDep) -> CartView:
    return await cart.view_cart(database, user_id)


@router.post("/items")
async def change_cart(data: CartChange, user_id: AnyUser, database: DatabaseDep) -> CartView:
    """Add, set, remove or swap a dish. Returns the whole cart."""
    return await cart.change_cart(database, user_id, data)


@router.put("/offer")
async def set_offer(data: OfferChoice, user_id: AnyUser, database: DatabaseDep) -> CartView:
    """Use one of the offers that the cart lists, or none."""
    return await cart.set_offer(database, user_id, data.code)
