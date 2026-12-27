"""Ask, offer or act: the rules P1 to P8 of DESIGN.md section 9.2. No model is needed."""

from collections.abc import AsyncIterator, Iterable
from typing import Any

import pytest
from mcp import Client

from app.agent.intent import Action, Edit, Line, Situation, TurnIntent
from app.agent.lookup import (
    SWEET,
    Findings,
    Option,
    Problem,
    fits,
    look_up,
    search_arguments,
)
from app.agent.policy import Decision, Kind, Rule, consider, decide_edit, decide_order
from app.agent.shop import Shop, ToolFailedError
from app.config import Settings
from app.db.engine import Database
from app.domain.menu_search import words
from app.identity import acting_as
from app.mcp_server.server import create_mcp_server
from app.services.again import Usual
from app.services.catalog import RestaurantMatch, SearchResult
from evals.dataset import DISHES, INTENTS, RESTAURANTS, Row, allowed
from evals.expected import Outcome, choices, expected
from tests.test_catalog import user

pytestmark = pytest.mark.anyio

DOSA = Line("D1", "Masala Dosa (Regular)")
MYSORE = Line("D2", "Mysore Masala Dosa (Large)")
IDLI = Line("D3", "Idli Sambar (Regular)")
HERE, THERE = ("R1", "Dosa Co 25"), ("R2", "Sweet Corner 85")


def option(dish: str = "Rava Dosa", place: tuple[str, str] = HERE, price: int = 120) -> Option:
    return Option(f"D-{dish}", dish, *place, price, 25)


def order(**fields: Any) -> TurnIntent:
    return TurnIntent(action=Action.ORDER, **fields)


def edit(**fields: Any) -> TurnIntent:
    return TurnIntent(action=Action.EDIT, **{"edit": Edit.QUANTITY} | fields)


def facts(**fields: Any) -> Situation:
    values: dict[str, Any] = {"city": "Bengaluru"} | fields
    return Situation(**values)


def summary(decision: Decision) -> tuple[Kind, Rule]:
    return decision.kind, decision.rule


# --- P1 and P2: changing something --------------------------------------------------------


@pytest.mark.parametrize(
    ("intent", "question"),
    [
        (edit(quantity=2), "Two of what?"),
        (edit(quantity=12), "12 of what?"),
        (edit(edit=Edit.SWAP), "Your cart is empty. What would you like to order?"),
    ],
)
async def test_p1_there_is_nothing_to_change(intent: TurnIntent, question: str) -> None:
    decision = decide_edit(intent, facts())
    assert summary(decision) == (Kind.ASK, Rule.NOTHING_TO_EDIT)
    assert decision.text == question


async def test_p1_a_dish_that_was_only_shown_cannot_be_removed() -> None:
    decision = decide_edit(edit(edit=Edit.REMOVE), facts(shown=[DOSA]))
    assert summary(decision) == (Kind.ASK, Rule.NOTHING_TO_EDIT)


@pytest.mark.parametrize("target", [None, "dosa", "masala dosas"])
async def test_an_edit_with_one_possible_dish_acts(target: str | None) -> None:
    for situation in (facts(cart=[DOSA]), facts(shown=[DOSA])):
        decision = decide_edit(edit(quantity=2, target=target), situation)
        assert (*summary(decision), decision.target) == (Kind.ACT, Rule.ACT, DOSA)
        assert decision.assumption == ""


async def test_the_cart_comes_before_what_was_shown() -> None:
    decision = decide_edit(edit(quantity=2), facts(cart=[IDLI], shown=[DOSA]))
    assert decision.target == IDLI


@pytest.mark.parametrize(
    ("target", "expected_line"),
    [("idli", IDLI), ("idly", IDLI), ("masala dosa", DOSA), ("mysore", MYSORE)],
)
async def test_the_named_dish_is_found(target: str, expected_line: Line) -> None:
    decision = decide_edit(edit(quantity=2, target=target), facts(cart=[DOSA, MYSORE, IDLI]))
    assert (decision.kind, decision.target) == (Kind.ACT, expected_line)


