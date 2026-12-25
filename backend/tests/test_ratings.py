"""Rating an order, and what a rating changes. New users must see no difference at all."""

import asyncio
from typing import Any
from uuid import UUID

import httpx2
import pytest
from sqlalchemy import select

from app.db.engine import Database
from app.db.models import DishRating, Order, OrderRating, Profile
from app.domain.menu_search import base_name
from app.services.catalog import BrowseInput, get_menu, search_restaurants
from app.services.checkout import place_order, preview_order
from app.services.errors import ServiceError
from app.services.orders import (
    OrderView,
    RatingInput,
    cancel_order,
    follow_order,
    list_orders,
    rate_order,
    track_order,
)
from tests.test_accounts import new_email, sign_up
from tests.test_cart import change
from tests.test_catalog import BY_ID, DISHES, search, user
from tests.test_checkout import DOSA
from tests.test_isolation import delivered_order_of_b

pytestmark = pytest.mark.anyio


async def delivered(database: Database, user_id: UUID, **dishes: int) -> OrderView:
    """An order that has arrived: at this speed a delivery takes less than a tenth of a second."""
    for dish_id, quantity in dishes.items():
        await change(database, user_id, dish_id, quantity=quantity)
    preview = await preview_order(database, user_id)
    result = await place_order(database, user_id, preview.confirmation_id, sim_speed=30_000)
    if result.order is None:
        again = result.confirmation_id
        assert again is not None
        result = await place_order(database, user_id, again, sim_speed=30_000)
    assert result.order is not None
    await asyncio.sleep(0.15)
    return result.order


async def refused(call: Any) -> str:
    with pytest.raises(ServiceError) as error:
        await call
    return error.value.code


async def rate(
    database: Database, user_id: UUID, order: OrderView, stars: int, **dishes: Any
) -> OrderView:
    data = RatingInput(stars=stars, dishes=dishes)
    return await rate_order(database, user_id, order.id, data)


# --- Saving -------------------------------------------------------------------------------


async def test_a_rating_is_saved_and_can_be_changed(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 1})
    seen = await track_order(database, user_id, order.id)
    assert (seen.can_rate, seen.rating) == (True, None)

    rated = await rate(database, user_id, order, 4, **{DOSA: "up"})
    assert rated.rating is not None
    assert (rated.rating.stars, rated.rating.dishes) == (4, {DOSA: "up"})
    # The same everywhere an order is shown.
    [listed] = (await list_orders(database, user_id)).orders
    assert listed == await track_order(database, user_id, order.id)
    assert [view.rating async for view in follow_order(database, user_id, order.id)] == [
        rated.rating
    ]
    assert listed.rating == rated.rating

    # A new rating replaces the whole old one, so a thumb can be taken back.
    changed = await rate(database, user_id, order, 2)
    assert changed.rating is not None
    assert (changed.rating.stars, changed.rating.dishes) == (2, {})
    async with database.for_user(user_id) as session:
        assert len((await session.scalars(select(OrderRating))).all()) == 1
        assert (await session.scalars(select(DishRating))).all() == []


async def test_only_a_delivered_order_can_be_rated(database: Database) -> None:
    user_id = await user(database)
    await change(database, user_id, DOSA)
    preview = await preview_order(database, user_id)
    placed = await place_order(database, user_id, preview.confirmation_id, sim_speed=1)
    assert placed.order is not None and not placed.order.can_rate
    assert await refused(rate(database, user_id, placed.order, 5)) == "CANNOT_RATE"
    cancelled = await cancel_order(database, user_id, placed.order.id)
    assert not cancelled.can_rate
    assert await refused(rate(database, user_id, cancelled, 5)) == "CANNOT_RATE"


async def test_only_dishes_of_the_order_can_be_rated(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 1})
    other = next(row["id"] for row in DISHES if row["id"] != DOSA)
    wrong = rate(database, user_id, order, 5, **{other: "up"})
    assert await refused(wrong) == "INVALID_ARGUMENT"
    # Nothing of a refused rating is kept.
    assert (await track_order(database, user_id, order.id)).rating is None


