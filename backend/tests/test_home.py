"""The home page. What it offers is compared with the provided files."""

from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest
from sqlalchemy import update

from app.db.engine import Database
from app.db.models import Profile
from app.domain.day_part import INDIA, DayPart, day_part
from app.domain.places import LOCALITIES
from app.domain.vocabulary import City
from app.services import home
from app.services.catalog import BrowseInput, search_restaurants
from app.services.home import SUGGESTIONS, FilterValues, HomeView, get_home
from app.services.orders import cancel_order
from tests.test_accounts import new_email, sign_up
from tests.test_catalog import BY_ID, CENTRES, EATS, RESTAURANTS, expected, user
from tests.test_checkout import DOSA, owner, set_open
from tests.test_orders import order_dosa
from tests.test_ratings import delivered, rate

__all__ = ["owner"]

pytestmark = pytest.mark.anyio

IDLI, CHICKEN = "D2102", "D2121"

# Written down again here, so a label cannot promise something else than the search does.
CHIPS: dict[str, FilterValues] = {
    "Under ₹299": {"max_price": 299},
    "25 min or less": {"max_eta_minutes": 25},
    "Rated 4.5 or higher": {"min_rating": 4.5},
    "Veg dishes": {"veg_only": True},
    "Jain": {"jain_only": True},
    "Low spice": {"max_spice": 1},
    "With an offer": {"has_offer": True},
}


@pytest.mark.parametrize(
    ("utc", "part"),
    [
        ("2026-12-24T23:29", DayPart.LATE_NIGHT),
        ("2026-12-24T23:30", DayPart.MORNING),
        ("2026-12-25T05:29", DayPart.MORNING),
        ("2026-12-25T05:30", DayPart.LUNCH),
        ("2026-12-25T10:29", DayPart.LUNCH),
        ("2026-12-25T10:30", DayPart.SNACK),
        ("2026-12-25T13:29", DayPart.SNACK),
        ("2026-12-25T13:30", DayPart.DINNER),
        ("2026-12-25T17:29", DayPart.DINNER),
        ("2026-12-25T17:30", DayPart.LATE_NIGHT),
        ("2026-12-25T18:30", DayPart.LATE_NIGHT),
    ],
)
def test_the_parts_of_the_day_begin_by_indian_time(utc: str, part: DayPart) -> None:
    assert day_part(datetime.fromisoformat(utc).replace(tzinfo=UTC)) is part


@pytest.mark.parametrize("city", CENTRES)
@pytest.mark.parametrize("diet", EATS)
async def test_chips_and_cuisines_agree_with_the_provided_files(
    database: Database, city: str, diet: str
) -> None:
    profile = {"city": city, "diet": diet, "allergens": ["dairy", "gluten"]}
    view = await get_home(database, await user(database, **profile))

    shown = {chip.label for chip in view.chips}
    assert all(chip.filters == CHIPS[chip.label] for chip in view.chips)
    useless = {"veg": {"Veg dishes"}, "jain": {"Veg dishes", "Jain"}}.get(diet, set())
    for label, filters in CHIPS.items():
        assert (label in shown) == (bool(expected(profile, filters)) and label not in useless)

    names = sorted({row["cuisine"] for row in RESTAURANTS})
    searches = [(name, {"cuisine": name}) for name in names]
    searches += [(name, {"query": name}) for name in ("Dosa", "Thali", "Noodles")]
    counts = {name: len(expected(profile, filters)) for name, filters in searches}
    assert {row.label: row.restaurant_count for row in view.cuisines} == {
        name: count for name, count in counts.items() if count
    }


async def test_every_chip_and_cuisine_opens_the_same_number_in_explore(database: Database) -> None:
    user_id = await user(database, city="Mumbai", diet="eggetarian", allergens=["soy"])
    view = await get_home(database, user_id)
    assert len(view.chips) >= 5
    for chip in view.chips:
        found = await search_restaurants(
            database, user_id, BrowseInput.model_validate(chip.filters)
        )
        assert found.total_restaurants > 0
    for row in view.cuisines:
        data = BrowseInput.model_validate(row.filters)
        found = await search_restaurants(database, user_id, data)
        assert found.total_restaurants == row.restaurant_count


async def at(
    database: Database, monkeypatch: pytest.MonkeyPatch, hour: int, **who: str
) -> HomeView:
    """The home page at this hour in India."""
    now = datetime(2026, 12, 25, hour, tzinfo=INDIA)
    monkeypatch.setattr(home, "utc_now", lambda: now.astimezone(UTC))
    return await get_home(database, await user(database, **who))