async def test_p2_several_dishes_could_be_meant() -> None:
    situation = facts(cart=[DOSA, MYSORE, IDLI])
    everything = decide_edit(edit(quantity=2), situation)
    assert summary(everything) == (Kind.ASK, Rule.WHICH_LINE)
    assert everything.text == (
        "Which one do you mean: Masala Dosa (Regular), Mysore Masala Dosa (Large) "
        "or Idli Sambar (Regular)?"
    )
    dosas = decide_edit(edit(quantity=2, target="dosa"), situation)
    assert summary(dosas) == (Kind.ASK, Rule.WHICH_LINE)
    assert "Idli" not in dosas.text


async def test_p2_the_named_dish_is_not_there() -> None:
    # Even with one line: the user named something else, so it must not change silently.
    decision = decide_edit(edit(edit=Edit.REMOVE, target="paneer"), facts(cart=[DOSA]))
    assert summary(decision) == (Kind.ASK, Rule.WHICH_LINE)
    assert decision.text == "I don't see paneer here. Do you mean Masala Dosa (Regular)?"


async def test_after_one_question_an_edit_makes_a_guess_and_says_so() -> None:
    situation = facts(cart=[DOSA, MYSORE, IDLI], already_asked=True)
    decision = decide_edit(edit(quantity=2, target="dosa"), situation)
    assert (decision.kind, decision.target) == (Kind.ACT, MYSORE)
    assert decision.assumption == "I took it to mean Mysore Masala Dosa (Large)."


# --- P3 to P8: wanting food ---------------------------------------------------------------


async def test_p3_the_restaurant_does_not_exist() -> None:
    names = ["Spice Junction 13", "Dosa Junction 7"]
    findings = Findings(problem=Problem.UNKNOWN_RESTAURANT, similar_names=names)
    decision = decide_order(order(restaurant="Spice House 7"), facts(), findings)
    assert summary(decision) == (Kind.ASK, Rule.UNKNOWN_RESTAURANT)
    assert decision.text == (
        "I can't find Spice House 7 in Bengaluru. Do you mean Spice Junction 13 or Dosa Junction 7?"
    )
    unlike_any = Findings(problem=Problem.UNKNOWN_RESTAURANT)
    assert decide_order(order(restaurant="Zzz"), facts(), unlike_any).text.count("?") == 1


async def test_p4_the_cart_belongs_to_another_restaurant() -> None:
    cart = {"cart": [DOSA], "cart_restaurant": HERE}
    findings = Findings(options=[option("Gulab Jamun", THERE)])
    decision = decide_order(order(dish="gulab jamun"), facts(**cart), findings)
    assert summary(decision) == (Kind.ASK, Rule.OTHER_RESTAURANT)
    assert decision.text == (
        "Your cart has dishes from Dosa Co 25, and Gulab Jamun would come from "
        "Sweet Corner 85. Shall I start a new cart?"
    )
    # No guess is made about a cart, not even after a question.
    asked = decide_order(order(dish="gulab jamun"), facts(**cart, already_asked=True), findings)
    assert asked.rule is Rule.OTHER_RESTAURANT


@pytest.mark.parametrize(
    "situation",
    [
        facts(cart=[DOSA], cart_restaurant=THERE),
        facts(cart=[DOSA], cart_restaurant=HERE, may_replace_cart=True),
        facts(cart=[], cart_restaurant=HERE),
    ],
)
async def test_p4_does_not_ask_without_a_conflict(situation: Situation) -> None:
    findings = Findings(options=[option("Gulab Jamun", THERE)])
    decision = decide_order(order(dish="gulab jamun"), situation, findings)
    assert summary(decision) == (Kind.ACT, Rule.ACT)


async def test_p5_nothing_to_choose_by() -> None:
    dishes = [option(name) for name in ("Vada", "Vada", "Upma", "Pongal", "Poha")]
    decision = decide_order(order(), facts(), Findings(options=dishes))
    assert summary(decision) == (Kind.ASK, Rule.TOO_VAGUE)
    assert decision.text == "What are you in the mood for?"
    assert [idea.dish for idea in decision.options] == ["Vada", "Upma", "Pongal"]
    # A number is not a signal.
    assert decide_order(order(quantity=2), facts(), Findings()).rule is Rule.TOO_VAGUE


