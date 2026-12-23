"""The cart: what may go in, what it costs, and what happens when several things change it."""

import asyncio
import random
from typing import Any
from uuid import UUID

import httpx2
import pytest
from sqlalchemy import func, select, update

from app.api.errors import STATUS
from app.db.engine import Database
from app.db.models import Cart, Profile
from app.services.cart import CartChange, CartView, change_cart, quantities_after, view_cart
from app.services.errors import ServiceError
from tests.test_accounts import new_email, sign_up
from tests.test_catalog import BY_ID, CLOSED, DISHES, EATS, allergens, eta, user
from tests.test_tokens import create_token

pytestmark = pytest.mark.anyio

DISH = {dish["id"]: dish for dish in DISHES}


def pick(restaurant_id: str, **wanted: Any) -> list[str]:
    """Ids of a restaurant's dishes with these values."""
    return [
        dish["id"]
        for dish in DISHES
        if dish["restaurant_id"] == restaurant_id
        and all(dish[key] == value for key, value in wanted.items())
    ]


# Two open street food restaurants in Bengaluru, each with and without dairy, and one in Pune.
HERE, NEARBY = "R037", "R061"
ELSEWHERE = next(
    place["id"] for place in BY_ID.values() if place["city"] == "Pune" and place["is_open"]
)


async def change(database: Database, user_id: UUID, dish_id: str, **values: Any) -> CartView:
    return await change_cart(database, user_id, CartChange(dish_id=dish_id, **values))


async def refused(database: Database, user_id: UUID, dish_id: str, **values: Any) -> ServiceError:
    """The error, after checking that the refused change left the cart exactly as it was."""
    before = await view_cart(database, user_id)
    with pytest.raises(ServiceError) as error:
        await change(database, user_id, dish_id, **values)
    after = await view_cart(database, user_id)
    assert (after.restaurant, after.items) == (before.restaurant, before.items)
    return error.value


def contents(cart: CartView) -> dict[str, int]:
    return {item.dish_id: item.quantity for item in cart.items}


# --- Quantities ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        ({"dish_id": "C"}, {"A": 2, "B": 1, "C": 1}),
        ({"dish_id": "A"}, {"A": 3, "B": 1}),
        ({"dish_id": "A", "quantity": 48}, {"A": 50, "B": 1}),
        ({"dish_id": "A", "quantity": 49}, "INVALID_QUANTITY"),
        ({"dish_id": "A", "quantity": 0}, "INVALID_QUANTITY"),
        ({"dish_id": "A", "quantity": -1}, "INVALID_QUANTITY"),
        ({"dish_id": "A", "mode": "set", "quantity": 5}, {"A": 5, "B": 1}),
        ({"dish_id": "A", "mode": "set", "quantity": 0}, {"B": 1}),
        ({"dish_id": "C", "mode": "set", "quantity": 0}, {"A": 2, "B": 1}),
        ({"dish_id": "A", "mode": "set", "quantity": 51}, "INVALID_QUANTITY"),
        ({"dish_id": "A", "mode": "set", "quantity": -1}, "INVALID_QUANTITY"),
        # A swap keeps the quantity unless another one is given.
        ({"dish_id": "C", "replace_dish_id": "A"}, {"B": 1, "C": 2}),
        ({"dish_id": "C", "replace_dish_id": "A", "quantity": 1}, {"B": 1, "C": 1}),
        ({"dish_id": "B", "replace_dish_id": "A"}, {"B": 3}),
        ({"dish_id": "B", "replace_dish_id": "A", "mode": "set"}, {"B": 2}),
        ({"dish_id": "A", "replace_dish_id": "A"}, {"A": 2, "B": 1}),
        ({"dish_id": "C", "replace_dish_id": "D"}, "DISH_NOT_IN_CART"),
        (
            {"dish_id": "C", "replace_dish_id": "A", "mode": "set", "quantity": 0},
            "INVALID_QUANTITY",
        ),
        ({"dish_id": "C", "replace_cart": True}, {"C": 1}),
        ({"dish_id": "A", "replace_cart": True}, {"A": 1}),
        ({"dish_id": "C", "replace_cart": True, "replace_dish_id": "A"}, "INVALID_ARGUMENT"),
    ],
)
def test_quantities(values: dict[str, Any], expected: dict[str, int] | str) -> None:
    before = {"A": 2, "B": 1}
    if isinstance(expected, str):
        with pytest.raises(ServiceError) as error:
            quantities_after(before, CartChange(**values))
        assert error.value.code == expected
    else:
        assert quantities_after(before, CartChange(**values)) == expected
    assert before == {"A": 2, "B": 1}


