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
    # About 600 tokens. The whole call should stay well below 2,500.
    assert len(text) < 2800
    assert UNDERSTOOD.parameters["required"] == ["action"]
    assert set(UNDERSTOOD.parameters["properties"]) == set(TurnIntent.model_fields)
