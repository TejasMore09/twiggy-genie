import pytest

from app.domain.eta import distance_km, eta_minutes, travel_minutes
from app.domain.places import CITY_CENTRE, LOCALITIES, Place
from app.domain.vocabulary import City
from app.seed import load_rows

BENGALURU = LOCALITIES[City.BENGALURU][CITY_CENTRE]


def test_distance_against_known_values() -> None:
    # One degree of latitude is 111.19 km everywhere.
    assert distance_km(Place(0, 0), Place(1, 0)) == pytest.approx(111.19, abs=0.01)
    # Bengaluru to Chennai is about 290 km in a straight line.
    chennai = LOCALITIES[City.CHENNAI][CITY_CENTRE]
    assert distance_km(BENGALURU, chennai) == pytest.approx(290, abs=2)
    assert distance_km(chennai, BENGALURU) == distance_km(BENGALURU, chennai)


def test_worked_example_from_the_design() -> None:
    restaurants, dishes = load_rows()
    r085 = next(row for row in restaurants if row["id"] == "R085")
    dosa = next(row for row in dishes if row["id"] == "D2114")
    assert dosa["restaurant_id"] == "R085"
    travel = travel_minutes(Place(r085["lat"], r085["lng"]), BENGALURU)
    assert travel == 6
    assert eta_minutes([dosa["prep_minutes"]], travel) == 18


def test_travel_is_rounded_up_to_whole_minutes() -> None:
    assert travel_minutes(BENGALURU, BENGALURU) == 0
    # About 11 metres.
    assert travel_minutes(BENGALURU, Place(BENGALURU.lat + 0.0001, BENGALURU.lng)) == 1


def test_only_the_slowest_dish_counts() -> None:
    assert eta_minutes([10, 25, 15], 6) == 31


def test_every_restaurant_can_reach_every_locality_in_its_city() -> None:
    """A wrong coordinate in the data or in our list would show up as a very long ride."""
    for row in load_rows()[0]:
        for place in LOCALITIES[row["city"]].values():
            assert travel_minutes(Place(row["lat"], row["lng"]), place) <= 60
