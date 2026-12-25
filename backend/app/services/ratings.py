"""Reads what the user has rated. `services/orders.py` saves it."""

from collections.abc import Collection
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import DishRating, Order, OrderRating
from app.domain.taste import Taste, Vote


class RatingView(BaseModel):
    stars: int
    # Dish id to vote. A dish without a vote is not listed.
    dishes: dict[str, Vote]


def _vote(rating: DishRating) -> Vote:
    return Vote.UP if rating.liked else Vote.DOWN


async def ratings_of(
    session: AsyncSession, user_id: UUID, order_ids: Collection[str]
) -> dict[str, RatingView]:
    """For the orders that have a rating."""
    stars = select(OrderRating).where(
        OrderRating.user_id == user_id, OrderRating.order_id.in_(order_ids)
    )
    found = {
        row.order_id: RatingView(stars=row.stars, dishes={}) for row in await session.scalars(stars)
    }
    if found:
        votes = select(DishRating).where(
            DishRating.user_id == user_id, DishRating.order_id.in_(found)
        )
        for row in await session.scalars(votes.order_by(DishRating.dish_id)):
            found[row.order_id].dishes[row.dish_id] = _vote(row)
    return found


async def load_taste(session: AsyncSession, user_id: UUID) -> Taste:
    votes = await session.scalars(
        select(DishRating)
        .join(Order, Order.id == DishRating.order_id)
        .where(DishRating.user_id == user_id)
        # The last one stays in the dict, so the vote on the newest order counts.
        .order_by(Order.placed_at, Order.id)
    )
    stars = await session.execute(
        select(Order.restaurant_id, func.avg(OrderRating.stars))
        .join(Order, Order.id == OrderRating.order_id)
        .where(OrderRating.user_id == user_id)
        .group_by(Order.restaurant_id)
    )
    return Taste(
        votes={row.dish_id: _vote(row) for row in votes},
        stars={restaurant_id: round(float(average), 1) for restaurant_id, average in stars},
    )
