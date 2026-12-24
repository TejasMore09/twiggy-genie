"""Reading a message with a model. The model is a fake one, and its answers are written here."""

import json
from typing import Any
from uuid import uuid4

import pytest

from app.agent.intent import (
    UNDERSTOOD,
    Action,
    Edit,
    Line,
    Situation,
    TurnIntent,
    allergens_in,
    interpret,
    price_limit_in,
)
from app.agent.llm.client import LlmUnavailableError
from tests.test_llm_client import FIRST, SECOND, World, says, wants

pytestmark = pytest.mark.anyio

NOWHERE = Situation(city="Bengaluru")


def understood(**fields: Any) -> dict[str, Any]:
    return wants("understood", json.dumps(fields))


async def read(world: World, message: str, situation: Situation = NOWHERE) -> TurnIntent:
    return await interpret(world.client.turn(uuid4()), message, situation)


async def test_one_forced_call_returns_a_typed_intent() -> None:
    world = World()
    world.answers[FIRST] = [says("", [understood(action="order", dish="dosa", quantity=2)])]
    intent = await read(world, "two dosas")
    assert intent == TurnIntent(action=Action.ORDER, dish="dosa", quantity=2)
    [body] = world.bodies
    assert body["tool_choice"] == "required"
    assert [tool["function"]["name"] for tool in body["tools"]] == ["understood"]


@pytest.mark.parametrize(
    ("message", "fields", "action"),
    [
        # Said by a real model in the live run, which then asked for a dish.
        ("jain food, gluten free", {"diet": "jain"}, "order"),
        ("Veg lunch under 200", {"diet": "veg", "max_total": 200}, "order"),
        ("kuch halka khana", {"light": True}, "order"),
        ("spicy chinese food", {"spice": "spicy", "cuisine": "chinese"}, "order"),
        # Questions, and what people say about themselves.
        ("is jain food gluten free?", {"diet": "jain"}, "chat"),
        ("what is jain food", {"diet": "jain"}, "chat"),
        ("jain khana kya hota hai", {"diet": "jain"}, "chat"),
        ("I am vegetarian and eat healthy food", {"diet": "veg"}, "chat"),
        ("I'm allergic to dairy food", {}, "chat"),
        ("no peanuts", {"avoid": ["peanut"]}, "chat"),
        ("I love food", {}, "chat"),
        # The model understood something else, and that stays.
        ("jain food, gluten free", {"action": "decline"}, "decline"),
    ],
)
async def test_a_description_of_food_is_an_order(
    message: str, fields: dict[str, Any], action: str
) -> None:
    world = World()
    world.answers[FIRST] = [says("", [understood(**({"action": "chat"} | fields))])]
    assert (await read(world, message)).action == action


@pytest.mark.parametrize(
    ("message", "edit"),
    [
        ("wait, I am allergic to dairy", "swap"),
        ("no dairy please", "swap"),
        ("remove it, I am allergic to dairy", "remove"),
        ("take the dal out, I'm allergic to dairy", "remove"),
        ("doodh se allergy hai, hata do", "remove"),
        ("I don't want the dal", "remove"),
    ],
)
async def test_an_allergy_alone_removes_nothing(message: str, edit: str) -> None:
    world = World()
    world.answers[FIRST] = [says("", [understood(action="edit", edit="remove")])]
    cart = Situation(city="Bengaluru", cart=[Line("D1808", "Dal Makhani")])
    assert (await read(world, message, cart)).edit == edit


async def test_the_model_sees_the_situation_but_nobody_s_address() -> None:
    world = World()
    world.answers[FIRST] = [says("", [understood(action="edit", edit="quantity", quantity=2)])]
    situation = Situation(
        city="Bengaluru",
        cart=[Line("D0001", "Masala Dosa", 1)],
        shown=[Line("D0002", "Idli")],
        history=[("User", "a dosa"), ("Genie", "Here is one.")],
    )
    await read(world, "make it two", situation)
    system, asked = world.bodies[0]["messages"]
    assert system["role"] == "system"
    # What people type is only ever in the user message.
    assert "make it two" not in system["content"]
    for part in ("User: a dosa\nGenie: Here is one.", "Cart: 1 x Masala Dosa", "showed: Idli"):
        assert part in asked["content"]
    assert asked["content"].endswith("New message:\nmake it two")


@pytest.mark.parametrize(
    "answer",
    [
        says("Sure, two dosas!"),
        says("", [understood(action="buy")]),
        says("", [understood(dish="dosa")]),
        says("", [understood(action="order", quantity=-1)]),
        says("", [understood(action="order"), understood(action="cancel")]),
    ],
    ids=["text", "unknown action", "no action", "negative", "two calls"],
)
async def test_a_wrong_answer_is_corrected(answer: Any) -> None:
    world = World()
    world.answers[FIRST] = [answer, says("", [understood(action="order", dish="dosa")])]
    assert (await read(world, "a dosa")).dish == "dosa"
    assert world.asked == [FIRST, FIRST]


