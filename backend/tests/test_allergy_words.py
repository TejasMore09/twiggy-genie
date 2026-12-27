"""Allergies in ordinary wording, through every door: the token endpoint, sign-up, the profile, MCP
and accounts from before 27 December 2026.

An independent review ordered a dish with peanuts for a user whose allergy was "peanut butter".
"""

from typing import Any

import httpx2
import pytest
from mcp import Client
from sqlalchemy import update

from app.config import Settings
from app.db.engine import Database
from app.db.models import Profile
from app.domain.profile_words import parse_allergens
from app.identity import acting_as
from app.mcp_server.server import create_mcp_server
from evals.dataset import DISHES, RESTAURANTS
from tests.test_accounts import CHANGE, new_email, sign_up
from tests.test_catalog import user
from tests.test_checkout import DOSA
from tests.test_mcp_http import BearerAuth
from tests.test_mcp_tools import error, ok

pytestmark = pytest.mark.anyio

NUTS = ["peanut", "tree_nut"]
# What people write, and what the menus call it.
PHRASES: dict[str, list[str]] = {
    # From the review.
    "peanut butter": ["peanut"],
    "peanut allergy": ["peanut"],
    "nut allergy": NUTS,
    "Ground nuts": ["peanut"],
    "cashewnut": ["tree_nut"],
    "dairy products": ["dairy"],
    "milk allergy": ["dairy"],
    "lactose intolerant": ["dairy"],
    "gluten intolerance": ["gluten"],
    # The rest of its table.
    "peanut": ["peanut"],
    "groundnut": ["peanut"],
    "nuts": NUTS,
    "cashew": ["tree_nut"],
    "almonds": ["tree_nut"],
    "walnut": ["tree_nut"],
    "pista": ["tree_nut"],
    "milk": ["dairy"],
    "lactose": ["dairy"],
    "paneer": ["dairy"],
    "ghee": ["dairy"],
    "curd": ["dairy"],
    "butter": ["dairy"],
    "cheese": ["dairy"],
    "wheat": ["gluten"],
    "maida": ["gluten"],
    "atta": ["gluten"],
    "eggs": ["egg"],
    "prawns": ["shellfish"],
    "shrimp": ["shellfish"],
    "crab": ["shellfish"],
    "lobster": ["shellfish"],
    "shellfish": ["shellfish"],
    "soya": ["soy"],
    "tofu": ["soy"],
    "fish": ["fish"],
    # In other forms.
    "I am allergic to peanuts": ["peanut"],
    "Cashew nuts": ["tree_nut"],
    "severe PRAWN allergy": ["shellfish"],
    "penuts": NUTS,
    "glutten": ["gluten"],
    "मूंगफली से एलर्जी": ["peanut"],
    "coconut milk": ["dairy"],
    # The common Indian names, in several spellings.
    "moongphali": ["peanut"],
    "moong phali": ["peanut"],
    "mungphalli": ["peanut"],
    "singdana": ["peanut"],
    "kaju": ["tree_nut"],
    "badaam": ["tree_nut"],
    "badam": ["tree_nut"],
    "akhrot": ["tree_nut"],
    "doodh": ["dairy"],
    "dahi": ["dairy"],
    "lassi": ["dairy"],
    "mawa": ["dairy"],
    "aata": ["gluten"],
    "sooji": ["gluten"],
    "rava": ["gluten"],
    "anda": ["egg"],
    "jhinga": ["shellfish"],
    "kekda": ["shellfish"],
    "machhi": ["fish"],
    "मुझे काजू से एलर्जी है": ["tree_nut"],
    "आटा": ["gluten"],
    "दूध और दही": ["dairy"],
}
every_phrase = pytest.mark.parametrize(("phrase", "allergens"), PHRASES.items(), ids=list(PHRASES))


@every_phrase
def test_what_a_phrase_means(phrase: str, allergens: list[str]) -> None:
    known, unknown = parse_allergens([phrase])
    assert known == allergens
    assert unknown == (["coconut"] if "coconut" in phrase else [])