async def test_two_ratings_at_once_leave_one(database: Database) -> None:
    user_id = await user(database)
    order = await delivered(database, user_id, **{DOSA: 1})
    votes = ["up", "down", "up", "down"]
    async with asyncio.TaskGroup() as tasks:
        # All four have to wait here, so that they really start at the same time.
        async with database.for_user(user_id) as session:
            await session.get_one(Order, order.id, with_for_update=True)
            for stars, vote in enumerate(votes, 1):
                tasks.create_task(rate(database, user_id, order, stars, **{DOSA: vote}))
            await asyncio.sleep(0.3)
    seen = (await track_order(database, user_id, order.id)).rating
    assert seen is not None
    assert seen.dishes == {DOSA: votes[seen.stars - 1]}


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"stars": 0},
        {"stars": 6},
        {"stars": 4.5},
        {"stars": 4, "dishes": {DOSA: "maybe"}},
        {"stars": 4, "comment": "nice"},
    ],
)
async def test_the_route_refuses_what_is_no_rating(
    client: httpx2.AsyncClient, database: Database, body: dict[str, Any]
) -> None:
    await sign_up(client, new_email())
    reply = await client.put("/api/orders/x/rating", json=body)
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")


async def test_the_route(client: httpx2.AsyncClient, database: Database) -> None:
    await sign_up(client, new_email(), diet="veg", allergens=[], budget=None)
    order_id = await delivered_order_of_b(client, database)
    body = {"stars": 5, "dishes": {DOSA: "up"}}
    reply = await client.put(f"/api/orders/{order_id}/rating", json=body)
    assert (reply.status_code, reply.json()["rating"]) == (200, body)


# --- What it changes ----------------------------------------------------------------------


async def test_the_users_own_rating_stands_next_to_the_public_one(database: Database) -> None:
    user_id = await user(database)
    first = await delivered(database, user_id, **{DOSA: 1})
    second = await delivered(database, user_id, **{DOSA: 1})
    await rate(database, user_id, first, 5, **{DOSA: "down"})
    await rate(database, user_id, second, 2, **{DOSA: "up"})
    place_id = first.restaurant.id
    menu = await get_menu(database, user_id, place_id)
    assert menu.restaurant.rating == BY_ID[place_id]["rating"]
    assert menu.restaurant.your_rating == 3.5
    # The vote of the newer order counts.
    votes = {dish.id: dish.your_vote for dish in menu.dishes}
    assert votes.pop(DOSA) == "up"
    assert set(votes.values()) == {None}

    found = await search_restaurants(database, user_id, BrowseInput())
    ratings = {place.id: place.your_rating for place in found.restaurants}
    assert ratings.pop(place_id) == 3.5
    assert set(ratings.values()) == {None}
    # Nobody else sees it.
    other = await get_menu(database, await user(database), place_id)
    assert other.restaurant.your_rating is None
    assert {dish.your_vote for dish in other.dishes} == {None}


async def first_two_of_one_name(database: Database, user_id: UUID) -> tuple[str, list[Any]]:
    """A search whose first two places sell the same dish, so that both fit equally well."""
    for name in ("masala dosa", "idli sambar", "veg biryani", "dal makhani"):
        places = (await search(database, user_id, query=name, limit=10)).restaurants
        tops = [place.matching_dishes[0].name.split(" (")[0] for place in places]
        if len(places) > 1 and tops[0] == tops[1]:
            return name, places
    raise AssertionError("no such search")


async def test_what_the_user_likes_comes_first_among_equals(database: Database) -> None:
    user_id = await user(database)
    name, before = await first_two_of_one_name(database, user_id)
    liked = before[1].matching_dishes[0]
    order = await delivered(database, user_id, **{liked.id: 1})
    await rate(database, user_id, order, 3, **{liked.id: "up"})
    after = (await search(database, user_id, query=name, limit=10)).restaurants
    assert [place.id for place in after][:2] == [before[1].id, before[0].id]
    # Nothing is hidden, and no other place has moved.
    assert [place.id for place in after][2:] == [place.id for place in before][2:]

    # Other ways to sort are not touched.
    for sort in ("rating", "price", "eta"):
        new = await user(database)
        mine = await search(database, user_id, query=name, limit=10, sort=sort)
        theirs = await search(database, new, query=name, limit=10, sort=sort)
        assert [p.id for p in mine.restaurants] == [p.id for p in theirs.restaurants]