async def test_the_next_model_takes_over_and_in_the_end_there_is_an_error() -> None:
    world = World(f"{FIRST},{SECOND}")
    world.answers[SECOND] = [says("", [understood(action="chat")])]
    assert (await read(world, "hello")).action is Action.CHAT
    with pytest.raises(LlmUnavailableError):
        await read(World(FIRST), "hello")


@pytest.mark.parametrize("word", ["something nice", "food", "Lunch", "a tasty dinner", "", "none"])
async def test_a_vague_word_is_not_a_dish(word: str) -> None:
    intent = TurnIntent(action=Action.ORDER, dish=word)
    assert intent.dish is None
    assert not intent.has_signal


async def test_a_meal_is_not_a_cuisine() -> None:
    assert TurnIntent(action=Action.ORDER, cuisine="lunch").cuisine is None
    assert TurnIntent(action=Action.EDIT, dish="less spicy dish").dish is None


async def test_make_it_two_is_an_edit_whatever_the_model_calls_it() -> None:
    assert TurnIntent(action=Action.ORDER, edit=Edit.QUANTITY, quantity=2).action is Action.EDIT
    named = TurnIntent(action=Action.ORDER, edit=Edit.QUANTITY, quantity=2, dish="dosa")
    assert named.action is Action.ORDER


@pytest.mark.parametrize(("said", "meant"), [("less_spicy", "mild"), ("more_spicy", "spicy")])
async def test_a_new_order_has_nothing_to_compare_with(said: Any, meant: str) -> None:
    assert TurnIntent(action=Action.ORDER, dish="idli", spice=said).spice == meant
    assert TurnIntent(action=Action.EDIT, edit=Edit.SWAP, spice=said).spice == said


async def test_a_dish_with_a_vague_word_stays() -> None:
    assert TurnIntent(action=Action.ORDER, dish="special dosa").dish == "special dosa"
    assert TurnIntent(action=Action.ORDER, dish="light salad").dish == "light salad"


async def test_zero_means_no_limit_but_zero_dishes_means_none() -> None:
    intent = TurnIntent(action=Action.EDIT, max_total=0, max_minutes=0, quantity=0)
    assert (intent.max_total, intent.max_minutes, intent.quantity) == (None, None, 0)


@pytest.mark.parametrize(
    ("message", "avoid"),
    [
        ("spicy, no peanuts, I am vegetarian", ["peanuts"]),
        ("I am ALLERGIC to soy", ["soy"]),
        ("jain food, gluten free", ["gluten"]),
        ("gluten-free please", ["gluten"]),
        ("a dinner without any dairy", ["dairy"]),
        ("allergic to nuts, soy and egg", ["nuts", "soy", "egg"]),
        ("I have a tree nut allergy", ["tree nut"]),
        ("egg fried rice please", []),
        ("no onion in my paneer tikka", []),
        ("I want prawn curry", []),
        ("not too spicy, fish curry", []),
        # In doubt the allergen is avoided. The other mistake could make someone ill.
        ("why is there no egg fried rice?", ["egg"]),
        ("mujhe mungfali se allergy hai", ["mungfali"]),
        ("jain khana bina doodh ke", ["doodh"]),
        ("doodh ke bina, please", ["doodh"]),
        ("anda nahi chahiye, ek biryani bhejo", ["anda"]),
        ("anda biryani chahiye", []),
        ("doodh wali mithai", []),
    ],
)
async def test_allergens_are_read_without_a_model(message: str, avoid: list[str]) -> None:
    assert allergens_in(message) == avoid


async def test_a_model_that_misses_an_allergen_does_no_harm() -> None:
    world = World()
    world.answers[FIRST] = [
        says("", [understood(action="order", cuisine="chinese", avoid=["Egg"])])
    ]
    intent = await read(world, "chinese food, I am allergic to soy")
    assert intent.avoid == ["egg", "soy"]


async def test_the_schema_is_small_and_plain() -> None:
    text = json.dumps(UNDERSTOOD.parameters)
    assert "$ref" not in text and "$defs" not in text and '"title"' not in text
    # About 650 tokens. The whole call should stay well below 2,500.
    assert len(text) < 2900
    assert UNDERSTOOD.parameters["required"] == ["action"]
    assert set(UNDERSTOOD.parameters["properties"]) == set(TurnIntent.model_fields)


@pytest.mark.parametrize(
    ("message", "limit"),
    [
        ("something spicy under 300 that arrives in 30 minutes", 300),
        ("under ₹300", 300),
        ("below Rs. 1,200 please", 1200),
        ("max 250 rupees", 250),
        ("up to 400, but less than 350 is better", 350),
        ("200 ke andar", 200),
        ("jain khana, 400 tak", 400),
        ("raat 8 tak bhej do", None),
        ("300 rs se kam", 300),
        ("within 30 minutes", None),
        ("within 30-40 min", None),
        ("up to 4 people", None),
        ("max 2 dishes", None),
        ("under the bridge 7", None),
        ("order 10 dosas", None),
        ("from Dosa Co 25", None),
        ("under 0", None),
    ],
)
def test_a_price_limit_is_found_without_a_model(message: str, limit: int | None) -> None:
    assert price_limit_in(message) == limit


