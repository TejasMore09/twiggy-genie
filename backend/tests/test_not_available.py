"""Only a search may say that something is not there, and five of seventeen are not "all".

A reviewer asked for a masala dosa in Bengaluru. The model wrote down "masaledosa" and said that
there was none.
"""

import re
from typing import Any

import pytest

from app.agent import texts
from app.agent.denial import denied_food
from app.agent.places_step import asks_for_other_places, open_places_wish
from app.config import Settings
from app.db.engine import Database
from evals.dataset import DISHES, RESTAURANTS, Row
from tests.talk import Stage, Visitor, calls
from tests.test_llm_client import says

pytestmark = pytest.mark.anyio

DOSA = {"action": "order", "dish": "masala dosa"}


@pytest.fixture
def stage(settings: Settings, database: Database) -> Stage:
    return Stage(settings, database)


def offered(visitor: Visitor) -> list[Row]:
    """The dishes on the card of the last answer."""
    ids = [row["dish"]["id"] for data in visitor.data("comparison") for row in data["rows"]]
    ids += [dish["id"] for data in visitor.data("dishes") for dish in data["dishes"]]
    return [DISHES[dish_id] for dish_id in ids]


# --- What counts as "not available" -------------------------------------------------------


@pytest.mark.parametrize(
    "claim",
    [
        "Sorry, masaledosa is not available in Bengaluru right now.",
        "There is no masaledosa in Bengaluru.",
        "There aren't any masala dosas near you.",
        "I couldn't find any masala dosa in Bengaluru.",
        "I cannot find masala dosa in the results.",
        "No masala dosa found.",
        "We don't have masala dosa.",
        "Unfortunately, it isn't available right now.",
        "Unfortunately, masala dosas aren\u2019t available at the moment.",
        "Masala dosa is currently unavailable.",
        "Masala dosa is not on the menu.",
        "None of the restaurants near you serve masala dosa.",
        "No place near you serves masala dosa.",
        "Nothing is available right now.",
        "There are no other open restaurants.",
        "Unfortunately, none of the restaurants are open.",
        "Masala dosa abhi available nahi hai.",
        "Bengaluru mein masala dosa nahi mil raha hai.",
        "Bengaluru mein masala dosa nahi hai.",
        "मसाला डोसा available नहीं है।",
    ],
)
def test_a_denial_is_recognised(claim: str) -> None:
    assert denied_food(claim) is not None


@pytest.mark.parametrize(
    "harmless",
    [
        "Masala Dosa is available at Dosa Hub.",
        "There is no offer at this restaurant.",
        "There is no extra charge.",
        "There is no onion in it.",
        "There is no dairy in this dish.",
        "It does not have peanuts.",
        "The Masala Dosa does not have any listed allergens.",
        "The dosa does not contain egg.",
        "It is not spicy.",
        "Masala dosa spicy nahi hai.",
        "Isme dairy nahi hai.",
        "I don't have access to your address.",
        "I can't find your order.",
        "The menu does not list the other ingredients.",
        "Chaat Hub 1 is not far from you.",
        "No problem! Name a dish.",
    ],
)
def test_other_sentences_are_no_denial(harmless: str) -> None:
    assert denied_food(harmless) is None


# --- What the user reads instead ----------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "claim"),
    [
        ("do you have masala dosa?", "Sorry, masaledosa is not available in Bengaluru."),
        ("is there any masaledosa?", "There is no masaledosa in Bengaluru right now."),
        ("masala dosai milega?", "Masala dosa abhi available nahi hai."),
        ("can i get a masala dosa", "It isn't available, sorry. Would you like something else?"),
    ],
)
async def test_masala_dosa_in_bengaluru(stage: Stage, message: str, claim: str) -> None:
    stage.models.talk = lambda _: says(claim)
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say(message, action="chat")
    assert claim not in turn.text
    assert ("masala dosa" in turn.text.lower() and "right now" in turn.text) or "abhi" in turn.text
    dishes = offered(visitor)
    assert dishes and all("Masala Dosa" in dish["name"] for dish in dishes)
    for dish in dishes:
        place = RESTAURANTS[dish["restaurant_id"]]
        assert (place["city"], place["is_open"]) == ("Bengaluru", True)
    # The dishes are an offer, so a yes takes the first one and shows it before it is ordered.
    turn = await visitor.say("yes")
    assert turn.orders == [] and list(turn.previews[0].items) == [dishes[0]["id"]]


async def test_what_is_really_not_there_is_said_by_our_own_code(stage: Stage) -> None:
    stage.models.talk = lambda _: says("I could not find any chicken biriyani for you.")
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("do you have chicken biriyani?", action="chat", dish="biriyani")
    assert turn.text.startswith("There is no biryani available in Bengaluru right now.")
    searched = [tool["args"].get("query") for tool in turn.tools]
    assert "biriyani" in searched
    assert offered(visitor)


