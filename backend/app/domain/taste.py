"""What the user thinks of dishes and restaurants, from their own ratings.

It only decides between things that fit equally well. It never hides a dish and never loosens a
food rule (DESIGN.md section 16.3).
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum

GOOD_FROM = 4
BAD_UP_TO = 2


class Vote(StrEnum):
    UP = "up"
    DOWN = "down"


def vote_rank(vote: Vote | None) -> int:
    """Lower is better: liked, then no opinion, then disliked."""
    return {Vote.UP: -1, None: 0, Vote.DOWN: 1}[vote]


@dataclass(frozen=True)
class Taste:
    # Dish id to the newest vote for it.
    votes: Mapping[str, Vote] = field(default_factory=dict)
    # Restaurant id to the average of the user's own stars.
    stars: Mapping[str, float] = field(default_factory=dict)

    def dish_rank(self, dish_id: str) -> int:
        return vote_rank(self.votes.get(dish_id))

    def place_rank(self, restaurant_id: str) -> int:
        """Lower is better, in the same way."""
        stars = self.stars.get(restaurant_id)
        if stars is None:
            return 0
        return -1 if stars >= GOOD_FROM else 1 if stars <= BAD_UP_TO else 0


# For everyone who has not rated anything. All ranks are 0, so nothing changes its place.
NO_TASTE = Taste()