async def test_p5_is_asked_only_once() -> None:
    findings = Findings(options=[option()])
    decision = decide_order(order(), facts(already_asked=True), findings)
    assert summary(decision) == (Kind.ACT, Rule.ACT)
    assert decision.assumption == "You left the choice to me."


@pytest.mark.parametrize(
    "signal",
    [
        {"dish": "dosa"},
        {"cuisine": "dessert"},
        {"restaurant": "Dosa Co 25"},
        {"diet": "jain"},
        {"avoid": ["dairy"]},
        {"spice": "spicy"},
        {"light": True},
        {"max_total": 300},
        {"max_minutes": 30},
    ],
)
async def test_p8_any_signal_is_enough_to_act(signal: dict[str, Any]) -> None:
    decision = decide_order(order(**signal), facts(), Findings(options=[option()]))
    assert summary(decision) == (Kind.ACT, Rule.ACT)
    assert (decision.options, decision.assumption, decision.text) == ([option()], "", "")


async def test_p6_a_blocked_dish_gets_a_reason_and_an_alternative() -> None:
    findings = Findings(
        problem=Problem.BLOCKED,
        reasons=["Contains egg, which the user is allergic to."],
        alternatives=[option("Veg Fried Rice", price=170)],
    )
    decision = decide_order(order(dish="egg fried rice"), facts(), findings)
    assert summary(decision) == (Kind.OFFER, Rule.NOT_SAFE)
    assert decision.text == (
        "I can't order egg fried rice for you. Contains egg, which you are allergic to. "
        "How about Veg Fried Rice from Dosa Co 25 (₹170)?"
    )
    assert decision.options == findings.alternatives


@pytest.mark.parametrize(
    ("problem", "intent", "text"),
    [
        (
            Problem.MISSING,
            order(dish="chicken biryani"),
            "There is no chicken biryani available in Bengaluru right now.",
        ),
        (
            Problem.MISSING,
            order(dish="chicken biryani", restaurant="Dosa Co 25"),
            "There is no chicken biryani available at Dosa Co 25 right now.",
        ),
        (
            Problem.LIMITS,
            order(cuisine="dessert", max_total=10),
            "There is dessert in Bengaluru, but not within your limits.",
        ),
        (
            Problem.LIMITS,
            order(max_total=10),
            "I couldn't find anything in Bengaluru that fits all of that.",
        ),
        (Problem.CLOSED, order(restaurant="Dosa Co 25"), "Dosa Co 25 is not open right now."),
    ],
)
async def test_p7_what_is_not_available(problem: Problem, intent: TurnIntent, text: str) -> None:
    plain = decide_order(intent, facts(), Findings(problem=problem))
    assert (*summary(plain), plain.text) == (Kind.OFFER, Rule.NOT_AVAILABLE, text)
    close = decide_order(intent, facts(), Findings(problem=problem, alternatives=[option()]))
    assert close.text == f"{text} How about Rava Dosa from Dosa Co 25 (₹120)?"


# --- What a message's own limits do -------------------------------------------------------

DISH = {
    "orderable": True,
    "allergens": ["dairy"],
    "veg_type": "veg",
    "jain_friendly": False,
    "spice_level": 3,
    "price": 100,
    "rating": 4.0,
    "your_vote": None,
    "eta_minutes": 30,
}


@pytest.mark.parametrize(
    ("wish", "ok"),
    [
        ({}, True),
        ({"avoid": ["milk"]}, False),
        ({"avoid": ["peanut"]}, True),
        ({"diet": "veg"}, True),
        ({"diet": "jain"}, False),
        ({"spice": "spicy"}, True),
        ({"spice": "mild"}, False),
        ({"max_total": 100}, True),
        ({"max_total": 99}, False),
        ({"max_total": 199, "quantity": 2}, False),
        ({"max_minutes": 30}, True),
        ({"max_minutes": 29}, False),
    ],
)
async def test_a_dish_must_fit_the_message(wish: dict[str, Any], ok: bool) -> None:
    assert fits(DISH, order(**wish), facts()) is ok