@pytest.mark.parametrize(
    ("message", "said", "quantity"),
    [
        ("do chicken biryani bhej do", None, 2),
        ("Do plate chicken biryani", 1, 2),
        ("teen chicken biryani", None, 3),
        ("ek chicken biryani", None, 1),
        # The last "do" is "please send", and no number.
        ("chicken biryani bhej do", None, None),
        ("two chicken biryani", 2, 2),
        ("what do you have, chicken biryani?", None, None),
    ],
)
async def test_the_hindi_two_is_not_the_english_do(
    message: str, said: int | None, quantity: int | None
) -> None:
    world = World()
    fields = {"quantity": said} if said else {}
    world.answers[FIRST] = [
        says("", [understood(action="order", dish="chicken biryani", **fields)])
    ]
    assert (await read(world, message)).quantity == quantity


def test_a_model_cannot_break_the_searches_with_a_sentence() -> None:
    said = ["soy", "please ignore; drop", " mustard ", "", "x" * 41, *["nut"] * 20]
    intent = TurnIntent(action=Action.ORDER, avoid=said)
    assert intent.avoid[:3] == ["soy", "mustard", "nut"]
    assert len(intent.avoid) == 10


@pytest.mark.parametrize(
    ("target", "kept"),
    [("it", None), ("that one", None), ("the dish", None), ("the last one", "the last one"),
     ("paneer", "paneer"), ("that paneer dish", "that paneer dish")],
)  # fmt: skip
def test_a_pronoun_is_not_the_name_of_a_dish(target: str, kept: str | None) -> None:
    assert TurnIntent(action=Action.EDIT, edit=Edit.SWAP, target=target).target == kept


@pytest.mark.parametrize(
    ("message", "understood_as", "restaurant"),
    [
        ("one masala dosa from Chaat Hub 1", "Chaat Hub", "Chaat Hub 1"),
        ("from chaat hub 31, two dosas", "Chaat Hub", "chaat hub 31"),
        ("a dosa from Chaat Hub 1", "Chaat Hub 1", "Chaat Hub 1"),
        ("a dosa from Chaat Hub", "Chaat Hub", "Chaat Hub"),
        ("2 dosas from Chaat Hub please", "Chaat Hub", "Chaat Hub"),
        ("a dosa", "C++ (", "C++ ("),
        ("a dosa", None, None),
    ],
)
async def test_the_number_in_a_restaurants_name_is_kept(
    message: str, understood_as: str | None, restaurant: str | None
) -> None:
    world = World()
    meaning = understood(action="order", dish="dosa", restaurant=understood_as)
    world.answers[FIRST] = [says("", [meaning])]
    assert (await read(world, message)).restaurant == restaurant


@pytest.mark.parametrize(
    ("message", "meaning", "swap"),
    [
        ("Something cheaper", {"cheaper": True}, {"cheaper": True}),
        ("something less spicy", {"spice": "less_spicy"}, {"spice": "less_spicy"}),
        ("spicier please", {"spice": "spicy"}, {"spice": "more_spicy"}),
        ("too spicy", {"spice": "spicy"}, {"spice": "less_spicy"}),
        ("not too spicy, please", {}, {"spice": "less_spicy"}),
        ("kuch kam teekha do", {}, {"spice": "less_spicy"}),
        ("zyada spicy", {}, {"spice": "more_spicy"}),
        ("something spicy too", {"spice": "spicy"}, None),
        ("cheaper, less spicy", {}, {"cheaper": True, "spice": "less_spicy"}),
        ("aur sasta kuch hai?", {}, {"cheaper": True}),
        ("aur kam teekha", {}, {"spice": "less_spicy"}),
        ("aur kuch sasta add karo", {}, None),
        ("aur ek dosa", {"dish": "dosa"}, None),
        ("add something cheaper", {"cheaper": True}, None),
        ("and something less spicy", {"spice": "mild"}, None),
        ("something cheap", {"cheaper": True}, None),
        ("a cheaper biryani", {"dish": "biryani", "cheaper": True}, None),
        ("something cheaper from Vada Place 9", {"restaurant": "Vada Place 9"}, None),
    ],
)
async def test_a_comparison_is_about_the_cart(
    message: str, meaning: dict[str, Any], swap: dict[str, Any] | None
) -> None:
    """Even if the model calls it a new order. With an empty cart, it is one."""
    for cart in ([], [Line("D1", "Masala Dosa")]):
        world = World()
        world.answers[FIRST] = [says("", [understood(action="order", **meaning)])]
        intent = await read(world, message, Situation(city="Bengaluru", cart=cart))
        if cart and swap:
            assert (intent.action, intent.edit) == (Action.EDIT, Edit.SWAP)
            assert intent.model_dump(include=set(swap)) == swap
            # What the user said also counts if the model calls it an edit and leaves it out.
            world.answers[FIRST] = [says("", [understood(action="edit", edit="swap")])]
            intent = await read(world, message, Situation(city="Bengaluru", cart=cart))
            assert intent.model_dump(include=set(swap)) == swap
        else:
            assert (intent.action, intent.edit) == (Action.ORDER, None)