@pytest.mark.parametrize("city", CENTRES)
@pytest.mark.parametrize("diet", EATS)
async def test_there_is_an_idea_for_every_part_of_the_day(
    database: Database, monkeypatch: pytest.MonkeyPatch, city: str, diet: str
) -> None:
    for part, hour in zip(DayPart, (8, 12, 17, 20, 1), strict=True):
        view = await at(database, monkeypatch, hour, city=city, diet=diet)
        assert view.day_part is part
        profile = {"city": city, "diet": diet, "allergens": []}
        ideas = SUGGESTIONS[part]
        possible = [label for label, filters in ideas if expected(profile, plain(filters))]
        assert view.suggestion is not None
        assert view.suggestion.label == possible[0]


def plain(filters: FilterValues) -> FilterValues:
    """The second version of the search looks for the whole text, so without "Dum" in between."""
    is_biryani = filters.get("query") == "veg biryani"
    return filters | {"query": "Veg Dum Biryani"} if is_biryani else filters


async def test_a_chip_that_finds_nothing_is_left_out(database: Database) -> None:
    """From this suburb, no restaurant is near enough for 25 minutes."""
    malad = LOCALITIES[City.MUMBAI]["Malad"]
    where = {"city": "Mumbai", "locality": "Malad", "lat": malad.lat, "lng": malad.lng}
    view = await get_home(database, await user(database, **where))
    assert {chip.label for chip in view.chips} == CHIPS.keys() - {"25 min or less"}


async def test_nothing_is_offered_that_cannot_be_had(database: Database) -> None:
    everything = ["dairy", "egg", "fish", "gluten", "peanut", "shellfish", "soy", "tree_nut"]
    view = await get_home(database, await user(database, diet="jain", allergens=everything))
    profile = {"city": "Bengaluru", "diet": "jain", "allergens": everything}
    assert {row.label for row in view.cuisines if "cuisine" in row.filters} == {
        BY_ID[place]["cuisine"] for place in expected(profile, {})
    }


async def test_the_route(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/home")).status_code == 401
    await sign_up(client, new_email())
    reply = await client.get("/api/home")
    assert reply.status_code == 200
    assert reply.headers["cache-control"] == "no-store"
    assert reply.json()["greeting"]


# --- Orders that have arrived --------------------------------------------------------------


async def test_a_new_user_has_nothing_to_rate_or_repeat(database: Database) -> None:
    view = await get_home(database, await user(database))
    assert (view.to_rate, view.order_again) == (None, [])


async def test_the_last_order_is_offered_for_rating_until_it_has_one(database: Database) -> None:
    user_id = await user(database)
    first = await delivered(database, user_id, **{DOSA: 1})
    last = await delivered(database, user_id, **{IDLI: 1})
    view = await get_home(database, user_id)
    assert view.to_rate is not None and view.to_rate.id == last.id
    await rate(database, user_id, last, 4)
    # The one before is never brought up again.
    view = await get_home(database, user_id)
    assert view.to_rate is None
    assert [order.id for order in view.order_again] == [last.id, first.id]


async def test_an_order_on_its_way_or_cancelled_is_not_offered(database: Database) -> None:
    user_id = await user(database)
    await order_dosa(database, user_id)
    cancelled = await order_dosa(database, user_id)
    await cancel_order(database, user_id, cancelled.id)
    view = await get_home(database, user_id)
    assert (view.to_rate, view.order_again) == (None, [])


async def test_each_selection_comes_once_and_at_most_three(database: Database) -> None:
    user_id = await user(database)
    for dishes in ({DOSA: 1, IDLI: 1}, {DOSA: 1}, {DOSA: 2}, {IDLI: 1}, {IDLI: 1}):
        await delivered(database, user_id, **dishes)
    view = await get_home(database, user_id)
    assert [
        {line.dish_id: line.quantity for line in order.items} for order in view.order_again
    ] == [{IDLI: 1}, {DOSA: 2}, {DOSA: 1}]


async def test_only_what_can_be_ordered_again_now(database: Database, owner: Any) -> None:
    user_id = await user(database)
    await delivered(database, user_id, **{CHICKEN: 1})
    both = await delivered(database, user_id, **{CHICKEN: 1, DOSA: 1})
    async with database.for_user(user_id) as session:
        await session.execute(update(Profile).values(diet="veg"))
    # One dish of this order still fits.
    view = await get_home(database, user_id)
    assert [order.id for order in view.order_again] == [both.id]
    await owner(set_open(False))
    assert (await get_home(database, user_id)).order_again == []


async def test_nobody_sees_the_orders_of_another(database: Database) -> None:
    await delivered(database, await user(database), **{DOSA: 1})
    view = await get_home(database, await user(database))
    assert (view.to_rate, view.order_again) == (None, [])
