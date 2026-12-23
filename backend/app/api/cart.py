"""The user's cart."""

from fastapi import APIRouter

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep
from app.services import cart
from app.services.cart import CartChange, CartView

router = APIRouter(prefix="/api/cart", tags=["cart"], dependencies=[PRIVATE])


@router.get("")
async def view_cart(user_id: AnyUser, database: DatabaseDep) -> CartView:
    return await cart.view_cart(database, user_id)


@router.post("/items")
async def change_cart(data: CartChange, user_id: AnyUser, database: DatabaseDep) -> CartView:
    """Add, set, remove or swap a dish. Returns the whole cart."""
    return await cart.change_cart(database, user_id, data)
