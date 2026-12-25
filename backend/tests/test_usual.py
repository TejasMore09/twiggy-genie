"""What counts as "the usual", with short made-up histories. The newest order comes first."""

import pytest

from app.domain.taste import NO_TASTE, Taste, Vote
from app.domain.usual import PastOrder, usual_of

ALL = {"dosa", "vada", "coffee", "pizza", "cake"}


def at(place: str, **dishes: int) -> PastOrder:
    return PastOrder(place, dishes)


DOSA = at("A", dosa=1)
PIZZA = at("B", pizza=2)


@pytest.mark.parametrize(
    ("orders", "usual"),
    [
        ([], None),
        # Once is not a habit, and neither are two different dishes.
        ([DOSA], None),
        ([at("A", dosa=1), at("A", vada=1)], None),
        ([DOSA, DOSA], ("A", {"dosa": 1})),
        # The dish that was ordered most often wins, then the newest one.
        ([PIZZA, PIZZA, DOSA, DOSA, DOSA], ("A", {"dosa": 1})),
        ([PIZZA, DOSA, DOSA, PIZZA], ("B", {"pizza": 2})),
        # What comes with it every second time belongs to it, and a single coffee does not.
        ([at("A", dosa=1, vada=2)] * 2 + [DOSA, DOSA], ("A", {"dosa": 1, "vada": 2})),
        ([at("A", dosa=1, vada=2)] * 2 + [DOSA] * 3, ("A", {"dosa": 1})),
        ([at("A", dosa=1, coffee=1), DOSA], ("A", {"dosa": 1})),
        # The most common quantity, and with a tie the newest.
        ([at("A", dosa=5), at("A", dosa=2), at("A", dosa=2)], ("A", {"dosa": 2})),
        ([at("A", dosa=5), at("A", dosa=2)], ("A", {"dosa": 5})),
    ],
)
def test_the_usual(orders: list[PastOrder], usual: object) -> None:
    assert usual_of(orders, ALL, NO_TASTE) == usual


def test_only_what_can_be_had_now() -> None:
    orders = [DOSA] * 3 + [PIZZA] * 2
    assert usual_of(orders, ALL - {"dosa"}, NO_TASTE) == ("B", {"pizza": 2})
    assert usual_of(orders, set(), NO_TASTE) is None


def test_ratings_decide_too() -> None:
    orders = [DOSA] * 3 + [PIZZA] * 3
    assert usual_of(orders, ALL, NO_TASTE) == ("A", {"dosa": 1})
    # A liked dish counts once more, and a disliked one or a bad place does not count at all.
    assert usual_of(orders, ALL, Taste({"pizza": Vote.UP})) == ("B", {"pizza": 2})
    assert usual_of(orders, ALL, Taste({"dosa": Vote.DOWN})) == ("B", {"pizza": 2})
    assert usual_of([DOSA] * 5, ALL, Taste({"dosa": Vote.DOWN})) is None
    assert usual_of(orders, ALL, Taste({}, {"A": 2.0})) == ("B", {"pizza": 2})
    assert usual_of(orders, ALL, Taste({}, {"A": 2.1})) == ("A", {"dosa": 1})


def test_ranks_without_and_with_an_opinion() -> None:
    assert (NO_TASTE.dish_rank("dosa"), NO_TASTE.place_rank("A")) == (0, 0)
    taste = Taste({"dosa": Vote.UP, "vada": Vote.DOWN}, {"A": 4.0, "B": 3.0, "C": 2.0})
    assert [taste.dish_rank(dish) for dish in ("dosa", "pizza", "vada")] == [-1, 0, 1]
    assert [taste.place_rank(place) for place in "ABC"] == [-1, 0, 1]
