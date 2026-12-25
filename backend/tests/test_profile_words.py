import pytest

from app.domain.places import CITY_CENTRE, LOCALITIES
from app.domain.profile_words import parse_allergens, parse_city, parse_diet, parse_phone
from app.domain.vocabulary import Allergen, City, Diet


@pytest.mark.parametrize(
    ("text", "diet"),
    [
        ("veg", Diet.VEG),
        ("Vegetarian", Diet.VEG),
        ("non-veg", Diet.NONVEG),
        ("nonveg", Diet.NONVEG),
        ("Non_Vegetarian", Diet.NONVEG),
        ("eggetarian", Diet.EGGETARIAN),
        (" JAIN ", Diet.JAIN),
    ],
)
def test_diets(text: str, diet: Diet) -> None:
    assert parse_diet(text) == diet


@pytest.mark.parametrize("text", ["vegan", "", "anything"])
def test_unknown_diet_lists_the_choices(text: str) -> None:
    with pytest.raises(ValueError, match="Use one of: veg, eggetarian, jain, nonveg"):
        parse_diet(text)


@pytest.mark.parametrize(("text", "city"), [("bangalore", "Bengaluru"), ("PUNE", "Pune")])
def test_cities(text: str, city: str) -> None:
    assert parse_city(text) == city


@pytest.mark.parametrize(
    ("texts", "known", "unverified"),
    [
        ([], [], []),
        (["none", ""], [], []),
        (["Peanuts", "milk"], ["dairy", "peanut"], []),
        (["tree-nut"], ["tree_nut"], []),
        (["Tree Nuts"], ["tree_nut"], []),
        (["nuts"], ["peanut", "tree_nut"], []),
        (["seafood"], ["fish", "shellfish"], []),
        (["sesame", "Sesame", "soy"], ["soy"], ["sesame"]),
    ],
)
def test_allergens(texts: list[str], known: list[str], unverified: list[str]) -> None:
    assert parse_allergens(texts) == (known, unverified)


def test_allergens_in_hindi() -> None:
    known, unverified = parse_allergens(["मूंगफली", "doodh", "अंडा", "jhinga"])
    assert set(known) == {Allergen.PEANUT, Allergen.DAIRY, Allergen.EGG, Allergen.SHELLFISH}
    assert unverified == []


@pytest.mark.parametrize(
    "text",
    ["9123456789", "+91 91234 56789", "91-9123456789", "09123456789", "(+91) 9123456789"],
)
def test_phone(text: str) -> None:
    assert parse_phone(text) == "+919123456789"
    assert parse_phone(" ") is None


@pytest.mark.parametrize(
    "text", ["912345678", "5123456789", "+1 9123456789", "9123456789 x", "९१२३४५६७८९"]
)
def test_not_an_indian_mobile_number(text: str) -> None:
    with pytest.raises(ValueError, match="Indian mobile number"):
        parse_phone(text)


@pytest.mark.parametrize("allergen", list(Allergen))
def test_every_allergen_is_understood_by_its_own_name(allergen: Allergen) -> None:
    assert parse_allergens([allergen]) == ([allergen], [])


def test_every_locality_is_near_its_city_centre() -> None:
    """Catches a mistyped coordinate. 0.12 degrees is about 13 km."""
    assert set(LOCALITIES) == set(City)
    for places in LOCALITIES.values():
        centre = places[CITY_CENTRE]
        for place in places.values():
            assert abs(place.lat - centre.lat) < 0.12
            assert abs(place.lng - centre.lng) < 0.12