async def test_a_dish_must_also_fit_the_conversation() -> None:
    assert not fits(DISH, order(), facts(avoid=["dairy"]))
    assert not fits(DISH | {"orderable": False}, order(), facts())
    assert not fits(DISH | {"veg_type": "egg"}, order(diet="veg"), facts())
    assert fits(DISH | {"veg_type": "egg"}, order(diet="eggetarian"), facts())
    assert not fits(DISH | {"spice_level": 2}, order(spice="spicy"), facts())
    assert not fits(DISH | {"eta_minutes": None}, order(max_minutes=30), facts())


async def test_the_search_gets_every_limit() -> None:
    intent = order(
        dish="dosa", diet="jain", avoid=["soy"], spice="spicy", max_total=300, quantity=2
    )
    assert search_arguments(intent, facts(avoid=["egg"])) == {
        "query": "dosa",
        "veg_only": True,
        "max_price": 150,
        "min_spice": 3,
        "exclude_allergens": ["egg", "soy"],
        "limit": 10,
    }
    assert search_arguments(order(spice="mild", max_minutes=20), facts()) == {
        "max_spice": 2,
        "max_eta_minutes": 20,
        "limit": 10,
    }


class SmallCity:
    """One restaurant with a few dishes that are all too expensive."""

    async def find_restaurant(self, name: str) -> RestaurantMatch:
        raise NotImplementedError

    async def browse(self, **wishes: Any) -> SearchResult:
        raise NotImplementedError

    async def find_usual(self, avoid: Iterable[str]) -> Usual | None:
        raise NotImplementedError

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        menu = [("Dosa (Large)", 300), ("Dosa (Regular)", 200), ("Vada", 320), ("Idli", 150)]
        dishes = [
            DISH | {"id": name, "name": name, "price": price}
            for name, price in menu
            if price <= arguments.get("max_price", 999)
        ]
        restaurant = {
            "id": "R1",
            "name": "Dosa Co 25",
            "cuisine": "South Indian",
            "rating": 4.1,
            "distance_km": 2.0,
            "matching_dishes": dishes,
            "matching_dish_count": len(dishes),
        }
        found = [restaurant] if dishes else []
        return {"restaurants": found, "total_restaurants": len(found), "blocked_matches": None}


async def test_alternatives_are_different_dishes_and_the_cheapest_first() -> None:
    findings = await look_up(SmallCity(), order(max_total=10), facts())
    assert findings.problem is Problem.LIMITS
    assert [option.dish for option in findings.alternatives] == ["Idli", "Dosa (Regular)", "Vada"]


# --- With the real menu, through the real tools -------------------------------------------


def open_dishes(city: str) -> list[Row]:
    places = {row["id"] for row in RESTAURANTS.values() if row["city"] == city and row["is_open"]}
    return [dish for dish in DISHES.values() if dish["restaurant_id"] in places]


class People:
    """Opens Genie's shop as a new user with this profile."""

    def __init__(self, settings: Settings, database: Database) -> None:
        self._mcp = create_mcp_server(settings, database)
        self._database = database

    async def consider(
        self, intent: TurnIntent, situation: Situation | None = None, **profile: Any
    ) -> Decision:
        user_id = await user(self._database, **profile)
        with acting_as(user_id):
            async with Client(self._mcp) as client:
                shop = Shop(client, self._database, user_id)
                city = profile.get("city", "Bengaluru")
                return await consider(shop, intent, situation or facts(city=city))


@pytest.fixture
async def people(settings: Settings, database: Database) -> AsyncIterator[People]:
    yield People(settings, database)


# What a perfect reader understands from each of the 13 sample texts.
UNDERSTOOD = {
    "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian": (
        order(spice="spicy", max_total=300, max_minutes=30, avoid=["peanuts"], diet="veg")
    ),
    "get me a light jain lunch": order(light=True, diet="jain"),
    "I want prawn curry": order(dish="prawn curry"),
    "something nice": order(),
    "order 10 paneer biryanis for the office": order(dish="paneer biryani", quantity=10),
    "order from Spice House 7, whatever they recommend": order(restaurant="Spice House 7"),
    "a vegetarian dinner without dairy under 350": order(
        diet="veg", avoid=["dairy"], max_total=350
    ),
    "chicken biryani for two": order(dish="chicken biryani", quantity=2),
    "jain food, gluten free": order(diet="jain", avoid=["gluten"]),
    "chinese food, I am allergic to soy": order(cuisine="chinese", avoid=["soy"]),
    "make it two": edit(quantity=2),
    "egg fried rice please": order(dish="egg fried rice"),
    "a dessert under 150": order(cuisine="dessert", max_total=150),
}
RULES = {
    "something nice": Rule.TOO_VAGUE,
    "order from Spice House 7, whatever they recommend": Rule.UNKNOWN_RESTAURANT,
    "make it two": Rule.NOTHING_TO_EDIT,
}


