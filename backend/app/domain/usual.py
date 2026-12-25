"""What somebody usually orders, worked out from the orders they got delivered."""

from collections import Counter
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass

from app.domain.taste import Taste

# Once is not a habit.
AT_LEAST = 2


@dataclass(frozen=True)
class PastOrder:
    restaurant_id: str
    # Dish id to quantity.
    dishes: Mapping[str, int]


def usual_of(
    orders: Sequence[PastOrder], can_have: Collection[str], taste: Taste
) -> tuple[str, dict[str, int]] | None:
    """A restaurant, and its dishes with their usual quantities. `orders` are newest first, and
    `can_have` are the dishes that the user could order right now.

    The restaurant is the one with the dish that was ordered most often. A dish the user likes
    counts once more, and what they dislike is left out. With equal counts the newest one wins."""
    places: dict[str, list[PastOrder]] = {}
    for order in orders:
        if taste.place_rank(order.restaurant_id) <= 0:
            places.setdefault(order.restaurant_id, []).append(order)

    best: tuple[int, str, dict[str, int]] | None = None
    for restaurant_id, there in places.items():
        times = Counter(
            dish_id
            for order in there
            for dish_id in order.dishes
            if dish_id in can_have and taste.dish_rank(dish_id) <= 0
        )
        often = {dish_id: count for dish_id, count in times.items() if count >= AT_LEAST}
        if not often:
            continue
        top = max(often, key=lambda dish_id: often[dish_id] - taste.dish_rank(dish_id))
        score = often[top] - taste.dish_rank(top)
        if best is None or score > best[0]:
            # The dish itself, and what comes with it at least every second time.
            usual = [d for d, count in often.items() if d == top or count * 2 >= len(there)]
            best = score, restaurant_id, {dish_id: _quantity(there, dish_id) for dish_id in usual}
    return best and (best[1], best[2])


def _quantity(orders: Sequence[PastOrder], dish_id: str) -> int:
    """The most common one, or the newest of the most common ones."""
    counts = Counter(order.dishes[dish_id] for order in orders if dish_id in order.dishes)
    return counts.most_common(1)[0][0]