async def test_a_dish_that_no_menu_has(stage: Stage) -> None:
    stage.models.talk = lambda _: says("There is no pizza available.")
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("got pizza?", action="chat")
    assert turn.text.startswith("There is no pizza available in Bengaluru right now.")


async def test_what_is_not_safe_is_not_called_missing(stage: Stage) -> None:
    stage.models.talk = lambda _: says("No butter chicken is available.")
    visitor = await stage.visitor(city="Bengaluru", diet="veg")
    turn = await visitor.say("is there butter chicken?", action="chat")
    assert turn.text.startswith("I can't order Butter Chicken for you. Not a vegetarian dish")
    assert all(dish["veg_type"] == "veg" for dish in offered(visitor))


async def test_nothing_at_all_is_answered_with_what_is_there(stage: Stage) -> None:
    stage.models.talk = lambda _: says("Sorry, no restaurants are open right now.")
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("anything around?", action="chat")
    assert turn.text.startswith("There is food in Bengaluru right now.") and offered(visitor)


async def test_a_denial_about_no_food_is_left_alone(stage: Stage) -> None:
    claim = "A live agent is not available here."
    stage.models.talk = lambda _: says(claim)
    visitor = await stage.visitor()
    assert (await visitor.say("can i talk to a human?", action="chat")).text == claim


@pytest.mark.parametrize("invented", ["masaledosa", "masala uttapam", "naan"])
async def test_a_dish_that_the_model_made_up_is_not_searched_for(
    stage: Stage, invented: str
) -> None:
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("one masala dosa please", action="order", dish=invented)
    [dish_id] = turn.previews[0].items
    assert "Masala Dosa" in DISHES[dish_id]["name"]


async def test_a_wish_in_the_users_words_is_not_swapped_for_a_similar_one(stage: Stage) -> None:
    """There is no palak paneer. Another paneer dish is offered, and not put into the cart."""
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("palak panner", action="order", dish="palak panner")
    assert turn.text.startswith("There is no palak paneer available in Bengaluru right now.")
    assert turn.previews == [] and all("Paneer" in dish["name"] for dish in offered(visitor))


async def test_a_dish_that_the_user_turned_down_does_not_replace_the_wish(stage: Stage) -> None:
    """The model read this one correctly. That there is no biryani is no reason for a dosa."""
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("biryani, not a masala dosa", action="order", dish="biryani")
    assert turn.text.startswith("There is no biryani available in Bengaluru right now.")
    assert turn.previews == [] and await visitor.items() == {}


@pytest.mark.parametrize("typed", ["biriyani", "briyani", "Chicken Biriyani", "biryaani"])
async def test_biryani_is_found_where_it_is_sold(stage: Stage, typed: str) -> None:
    visitor = await stage.visitor(city="Mumbai")
    turn = await visitor.say(typed, action="order", dish=typed)
    [dish_id] = turn.previews[0].items
    assert "Biryani" in DISHES[dish_id]["name"]


# --- Which restaurants are open -----------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "cuisine"),
    [
        ("which other restaurants are open now?", ""),
        ("Which restaurants are open?", ""),
        ("what else is open", ""),
        ("show me other open places in Bengaluru", ""),
        ("any other restaurant open?", ""),
        ("aur kaunse restaurants khule hain?", ""),
        ("which other chineese restaurants are open", "Chinese"),
        ("south indian restaurants open now?", "South Indian"),
        # About something else.
        ("is this restaurant open?", None),
        ("which restaurants are open till midnight?", None),
        ("which place has the best dosa?", None),
        ("which restaurants are open in Mumbai?", None),
        ("which restaurants are not open?", None),
        ("open my cart", None),
        ("masala dosa", None),
    ],
)
def test_who_asks_for_open_places(message: str, cuisine: str | None) -> None:
    assert open_places_wish(message, "Bengaluru") == cuisine


def open_in(city: str, cuisine: str = "") -> dict[str, str]:
    """Name and id of each open restaurant."""
    return {
        row["name"]: row["id"]
        for row in RESTAURANTS.values()
        if (row["city"], row["is_open"]) == (city, True) and cuisine in row["cuisine"]
    }


def named(text: str, city: str) -> set[str]:
    return {name for name in open_in(city) if f"{name} (" in text}