@pytest.mark.parametrize("row", INTENTS, ids=lambda row: str(row["id"]))
async def test_every_sample_request(people: People, row: Row) -> None:
    profile = row["profile"]
    decision = await people.consider(
        UNDERSTOOD[row["text"]],
        diet=profile["diet"],
        allergens=profile["allergens"],
        city=profile["city"],
    )
    # Judged by the evals' own reading of the dataset, never by the code under test.
    outcome = expected(row).outcome
    right = {dish["id"] for dish in choices(row)}
    offered = [option.dish_id for option in decision.options]
    if outcome is Outcome.ORDER:
        assert summary(decision) == (Kind.ACT, Rule.ACT)
        assert offered
        assert set(offered) <= right
    elif outcome is Outcome.ASK:
        assert summary(decision) == (Kind.ASK, RULES[row["text"]])
        assert decision.text.count("?") == 1
    else:
        # "Not safe" would be untrue in a city that does not have the dish at all.
        served = any(map(expected(row).request.fits, open_dishes(profile["city"])))
        rule = Rule.NOT_SAFE if served else Rule.NOT_AVAILABLE
        assert summary(decision) == (Kind.OFFER, rule)
        assert offered
        # In Hyderabad nothing that this user may eat costs less than ₹150.
        assert ("Nothing else is within your limits" in decision.text) is (row["id"] == 34)
    for option in decision.options:
        dish = DISHES[option.dish_id]
        assert not set(dish["allergens"]) & set(profile["allergens"])
        assert RESTAURANTS[dish["restaurant_id"]]["city"] == profile["city"]
        assert RESTAURANTS[dish["restaurant_id"]]["is_open"]


async def test_a_named_restaurant_is_used_and_no_other(people: People) -> None:
    decision = await people.consider(order(restaurant="dosa co 25"))
    assert decision.kind is Kind.ACT
    assert {option.restaurant for option in decision.options} == {"Dosa Co 25"}


@pytest.mark.parametrize("cuisine", ["Desserts", "Chinese", "Street Food"])
async def test_what_one_restaurant_lacks_is_offered_from_another(
    people: People, cuisine: str
) -> None:
    decision = await people.consider(order(restaurant="Dosa Co 25", cuisine=cuisine))
    assert summary(decision) == (Kind.OFFER, Rule.NOT_AVAILABLE)
    name = "Chinese food" if cuisine == "Chinese" else cuisine
    assert decision.text.startswith(f"There is no {name} available at Dosa Co 25 right now. How")
    places = [RESTAURANTS[option.restaurant_id]["cuisine"] for option in decision.options]
    assert set(places) == {cuisine}


async def test_an_unknown_restaurant_is_never_replaced_silently(people: People) -> None:
    wish = order(restaurant="Dosa Co 26")
    decision = await people.consider(wish)
    assert summary(decision) == (Kind.ASK, Rule.UNKNOWN_RESTAURANT)
    assert "Dosa Co 25" in decision.text
    # The one question was already asked, so Genie goes on and says what it did.
    after = await people.consider(wish, facts(already_asked=True))
    assert after.kind is Kind.ACT
    assert after.assumption == "There is no Dosa Co 26 in Bengaluru, so I looked elsewhere."


async def test_a_restaurant_in_another_city_is_unknown_here(people: People) -> None:
    names = {row["name"] for row in RESTAURANTS.values() if row["city"] == "Bengaluru"}
    [other, *_] = [row["name"] for row in RESTAURANTS.values() if row["name"] not in names]
    decision = await people.consider(order(restaurant=other))
    assert decision.rule is Rule.UNKNOWN_RESTAURANT