async def test_random_changes_agree_with_the_provided_files(database: Database) -> None:
    """Every reply is compared with a dict and the raw files."""
    choose = random.Random(5)  # noqa: S311 - the same changes on every run
    counts = {"changed": 0, "refused": 0}
    for diet in EATS:
        profile = {"diet": diet, "allergens": ["dairy"], "city": "Bengaluru", "budget": 700}
        user_id = await user(database, **profile)
        cart: dict[str, int] = {}
        for _ in range(60):
            dish = DISH[choose.choice(pick(HERE))]
            allowed = EATS[diet](dish) and "dairy" not in allergens(dish)
            quantity = choose.choice([0, 1, 1, 2, 3])
            if allowed or quantity == 0:
                reply = await change(database, user_id, dish["id"], mode="set", quantity=quantity)
                cart[dish["id"]] = quantity
                cart = {dish_id: count for dish_id, count in cart.items() if count}
                counts["changed"] += 1
            else:
                await refused(database, user_id, dish["id"], quantity=quantity)
                reply = await view_cart(database, user_id)
                counts["refused"] += 1

            total = sum(DISH[dish_id]["price"] * count for dish_id, count in cart.items())
            assert contents(reply) == cart
            assert reply.total == sum(item.line_total for item in reply.items) == total
            assert reply.eta_minutes == max((eta(DISH[key]) for key in cart), default=None)
            codes = ["HIGH_VALUE"] * (total > 2000) + ["OVER_BUDGET"] * (total > 700)
            assert [warning.code for warning in reply.warnings] == codes
            assert (reply.restaurant.id if reply.restaurant else None) == (HERE if cart else None)
    assert min(counts.values()) >= 40, counts


# --- What may go in -----------------------------------------------------------------------


async def test_every_forbidden_dish_is_refused(database: Database) -> None:
    """All dishes of three restaurants, for each diet and for each allergen."""
    refusals = 0
    for diet, allergen in [("veg", "peanut"), ("jain", "gluten"), ("eggetarian", "soy")]:
        user_id = await user(database, diet=diet, allergens=[allergen])
        for restaurant_id in (HERE, NEARBY, "R007"):
            for dish_id in pick(restaurant_id):
                conflict = allergen in allergens(DISH[dish_id])
                if conflict or not EATS[diet](DISH[dish_id]):
                    error = await refused(database, user_id, dish_id)
                    assert error.code == ("ALLERGEN_CONFLICT" if conflict else "DIET_CONFLICT")
                    refusals += 1
                else:
                    await change(database, user_id, dish_id, replace_cart=True)
    assert refusals >= 30


async def test_limits_stated_in_the_request(database: Database) -> None:
    user_id = await user(database)
    dairy = next(dish for dish in pick(HERE) if "dairy" in DISH[dish]["allergens"])
    plain = next(dish for dish in pick(HERE) if "dairy" not in DISH[dish]["allergens"])
    error = await refused(database, user_id, dairy, exclude_allergens=["milk"])
    assert error.code == "ALLERGEN_CONFLICT"

    # A dish that was already there is marked, and an untracked allergen is mentioned.
    await change(database, user_id, dairy)
    cart = await change(database, user_id, plain, exclude_allergens=["milk", "sesame"])
    marked = {item.dish_id: [reason.code for reason in item.blocked_reasons] for item in cart.items}
    assert marked == {dairy: ["ALLERGEN_CONFLICT"], plain: []}
    assert "UNVERIFIED_ALLERGEN" in [warning.code for warning in cart.warnings]


async def test_closed_restaurants(database: Database) -> None:
    for closed_id in CLOSED:
        user_id = await user(database, city=BY_ID[closed_id]["city"])
        assert (await refused(database, user_id, pick(closed_id)[0])).code == "RESTAURANT_CLOSED"