async def test_five_of_all_and_never_the_one_in_the_cart(stage: Stage) -> None:
    visitor = await stage.visitor(city="Bengaluru")
    shown = await visitor.say("a masala dosa", **DOSA)
    [dish_id] = shown.previews[0].items
    here = RESTAURANTS[DISHES[dish_id]["restaurant_id"]]["name"]
    others = open_in("Bengaluru").keys() - {here}
    question = "which other restaurants are open now?"

    for _ in ("in the cart", "just ordered from"):
        prompts = len(stage.models.prompts)
        turn = await visitor.say(question)
        assert turn.text.startswith(f"5 of {len(others)} other open restaurants in Bengaluru")
        found = named(turn.text, "Bengaluru")
        assert len(found) == 5 and found <= others
        assert len(stage.models.prompts) == prompts
        if not turn.orders:
            await visitor.say("checkout")
            assert len((await visitor.say("yes")).orders) == 1
    # Without "other", all of them count.
    turn = await visitor.say("which restaurants are open?")
    assert turn.text.startswith(f"5 of {len(others) + 1} open restaurants in Bengaluru")
    # And in Hinglish.
    turn = await visitor.say("aur kaunse restaurants khule hain?")
    assert f"{len(others)} doosre restaurants mein se 5" in turn.text


async def test_all_of_one_cuisine(stage: Stage) -> None:
    visitor = await stage.visitor(city="Bengaluru")
    there = open_in("Bengaluru", "South Indian")
    turn = await visitor.say("which south indian restaurants are open?")
    count = len(there)
    assert turn.text.startswith(f"{count} of {count} open South Indian restaurants in Bengaluru")
    assert named(turn.text, "Bengaluru") == there.keys()
    turn = await visitor.say("which biryani restaurants are open?")
    assert turn.text == "No open Biryani restaurant in Bengaluru has food for you right now."


async def test_open_places_respect_what_was_said_in_the_chat(stage: Stage) -> None:
    visitor = await stage.visitor(city="Mumbai")
    await visitor.say("I'm allergic to soy and jain today", action="chat", avoid=["soy"])
    turn = await visitor.say("which restaurants are open?")
    fitting = {
        RESTAURANTS[dish["restaurant_id"]]["name"]
        for dish in DISHES.values()
        if dish["jain_friendly"] and "soy" not in dish["allergens"]
    } & open_in("Mumbai").keys()
    assert f"of {len(fitting)} open restaurants" in turn.text
    assert named(turn.text, "Mumbai") <= fitting


async def test_open_places_have_food_without_the_allergen(stage: Stage) -> None:
    visitor = await stage.visitor(city="Pune")
    await visitor.say("I'm allergic to soy", action="chat", avoid=["soy"])
    turn = await visitor.say("which restaurants are open?")
    everywhere = open_in("Pune").keys()
    fitting = {
        RESTAURANTS[dish["restaurant_id"]]["name"]
        for dish in DISHES.values()
        if "soy" not in dish["allergens"]
    } & everywhere
    assert len(fitting) < len(everywhere)
    assert f"5 of {len(fitting)} open restaurants" in turn.text
    assert named(turn.text, "Pune") <= fitting


async def test_a_model_does_not_get_the_place_that_the_user_knows(stage: Stage) -> None:
    """For a question that the word list does not cover."""
    question = "tell me about some other restaurants that could be good for kids"
    assert open_places_wish(question, "Bengaluru") is None and asks_for_other_places(question)
    visitor = await stage.visitor(city="Bengaluru")
    shown = await visitor.say("a masala dosa", **DOSA)
    place_id = DISHES[next(iter(shown.previews[0].items))]["restaurant_id"]
    seen: list[str] = []

    def talk(prompt: str) -> Any:
        seen.append(prompt)
        if len(seen) == 1:
            return calls(("search_restaurants", {"query": "masala dosa"}))
        return says("Take a look at these.")

    stage.models.talk = talk
    await visitor.say(question, action="chat")
    result = seen[1][seen[1].index("places") :]
    assert re.search(r"R\d{3}", result) and place_id not in result


# --- The question before an order ---------------------------------------------------------


async def test_the_question_names_every_dish_the_quantity_and_the_total(stage: Stage) -> None:
    """The reviewer saw "Shall I place this order?" and no dish. `Visitor` checks this in every
    other conversation as well."""
    visitor = await stage.visitor(city="Bengaluru")
    turn = await visitor.say("two masala dosas", **DOSA, quantity=2)
    [name] = [DISHES[dish_id]["name"] for dish_id in turn.previews[0].items]
    total = turn.previews[0].total
    assert turn.text.endswith(f"That's 2 x {name} for ₹{total:,}. {texts.SHALL_I}")
    for again in ("checkout", "how long will it take?", "ok thanks"):
        turn = await visitor.say(again, action="track")
        assert f"2 x {name} for ₹{total:,}." in turn.text
    turn = await visitor.press(None)
    assert turn.text == f"That's 2 x {name} for ₹{total:,}. {texts.SHALL_I}"