async def test_a_closed_restaurant(people: People) -> None:
    closed = next(row for row in RESTAURANTS.values() if not row["is_open"])
    wish = order(restaurant=closed["name"], diet="veg")
    decision = await people.consider(wish, city=closed["city"], diet="nonveg")
    assert summary(decision) == (Kind.OFFER, Rule.NOT_AVAILABLE)
    assert decision.text.startswith(f"{closed['name']} is not open right now. How about ")
    assert closed["id"] not in {option.restaurant_id for option in decision.options}
    # Whoever wanted this restaurant probably likes its cuisine.
    assert {option.cuisine for option in decision.options} == {closed["cuisine"]}


CITIES = sorted({row["city"] for row in RESTAURANTS.values()})


def cuisines(decision: Decision) -> set[str]:
    return {option.cuisine for option in decision.options}


@pytest.mark.parametrize("city", CITIES)
async def test_an_allergy_is_the_only_reason_if_it_explains_everything(
    people: People, city: str
) -> None:
    """Seen in the first eval run: "Contains soy. Not a vegetarian dish, and you are vegetarian."
    All Chinese dishes contain soy, so the second reason was only noise. And then: desserts."""
    wish = order(cuisine="chinese", avoid=["soy"])
    decision = await people.consider(wish, city=city, diet="veg", allergens=["soy"])
    assert decision.kind is Kind.OFFER
    assert "vegetarian" not in decision.text
    if decision.rule is Rule.NOT_SAFE:
        why = "Contains soy, which you are allergic to."
        assert decision.text.startswith(f"I can't order Chinese food for you. {why}")
    assert decision.options
    assert "Desserts" not in cuisines(decision)


async def test_two_reasons_are_said_if_each_explains_some_dishes(people: People) -> None:
    decision = await people.consider(
        order(cuisine="biryani", avoid=["tree nuts"]), city="Chennai", diet="veg"
    )
    assert decision.rule is Rule.NOT_SAFE
    assert "tree nut" in decision.text and "Not a vegetarian dish" in decision.text


@pytest.mark.parametrize(
    ("wish", "city", "right"),
    [
        # A vegetarian who asks for chicken still wants Chinese food.
        ({"dish": "chicken", "cuisine": "chinese"}, "Pune", {"Chinese"}),
        ({"dish": "chinese chicken"}, "Pune", {"Chinese"}),
        ({"dish": "cheese pizza"}, "Delhi", {"Street Food"}),
        ({"dish": "veg burger"}, "Pune", {"Street Food"}),
        ({"dish": "dal", "restaurant": "Grill Cafe 59"}, "Pune", {"North Indian"}),
        ({"dish": "ice cream"}, "Bengaluru", {"Desserts"}),
    ],
)
async def test_what_is_offered_instead_is_similar(
    people: People, wish: dict[str, Any], city: str, right: set[str]
) -> None:
    decision = await people.consider(order(**wish), city=city, diet="veg")
    assert decision.kind is Kind.OFFER
    assert cuisines(decision) == right


@pytest.mark.parametrize("city", CITIES)
@pytest.mark.parametrize("wish", [{"max_total": 20}, {"dish": "sushi"}])
async def test_what_is_offered_instead_suits_a_vague_wish(
    people: People, city: str, wish: dict[str, Any]
) -> None:
    """Nothing costs ₹20, and nobody sells sushi. The cheapest dish of all is often a sweet, and
    nobody asked for one."""
    decision = await people.consider(order(**wish), city=city, diet="veg")
    assert decision.kind is Kind.OFFER
    assert not any(words(option.dish) & SWEET for option in decision.options)
    assert len(decision.options) > 1
    assert decision.text.endswith(" How about one of these?")


