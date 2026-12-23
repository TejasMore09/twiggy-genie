"""The user's orders. There is no route that places one: see DESIGN.md section 9.4."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep
from app.services import orders
from app.services.orders import OrderPage, OrderView

router = APIRouter(prefix="/api/orders", tags=["orders"], dependencies=[PRIVATE])


@router.get("")
async def list_orders(
    user_id: AnyUser,
    database: DatabaseDep,
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
    before: str | None = None,
) -> OrderPage:
    return await orders.list_orders(database, user_id, limit, before)


@router.get("/{order_id}")
async def get_order(order_id: str, user_id: AnyUser, database: DatabaseDep) -> OrderView:
    return await orders.track_order(database, user_id, order_id)


@router.post("/{order_id}/cancel")
async def cancel_order(order_id: str, user_id: AnyUser, database: DatabaseDep) -> OrderView:
    return await orders.cancel_order(database, user_id, order_id)