async def test_other_city_is_added_with_a_warning(database: Database) -> None:
    cart = await change(database, await user(database), pick(ELSEWHERE)[0])
    assert cart.eta_minutes is None
    assert cart.warnings[0].code == "OUT_OF_DELIVERY_AREA"


async def test_unknown_dish(database: Database) -> None:
    user_id = await user(database)
    for dish_id in ("D9999", "", "R001", "D0001 "):
        assert (await refused(database, user_id, dish_id)).code == "DISH_NOT_FOUND"


async def test_one_restaurant_per_cart(database: Database) -> None:
    user_id = await user(database, allergens=["dairy"])
    ours = [dish for dish in pick(HERE) if "dairy" not in allergens(DISH[dish])]
    theirs = [dish for dish in pick(NEARBY) if "dairy" not in allergens(DISH[dish])]
    forbidden = next(dish for dish in pick(NEARBY) if "dairy" in allergens(DISH[dish]))
    await change(database, user_id, ours[0], quantity=2)
    await change(database, user_id, ours[1])

    error = await refused(database, user_id, theirs[0])
    assert error.code == "CART_RESTAURANT_CONFLICT"
    assert "replace_cart=true" in error.hint
    # Nobody is asked to empty the cart for a dish they cannot have.
    assert (await refused(database, user_id, forbidden)).code == "ALLERGEN_CONFLICT"
    error = await refused(database, user_id, forbidden, replace_cart=True)
    assert error.code == "ALLERGEN_CONFLICT"
    # Swapping one of two dishes would still mix restaurants.
    error = await refused(database, user_id, theirs[0], replace_dish_id=ours[0])
    assert error.code == "CART_RESTAURANT_CONFLICT"

    cart = await change(database, user_id, theirs[0], replace_cart=True)
    assert contents(cart) == {theirs[0]: 1}
    assert cart.restaurant is not None and cart.restaurant.id == NEARBY
    # With a single dish in the cart, a swap may change the restaurant.
    cart = await change(database, user_id, ours[0], replace_dish_id=theirs[0])
    assert cart.restaurant is not None and cart.restaurant.id == HERE


async def test_swap(database: Database) -> None:
    user_id = await user(database, allergens=["dairy"])
    allowed = [dish for dish in pick(HERE) if "dairy" not in allergens(DISH[dish])]
    forbidden = next(dish for dish in pick(HERE) if "dairy" in allergens(DISH[dish]))
    await change(database, user_id, allowed[0], quantity=3)
    error = await refused(database, user_id, forbidden, replace_dish_id=allowed[0])
    assert error.code == "ALLERGEN_CONFLICT"
    cart = await change(database, user_id, allowed[1], replace_dish_id=allowed[0])
    assert contents(cart) == {allowed[1]: 3}


async def test_profile_change_marks_a_dish_that_can_then_only_be_removed(
    database: Database,
) -> None:
    user_id = await user(database)
    dairy = next(dish for dish in pick(HERE) if "dairy" in DISH[dish]["allergens"])
    await change(database, user_id, dairy, quantity=3)
    async with database.for_user(user_id) as session:
        await session.execute(update(Profile).values(allergens=["dairy"]))

    cart = await view_cart(database, user_id)
    assert [reason.code for reason in cart.items[0].blocked_reasons] == ["ALLERGEN_CONFLICT"]
    assert (await refused(database, user_id, dairy)).code == "ALLERGEN_CONFLICT"
    error = await refused(database, user_id, dairy, mode="set", quantity=1)
    assert error.code == "ALLERGEN_CONFLICT"
    cart = await change(database, user_id, dairy, mode="set", quantity=0)
    assert (cart.items, cart.restaurant, cart.total, cart.warnings) == ([], None, 0, [])


# --- One cart per user --------------------------------------------------------------------


async def count_carts(database: Database, user_id: UUID) -> int:
    async with database.for_user(user_id) as session:
        return await session.scalar(select(func.count()).select_from(Cart)) or 0