async def test_what_the_user_dislikes_comes_last_among_equals(database: Database) -> None:
    user_id = await user(database)
    name, before = await first_two_of_one_name(database, user_id)
    bad = before[0].matching_dishes[0]
    order = await delivered(database, user_id, **{bad.id: 1})
    await rate(database, user_id, order, 3, **{bad.id: "down"})
    after = (await search(database, user_id, query=name, limit=10)).restaurants
    # The same restaurant may still come first, but with another of its dishes.
    assert after[0].matching_dishes[0].id != bad.id
    assert after[0].matching_dishes[0].name.split(" (")[0] == bad.name.split(" (")[0]
    assert {place.id for place in after} == {place.id for place in before}


async def test_a_well_rated_restaurant_comes_first_among_equals(database: Database) -> None:
    user_id = await user(database)
    name, before = await first_two_of_one_name(database, user_id)
    second = before[1]
    order = await delivered(database, user_id, **{second.matching_dishes[0].id: 1})
    await rate(database, user_id, order, 3)
    same = (await search(database, user_id, query=name, limit=10)).restaurants
    assert same[0].id == before[0].id
    await rate(database, user_id, order, 4)
    after = (await search(database, user_id, query=name, limit=10)).restaurants
    assert after[0].id == second.id


async def test_a_better_match_stays_before_a_liked_dish(database: Database) -> None:
    """ "Masala dosa" means a masala dosa, however much somebody likes the Mysore one."""
    user_id = await user(database)
    before = (await search(database, user_id, query="masala dosa", limit=10)).restaurants
    # A place that sells both.
    exact = {p.id for p in before if p.matching_dishes[0].name.startswith("Masala Dosa")}
    [mysore, *_] = [
        row["id"] for row in DISHES if "Mysore" in row["name"] and row["restaurant_id"] in exact
    ]
    order = await delivered(database, user_id, **{mysore: 1})
    await rate(database, user_id, order, 3, **{mysore: "up"})
    after = (await search(database, user_id, query="masala dosa", limit=10)).restaurants
    assert [p.id for p in after] == [p.id for p in before]
    assert [p.matching_dishes[0].id for p in after] == [p.matching_dishes[0].id for p in before]


async def test_of_two_sizes_the_liked_one_comes_first(database: Database) -> None:
    user_id = await user(database)
    places = (await search(database, user_id, query="masala dosa", limit=10)).restaurants
    [(place_id, second), *_] = [
        (place.id, dish)
        for place in places
        for dish in place.matching_dishes[1:]
        if base_name(dish.name) == base_name(place.matching_dishes[0].name)
    ]
    order = await delivered(database, user_id, **{second.id: 1})
    await rate(database, user_id, order, 3, **{second.id: "up"})
    after = (await search(database, user_id, query="masala dosa", limit=10)).restaurants
    [there] = [place for place in after if place.id == place_id]
    assert there.matching_dishes[0].id == second.id


async def test_liking_a_dish_does_not_loosen_a_food_rule(database: Database) -> None:
    user_id = await user(database, diet="nonveg")
    meat = next(
        row
        for row in DISHES
        if row["veg_type"] == "nonveg"
        and BY_ID[row["restaurant_id"]]["city"] == "Bengaluru"
        and BY_ID[row["restaurant_id"]]["is_open"]
    )
    order = await delivered(database, user_id, **{meat["id"]: 1})
    await rate(database, user_id, order, 5, **{meat["id"]: "up"})
    async with database.for_user(user_id) as session:
        (await session.get_one(Profile, user_id)).diet = "veg"
    found = await search_restaurants(database, user_id, BrowseInput(query=meat["name"]))
    assert meat["id"] not in {d.id for p in found.restaurants for d in p.matching_dishes}
    [dish] = [
        d
        for d in (await get_menu(database, user_id, meat["restaurant_id"])).dishes
        if d.id == meat["id"]
    ]
    assert (dish.your_vote, dish.orderable) == ("up", False)