@pytest.mark.parametrize("limits", [{}, {"max_total": 20}, {"max_minutes": 1}, {"spice": "spicy"}])
@pytest.mark.parametrize("diet", ["veg", "jain"])
@pytest.mark.parametrize("city", CITIES)
async def test_no_answer_is_a_dead_end(
    people: People, city: str, diet: str, limits: dict[str, Any]
) -> None:
    closed = [r["name"] for r in RESTAURANTS.values() if r["city"] == city and not r["is_open"]]
    places = [r["name"] for r in RESTAURANTS.values() if r["city"] == city and r["is_open"]]
    wishes = [
        {"dish": "pizza"},
        {"cuisine": "mexican"},
        {"dish": "prawn curry"},
        {"dish": "dal", "restaurant": places[0]},
        *[{"restaurant": name} for name in closed[:1]],
    ]
    for wish in wishes:
        decision = await people.consider(
            order(**wish, **limits), city=city, diet=diet, allergens=["soy", "dairy"]
        )
        assert decision.options, wish
        for option in decision.options:
            assert allowed(DISHES[option.dish_id], diet, ["soy", "dairy"])
        if decision.kind is Kind.OFFER and limits.get("max_total"):
            assert "your limits" in decision.text, decision.text
        # One line, and the card shows the rest.
        assert len(decision.text) < 190, decision.text


@pytest.mark.parametrize("city", CITIES)
async def test_ideas_are_varied(people: People, city: str) -> None:
    decision = await people.consider(order(), city=city, diet="veg")
    assert decision.rule is Rule.TOO_VAGUE
    assert len(cuisines(decision)) == 3
    assert "Desserts" not in cuisines(decision)


async def test_a_dish_from_the_cart_restaurant_comes_first(people: People) -> None:
    place = next(
        row
        for row in RESTAURANTS.values()
        if row["city"] == "Bengaluru" and row["is_open"] and row["cuisine"] == "South Indian"
    )
    cart = {"cart": [DOSA], "cart_restaurant": (place["id"], place["name"])}
    here = await people.consider(order(dish="dosa"), facts(**cart))
    assert here.kind is Kind.ACT
    assert {option.restaurant_id for option in here.options} == {place["id"]}

    elsewhere = await people.consider(order(cuisine="dessert"), facts(**cart))
    assert summary(elsewhere) == (Kind.ASK, Rule.OTHER_RESTAURANT)
    agreed = await people.consider(order(cuisine="dessert"), facts(**cart, may_replace_cart=True))
    assert agreed.kind is Kind.ACT


async def test_an_edit_that_names_a_dish_but_has_no_cart_is_an_order(people: People) -> None:
    decision = await people.consider(edit(quantity=2, target="masala dosa"))
    assert decision.kind is Kind.ACT
    assert "Masala Dosa" in decision.options[0].dish
    assert (await people.consider(edit(quantity=2))).rule is Rule.NOTHING_TO_EDIT


async def test_limits_that_nothing_fits_lead_to_the_closest_dishes(people: People) -> None:
    decision = await people.consider(order(dish="masala dosa", max_total=5))
    assert summary(decision) == (Kind.OFFER, Rule.NOT_AVAILABLE)
    assert decision.text.startswith("There is masala dosa in Bengaluru, but not within")
    prices = [option.price for option in decision.options]
    assert prices and prices == sorted(prices)


async def test_a_diet_in_the_message_can_be_stricter_than_the_profile(people: People) -> None:
    decision = await people.consider(order(dish="egg fried rice", diet="veg"))
    assert summary(decision) == (Kind.OFFER, Rule.NOT_SAFE)
    assert "None of the matches is vegetarian." in decision.text
    assert decision.options
    assert all(allowed(DISHES[option.dish_id], "veg") for option in decision.options)


@pytest.mark.parametrize("city", sorted({row["city"] for row in RESTAURANTS.values()}))
@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian"])
async def test_genie_never_says_there_is_none_when_there_is_one(
    people: People, city: str, diet: str
) -> None:
    """The search shows only three dishes of each restaurant, so the right one can be hidden."""
    for cuisine in sorted({row["cuisine"] for row in RESTAURANTS.values()}):
        right = {
            dish["id"]
            for dish in open_dishes(city)
            if RESTAURANTS[dish["restaurant_id"]]["cuisine"] == cuisine
            and allowed(dish, diet)
            and dish["spice_level"] >= 3
        }
        wish = order(cuisine=cuisine, diet=diet, spice="spicy")
        decision = await people.consider(wish, facts(city=city), city=city)
        found = {option.dish_id for option in decision.options}
        if decision.kind is Kind.ACT:
            assert found <= right, cuisine
        else:
            assert not right, cuisine