async def test_looking_at_an_empty_cart_creates_nothing(database: Database) -> None:
    user_id = await user(database, budget=400)
    cart = await view_cart(database, user_id)
    assert (cart.cart_id, cart.restaurant, cart.items, cart.total) == (None, None, [], 0)
    assert (cart.budget, cart.currency, cart.eta_minutes) == (400, "INR", None)
    assert await count_carts(database, user_id) == 0


async def test_parallel_changes_are_all_counted(database: Database) -> None:
    user_id = await user(database)
    dishes = pick(HERE)[:2]
    await asyncio.gather(*(change(database, user_id, dishes[i % 2]) for i in range(20)))
    cart = await view_cart(database, user_id)
    assert contents(cart) == dict.fromkeys(dishes, 10)
    assert await count_carts(database, user_id) == 1


async def test_carts_are_separate(database: Database) -> None:
    one, two = await user(database), await user(database)
    await change(database, one, pick(HERE)[0])
    assert (await view_cart(database, two)).items == []
    await change(database, two, pick(NEARBY)[0])
    assert contents(await view_cart(database, one)) == {pick(HERE)[0]: 1}


async def test_an_ordered_cart_is_left_alone(database: Database) -> None:
    user_id = await user(database)
    first = await change(database, user_id, pick(HERE)[0])
    async with database.for_user(user_id) as session:
        await session.execute(update(Cart).values(status="ordered"))
    assert (await view_cart(database, user_id)).cart_id is None
    second = await change(database, user_id, pick(NEARBY)[0])
    assert second.cart_id != first.cart_id
    assert contents(second) == {pick(NEARBY)[0]: 1}


# --- Over HTTP ----------------------------------------------------------------------------


async def test_routes(client: httpx2.AsyncClient) -> None:
    assert (await client.get("/api/cart")).status_code == 401
    assert (await client.post("/api/cart/items", json={"dish_id": "D0001"})).status_code == 401
    await sign_up(client, new_email(), diet="nonveg", allergens=[], budget=None)
    dish_id = pick(HERE)[0]

    added = await client.post("/api/cart/items", json={"dish_id": dish_id, "quantity": 2})
    assert added.status_code == 200, added.text
    assert added.headers["cache-control"] == "no-store"
    seen = await client.get("/api/cart")
    assert seen.json() == added.json()
    assert seen.json()["items"][0]["line_total"] == 2 * DISH[dish_id]["price"]
    assert seen.json()["delivery_address"]["city"] == "Bengaluru"

    # Another website cannot use the cookie, but an API token works without one.
    foreign = {"Origin": "https://evil.example"}
    body = {"dish_id": dish_id}
    assert (await client.post("/api/cart/items", json=body, headers=foreign)).status_code == 403
    token = (await create_token(client))["token"]
    client.cookies.clear()
    bearer = foreign | {"Authorization": f"Bearer {token}"}
    again = await client.post("/api/cart/items", json=body, headers=bearer)
    assert again.json()["items"][0]["quantity"] == 3


@pytest.mark.parametrize(
    ("body", "status", "code"),
    [
        ({}, 422, "INVALID_ARGUMENT"),
        ({"dish_id": "D0001", "qty": 2}, 422, "INVALID_ARGUMENT"),
        ({"dish_id": "D0001", "quantity": 1.5}, 422, "INVALID_ARGUMENT"),
        ({"dish_id": "D0001", "quantity": 10**30}, 422, "INVALID_QUANTITY"),
        ({"dish_id": "D9999"}, 404, "DISH_NOT_FOUND"),
        # Postgres cannot store this character.
        ({"dish_id": "D0001\x00"}, 422, "INVALID_ARGUMENT"),
        ({"dish_id": "D0001", "replace_dish_id": "D0001\x00"}, 404, "DISH_NOT_IN_CART"),
    ],
)
async def test_bad_requests(
    client: httpx2.AsyncClient, body: dict[str, Any], status: int, code: str
) -> None:
    await sign_up(client, new_email(), diet="nonveg", allergens=[])
    reply = await client.post("/api/cart/items", json=body)
    assert (reply.status_code, reply.json()["code"]) == (status, code)


async def test_every_error_has_a_status() -> None:
    codes = {error.__dict__.get("code") for error in ServiceError.__subclasses__()} - {None}
    assert codes <= set(STATUS)
