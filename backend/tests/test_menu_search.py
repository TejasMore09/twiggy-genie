import pytest

from app.domain.menu_search import base_name, correct_spelling, same_name, words
from app.seed import load_rows

RESTAURANTS, DISHES = load_rows()
MENU_WORDS = frozenset().union(
    *(words(row["name"]) for row in DISHES), *(words(row["cuisine"]) for row in RESTAURANTS)
)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("10 Paneer Biryanis", {"paneer", "biryani"}),
        ("some Chinese food please", {"chinese"}),
        ("sweets", {"dessert"}),
        ("Chocolate Brownies", {"chocolate", "brownie"}),
        ("  ", set()),
        ("बिरयानी", None),
    ],
)
def test_words(text: str, expected: set[str] | None) -> None:
    if expected is None:
        # Not understood, but it must not look like an empty query, which matches everything.
        assert words(text)
    else:
        assert words(text) == expected


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("biriyani", "biryani"),
        ("briyani", "biryani"),
        ("panner", "paneer"),
        ("noodels", "noodle"),
        ("chiken", "chicken"),
        ("manchurain", "manchurian"),
    ],
)
def test_common_misspellings(typed: str, meant: str) -> None:
    assert correct_spelling(words(typed), MENU_WORDS) == {meant}


@pytest.mark.parametrize(
    "other", ["pizza", "burger", "pasta", "sushi", "kadhi", "chai", "roti", "momos", "kebab"]
)
def test_other_dishes_are_not_mistaken_for_ours(other: str) -> None:
    assert correct_spelling(words(other), MENU_WORDS) == words(other)


def test_names() -> None:
    assert base_name("Dal Makhani (Large)") == "Dal Makhani"
    assert base_name("Veg Thali (Coastal) (Combo)") == "Veg Thali (Coastal)"
    assert same_name(" dosa  junction 7", "Dosa Junction 7")
    assert not same_name("biryani", "Biryani Hub 70")
