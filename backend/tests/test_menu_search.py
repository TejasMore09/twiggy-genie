import pytest

from app.domain.dish_names import CUISINES, DISH_NAMES, SAME_WORD
from app.domain.menu_search import (
    base_name,
    correct_spelling,
    dish_in,
    in_our_spelling,
    same_name,
    slips,
    words,
)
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
        ("dosai", "dosa"),
        ("thosai", "dosa"),
        ("masaala", "masala"),
        ("panir", "paneer"),
        ("sambhar", "sambar"),
        ("wada", "vada"),
        ("jamoon", "jamun"),
        ("khichadi", "khichdi"),
        ("szechwan", "schezwan"),
        ("muttan", "mutton"),
        ("poori", "puri"),
        ("makhni", "makhani"),
        ("thaali", "thali"),
        # Only the edit distance finds these two.
        ("idil", "idli"),
        ("hyderabadee", "hyderabadi"),
    ],
)
def test_common_misspellings(typed: str, meant: str) -> None:
    assert correct_spelling(words(typed), MENU_WORDS) == {meant}


@pytest.mark.parametrize(
    "other",
    [
        "pizza",
        "burger",
        "pasta",
        "sushi",
        "kadhi",
        "chai",
        "roti",
        "momos",
        "kebab",
        "tikki",
        "cheese",
        "naan",
        "rajma",
        "poha",
        "kheer",
        "korma",
        "kofta",
        "uttapam",
        "samosa",
        "sandwich",
        "pineapple",
        "chickpea",
    ],
)
def test_other_dishes_are_not_mistaken_for_ours(other: str) -> None:
    assert correct_spelling(words(other), MENU_WORDS) == words(other)


@pytest.mark.parametrize(
    ("typed", "meant"),
    [
        ("masaledosa", "masala dosa"),
        ("MasalaDosa", "masala dosa"),
        ("vadapav", "vada pav"),
        ("gulabjamun", "gulab jamun"),
        ("roganjosh", "rogan josh"),
        ("southindian food", "south indian food"),
        ("chicken biriyani", "chicken biryani"),
        # Left as it was typed.
        ("Dal Makhani (Large)", "Dal Makhani (Large)"),
        ("Pizza", "Pizza"),
        ("palak panner", "palak paneer"),
    ],
)
def test_the_name_in_our_spelling(typed: str, meant: str) -> None:
    assert in_our_spelling(typed) == meant
    assert correct_spelling(words(typed)) == words(meant)


def test_a_city_without_the_dish_still_knows_its_name() -> None:
    """Nobody sells biryani in Bengaluru. A search there must not turn it into something else."""
    assert correct_spelling(words("biriyani"), ["dosa", "paneer"]) == {"biryani"}
    assert correct_spelling(words("manchurain"), ["dosa", "paneer"]) == {"manchurian"}


@pytest.mark.parametrize(
    ("typed", "meant", "count"),
    [("dosa", "dosa", 0), ("idil", "idli", 1), ("paner", "paneer", 1), ("kadhi", "kathi", 1),
     ("roti", "", 4), ("biryanee", "biryani", 2), ("cheese", "chinese", 2)],
)  # fmt: skip
def test_the_edit_distance(typed: str, meant: str, count: int) -> None:
    assert slips(typed, meant) == slips(meant, typed) == count


def test_the_list_of_names_is_the_menu() -> None:
    names = {base_name(row["name"]).removesuffix(" (Coastal)") for row in DISHES}
    assert names == set(DISH_NAMES)
    assert {row["cuisine"] for row in RESTAURANTS} == set(CUISINES)
    # Every other spelling leads to a word that is there, and is not one itself.
    assert set(SAME_WORD.values()) <= MENU_WORDS
    assert not SAME_WORD.keys() & MENU_WORDS


@pytest.mark.parametrize("name", DISH_NAMES)
def test_every_dish_is_found_in_a_message(name: str) -> None:
    assert dish_in(f"do you have any {name.lower()} today?") == name
    if name.count(" ") == 1:
        assert dish_in(f"{name.replace(' ', '')} hai kya") == name


@pytest.mark.parametrize(
    "message",
    ["which other restaurants are open now?", "what is the price of delivery?", "hi my friend",
     "bhai kuch teekha khana hai", "do you have palak paneer?", "a pizza please"],
)  # fmt: skip
def test_no_dish_is_read_into_other_messages(message: str) -> None:
    assert dish_in(message) is None


def test_names() -> None:
    assert base_name("Dal Makhani (Large)") == "Dal Makhani"
    assert base_name("Veg Thali (Coastal) (Combo)") == "Veg Thali (Coastal)"
    assert same_name(" dosa  junction 7", "Dosa Junction 7")
    assert not same_name("biryani", "Biryani Hub 70")