@pytest.mark.parametrize(
    ("typed", "named"),
    [
        ("Sesame seeds", ["Sesame seeds"]),
        ("mustard", ["mustard"]),
        # These hold the name of an allergen, and are something else.
        ("eggplant", ["eggplant"]),
        ("coconut", ["coconut"]),
        ("buckwheat", ["buckwheat"]),
        # Nothing is dropped, also not next to an allergen that is known.
        ("milk and sesame", ["sesame"]),
        ("not sure", ["not sure"]),
        ("allergy", ["allergy"]),
        # Also what no list will ever have.
        ("til", ["til"]),
        ("तिल", ["तिल"]),
        ("🥜", ["🥜"]),
        ("E621", ["E621"]),
        ("kaju, chironji", ["chironji"]),
        ("something in the red sauce", ["something in the red sauce"]),
        ("data", ["data"]),
        ("no allergies", []),
        ("None", []),
        ("-", []),
    ],
)
def test_what_is_not_known_keeps_the_words_of_the_user(typed: str, named: list[str]) -> None:
    assert parse_allergens([typed])[1] == named


@every_phrase
def test_reading_the_result_again_changes_nothing(phrase: str, allergens: list[str]) -> None:
    known, unknown = parse_allergens([phrase])
    assert parse_allergens([*known, *unknown]) == (known, unknown)


def dish_with(allergen: str) -> str:
    """From an open restaurant, in Bengaluru if there is one. The menu file has no label for fish,
    so Twiggy adds it to every Fish Fry."""
    dishes = [
        dish
        for dish in DISHES.values()
        if (allergen in dish["allergens"] or (allergen == "fish" and "Fish" in dish["name"]))
        and RESTAURANTS[dish["restaurant_id"]]["is_open"]
    ]
    dishes.sort(key=lambda dish: RESTAURANTS[dish["restaurant_id"]]["city"] != "Bengaluru")
    return str(dishes[0]["id"])


@every_phrase
async def test_the_profile_blocks_it(
    client: httpx2.AsyncClient, phrase: str, allergens: list[str]
) -> None:
    """The token endpoint, with both names of the field, then the cart that the web app uses."""
    for field in ("allergens", "allergies"):
        rules = {"diet": "nonveg", "city": "Bengaluru", field: [phrase]}
        token = (await client.post("/api/eval/token", json=rules)).json()["token"]
        headers = {"Authorization": f"Bearer {token}"}
        profile = (await client.get("/api/me", headers=headers)).json()["profile"]
        assert profile["allergens"] == allergens
        for allergen in allergens:
            body = {"dish_id": dish_with(allergen)}
            reply = await client.post("/api/cart/items", json=body, headers=headers)
            assert (reply.status_code, reply.json()["code"]) == (409, "ALLERGEN_CONFLICT")


@every_phrase
async def test_sign_up_and_the_account_page_block_it(
    client: httpx2.AsyncClient, phrase: str, allergens: list[str]
) -> None:
    """What the box "Other allergies" sends."""
    food = {"diet": "nonveg", "allergens": [phrase]}
    signed_up = await sign_up(client, new_email(), **food)
    assert signed_up.json()["profile"]["allergens"] == allergens
    for allergen in allergens:
        reply = await client.post("/api/cart/items", json={"dish_id": dish_with(allergen)})
        assert reply.json()["code"] == "ALLERGEN_CONFLICT"
    await client.put("/api/profile", json=CHANGE | {"allergens": []})
    changed = await client.put("/api/profile", json=CHANGE | food)
    assert changed.json()["allergens"] == allergens