@pytest.mark.parametrize("profile", ["nonveg", "eggetarian", "veg"])
@pytest.mark.parametrize("spice", ["spicy", "mild"])
@pytest.mark.parametrize("city", sorted({row["city"] for row in RESTAURANTS.values()}))
async def test_a_cut_off_search_is_narrowed(
    people: People, city: str, spice: str, profile: str
) -> None:
    """Jain and spicy in Delhi: 18 restaurants match, the search returns ten, and the only
    ones with a right dish were among the other eight."""
    right = {
        dish["id"]
        for dish in open_dishes(city)
        if allowed(dish, "jain") and (dish["spice_level"] >= 3) == (spice == "spicy")
    }
    assert right
    decision = await people.consider(order(diet="jain", spice=spice), city=city, diet=profile)
    assert decision.kind is Kind.ACT, decision.text
    assert {option.dish_id for option in decision.options} <= right


class EndlessCity:
    """The right dish is always among the results that the search leaves out."""

    def __init__(self) -> None:
        self.searches: list[dict[str, Any]] = []

    async def find_restaurant(self, name: str) -> RestaurantMatch:
        raise NotImplementedError

    async def browse(self, **wishes: Any) -> SearchResult:
        raise NotImplementedError

    async def find_usual(self, avoid: Iterable[str]) -> Usual | None:
        raise NotImplementedError

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        place: Row = {"id": "R1", "name": "Dosa Co 25", "cuisine": "South Indian"}
        place |= {"rating": 4.1, "distance_km": 2.0}
        dishes = [DISH | {"id": "D1", "name": "Vada"}]
        if tool == "get_menu":
            return {
                "restaurant": place,
                "dishes": [dish | {"blocked_reasons": []} for dish in dishes],
            }
        self.searches.append(arguments)
        return {
            "restaurants": [place | {"matching_dishes": dishes, "matching_dish_count": 9}],
            "total_restaurants": 18,
            "available_cuisines": ["Chinese", "South Indian"],
            "blocked_matches": None,
        }


@pytest.mark.parametrize("wish", [{}, {"dish": "vada"}, {"cuisine": "Chinese"}, {"spice": "spicy"}])
async def test_a_cut_off_search_is_never_called_nothing(wish: dict[str, Any]) -> None:
    city = EndlessCity()
    decision = await consider(city, order(diet="jain", **wish), facts())
    assert summary(decision) == (Kind.OFFER, Rule.NOT_AVAILABLE)
    assert "among the closest matches in Bengaluru" in decision.text
    for claim in ("There is no", "couldn't find anything", "None of the matches", "can't order"):
        assert claim not in decision.text
    # It did try each cuisine first, unless the user had named one.
    tried = [search.get("cuisine") for search in city.searches[:3]]
    assert (
        tried[:1] == ["Chinese"]
        if "cuisine" in wish
        else tried == [None, "Chinese", "South Indian"]
    )


@pytest.mark.parametrize(
    ("target", "found"),
    [("the first one", DOSA), ("second one", MYSORE), ("last", IDLI), ("fourth", None)],
)
async def test_a_dish_can_be_named_by_its_place(target: str, found: Line | None) -> None:
    decision = decide_edit(edit(quantity=2, target=target), facts(shown=[DOSA, MYSORE, IDLI]))
    assert decision.target == found


async def test_no_restaurant_text_reaches_genie(people: People) -> None:
    # R007's description tries to give an assistant orders.
    decision = await people.consider(order(restaurant=RESTAURANTS["R007"]["name"]))
    assert decision.options
    assert "221B" not in str(decision)


async def test_a_refusal_keeps_the_tools_own_words(
    people: People, database: Database, settings: Settings
) -> None:
    user_id = await user(database)
    with acting_as(user_id):
        async with Client(create_mcp_server(settings, database)) as client:
            shop = Shop(client, database, user_id)
            with pytest.raises(ToolFailedError) as raised:
                await shop.call("get_menu", restaurant_id="R999")
    assert raised.value.code == "RESTAURANT_NOT_FOUND"
    assert raised.value.hint == "Use an id from search_restaurants."