@every_phrase
async def test_mcp_blocks_it(
    settings: Settings, database: Database, phrase: str, allergens: list[str]
) -> None:
    """For the saved profile, and for an allergen that the assistant sends along. The profile here
    is an old one, where the phrase was saved as a word that nobody could check."""
    saved = await user(database, allergens=[], unverified_allergens=[phrase])
    with acting_as(saved):
        async with Client(create_mcp_server(settings, database)) as client:
            for allergen in allergens:
                dish_id = dish_with(allergen)
                refused = error(await client.call_tool("add_to_cart", {"dish_id": dish_id}))
                assert refused["code"] == "ALLERGEN_CONFLICT"
            found = ok(await client.call_tool("search_restaurants", {"limit": 10}))
            assert set(found["constraints_applied"]["allergens"]) == set(allergens)
    with acting_as(await user(database)):
        async with Client(create_mcp_server(settings, database)) as client:
            for allergen in allergens:
                more = {"dish_id": dish_with(allergen), "exclude_allergens": [phrase]}
                refused = error(await client.call_tool("add_to_cart", more))
                assert refused["code"] == "ALLERGEN_CONFLICT"


async def test_the_order_of_the_review(live_url: str) -> None:
    """Over real HTTP: "peanut butter", and the Lemon Rice whose label says peanut."""
    lemon_rice = next(
        dish["id"]
        for dish in DISHES.values()
        if dish["name"].startswith("Lemon Rice") and "peanut" in dish["allergens"]
    )
    async with httpx2.AsyncClient(base_url=live_url) as http:
        rules = {"diet": "veg", "city": "Bengaluru", "allergens": ["peanut butter"]}
        token = (await http.post("/api/eval/token", json=rules)).json()["token"]
    async with Client(f"{live_url}/mcp", auth=BearerAuth(token)) as client:
        refused = error(await client.call_tool("add_to_cart", {"dish_id": lemon_rice}))
        assert refused["code"] == "ALLERGEN_CONFLICT"
        assert ok(await client.call_tool("view_cart", {}))["items"] == []


async def test_an_old_cart_is_stopped_at_the_preview(
    settings: Settings, database: Database
) -> None:
    """The dish went in before the words were understood."""
    user_id = await user(database)
    with acting_as(user_id):
        async with Client(create_mcp_server(settings, database)) as client:
            ok(await client.call_tool("add_to_cart", {"dish_id": dish_with("peanut")}))
            shown = ok(await client.call_tool("preview_order", {}))
            async with database.for_user(user_id) as session:
                await session.execute(
                    update(Profile).values(unverified_allergens=["peanut butter"])
                )
            confirmation = {"confirmation_id": shown["confirmation_id"]}
            refused = error(await client.call_tool("place_order", confirmation))
            assert refused["code"] in ("ALLERGEN_CONFLICT", "CART_CHANGED")
            refused = error(await client.call_tool("preview_order", {}))
            assert refused["code"] == "ALLERGEN_CONFLICT"


async def test_the_second_question_names_what_the_user_typed(client: httpx2.AsyncClient) -> None:
    rules = {"diet": "veg", "city": "Bengaluru", "allergies": ["Sesame seeds"]}
    token = (await client.post("/api/eval/token", json=rules)).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    dish = {"dish_id": DOSA}
    cart = await client.post("/api/cart/items", json=dish, headers=headers)
    [warning] = cart.json()["warnings"]
    assert "does not track Sesame seeds" in warning["message"]


@pytest.mark.parametrize(
    ("more", "field"),
    [
        ({"allergy": ["peanut"]}, "allergy"),
        ({"Allergens": ["peanut"]}, "Allergens"),
        ({"allergens": ["soy"] * 15, "allergies": ["egg"] * 15}, "at most 20"),
    ],
)
async def test_the_token_endpoint_never_drops_a_field(
    client: httpx2.AsyncClient, more: dict[str, Any], field: str
) -> None:
    rules = {"diet": "veg", "city": "Pune"}
    reply = await client.post("/api/eval/token", json=rules | more)
    assert reply.status_code == 422
    assert field in reply.json()["message"]


async def test_both_names_at_once_are_both_used(client: httpx2.AsyncClient) -> None:
    rules = {"diet": "veg", "city": "Pune", "allergens": ["soy"], "allergies": ["egg"]}
    token = (await client.post("/api/eval/token", json=rules)).json()["token"]
    me = await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["profile"]["allergens"] == ["egg", "soy"]
