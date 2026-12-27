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
from app.domain.profile_words import parse_allergens
from app.domain.vocabulary import Allergen
from tests.test_llm_client import FIRST, SECOND, World, says, wants

pytestmark = pytest.mark.anyio

NOWHERE = Situation(city="Bengaluru")
WITH_DOSA = Situation(city="Bengaluru", cart=[Line("D1", "Masala Dosa (Regular)")])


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


@pytest.mark.parametrize(
    "word",
    [
        "something nice",
        "food",
        "Lunch",
        "a tasty dinner",
        "",
        "none",
        "garam garam khana",
        "something else",
    ],
)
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
        ("allergy hai moongfali se", ["mungfali"]),
        ("doodh ki allergy h", ["doodh"]),
        ("dahi aur anda nahi", ["dahi", "anda"]),
        ("mungfali na ho", ["mungfali"]),
        ("anda mat dalna", ["anda"]),
        ("doodh wala kuch nahi, doodh wala nahi", ["doodh"]),
        ("jhinga nahi khata", ["jhinga"]),
        ("मुझे मूँगफली से एलर्जी है", ["mungfali"]),
        ("बिना दूध के कुछ", ["doodh"]),
        ("अंडा और दही नहीं चाहिए", ["anda", "dahi"]),
        # These ask for the food.
        ("paneer nahi hai kya", []),
        ("paneer chahiye, nahi to dosa", []),
        ("nahi, paneer do", []),
        ("chicken nahi, anda biryani", []),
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
        ("300 rupaye tak", 300),
        ("300 rupay ke andar", 300),
        ("teen sau ke andar", 300),
        ("dhai sau tak", 250),
        ("ek hazaar do sau se kam", 1200),
        ("sau rupaye mein kuch", 100),
        ("₹250 ke neeche", 250),
        ("300 se zyada nahi", 300),
        ("mera budget 400 hai", 400),
        ("my budget is 1,500", 1500),
        ("तीन सौ रुपये तक", 300),
        ("300 के अंदर", 300),
        ("300 se zyada", None),
        ("30 minute ke andar", None),
        ("budget for 2 people", None),
        ("Chaat Hub 105 mein kya hai", None),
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
        ("chhe plate chicken biryani", None, 6),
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


@pytest.mark.parametrize(
    ("message", "number"),
    [
        ("do kar do", 2),
        ("haan, do kar do bhai", 2),
        ("nahi, teen plate kr do", 3),
        ("दो कर दो", 2),
        ("4 kar do please", 4),
        # A yes, a yes with a place, and a dish.
        ("kar do", None),
        ("order kar do", None),
        ("do dosa kar do", None),
        ("do kar do aur ek vada", None),
        ("300 kar do", None),
    ],
)
async def test_make_it_two_in_hindi_is_no_yes(message: str, number: int | None) -> None:
    world = World()
    world.answers[FIRST] = [says("", [understood(action="agree")])] * 2
    intent = await read(world, message, WITH_DOSA)
    if number is None:
        assert (intent.action, intent.quantity) == (Action.AGREE, None)
    else:
        assert (intent.action, intent.edit) == (Action.EDIT, Edit.QUANTITY)
        assert intent.quantity == number
    # Without a cart it stays a yes to the dish that Genie offered.
    intent = await read(world, message)
    assert (intent.action, intent.quantity) == (Action.AGREE, number)


@pytest.mark.parametrize(
    ("message", "said", "meant"),
    [
        (
            "dosa badal ke idli kar do",
            {"action": "edit", "edit": "swap", "dish": "Masala Dosa", "also": ["Idli"]},
            {"dish": "Idli", "target": "Masala Dosa", "also": []},
        ),
        (
            "saath mein ek vada bhi",
            {"action": "order", "dish": "vada", "also": ["Masala Dosa"]},
            {"dish": "vada", "also": []},
        ),
        (
            "a vada and one more dosa",
            {"action": "order", "dish": "vada", "also": ["Masala Dosa"]},
            {"dish": "vada", "also": ["Masala Dosa"]},
        ),
        # "Chawal" is rice. A dish that is not in the cart stays, whatever the user called it.
        (
            "ek vada aur chawal",
            {"action": "order", "dish": "vada", "also": ["rice"]},
            {"dish": "vada", "also": ["rice"]},
        ),
        (
            "swap the dosa for another masala dosa",
            {"action": "edit", "edit": "swap", "dish": "masala dosa"},
            {"dish": "masala dosa", "also": []},
        ),
        # The same message, understood in other ways by the same model.
        (
            "saath mein ek vada bhi",
            {"action": "order", "dish": "Masala Dosa", "quantity": 1, "also": ["vada"]},
            {"dish": "vada", "quantity": 1, "also": []},
        ),
        (
            "dosa badal ke idli kar do",
            {"action": "edit", "edit": "swap", "target": "dosa"},
            {"dish": "idli", "target": "dosa"},
        ),
        (
            "dosa ki jagah ek medu vada chahiye",
            {"action": "edit", "edit": "swap", "target": "dosa"},
            {"dish": "medu vada"},
        ),
        (
            "nahi yaar mehenga hai, sasta wala do",
            {"action": "order", "dish": "masala dosa", "cheaper": True},
            {"action": "edit", "edit": "swap", "cheaper": True},
        ),
        # It repeats what was said of the first dish, and names the new one only here.
        (
            "saath mein ek vada bhi",
            {"action": "order", "spice": "spicy", "max_total": 300, "also": ["vada"]},
            {"dish": "vada", "spice": None, "max_total": None, "also": []},
        ),
        (
            "saath mein ek vada bhi, 200 ke andar",
            {"action": "order", "max_total": 200, "also": ["vada"]},
            {"dish": "vada", "max_total": 200},
        ),
        (
            "something spicy and a coffee",
            {"action": "order", "spice": "spicy", "also": ["coffee"]},
            {"dish": None, "spice": "spicy", "also": ["coffee"]},
        ),
        (
            "theek nahi hai, kuch aur dikhao",
            {"action": "order", "dish": "something else"},
            {"action": "edit", "edit": "swap", "dish": None},
        ),
        (
            "show me something else under 200",
            {"action": "order", "max_total": 200},
            {"action": "edit", "edit": "swap", "max_total": 200},
        ),
        # The user names the dosa, so this is a wish of its own, and nothing leaves the cart.
        (
            "sasta masala dosa chahiye",
            {"action": "order", "dish": "masala dosa", "cheaper": True},
            {"action": "order", "dish": "masala dosa"},
        ),
        # One more of the same is what this says.
        (
            "ek aur",
            {"action": "order", "dish": "Masala Dosa", "quantity": 1},
            {"action": "order", "dish": "Masala Dosa", "quantity": 1},
        ),
        # In Hindi letters we cannot see that the dosa was named, so the model is believed.
        (
            "एक मसाला डोसा और एक कॉफी",
            {"action": "order", "dish": "masala dosa", "also": ["coffee"]},
            {"dish": "masala dosa", "also": ["coffee"]},
        ),
        ("kitne ka padega?", {"action": "about", "target": "Masala Dosa"}, {"action": "view_cart"}),
        ("kitne ka padega?", {"action": "about", "dish": "dosa"}, {"action": "view_cart"}),
        ("how much is the idli?", {"action": "about", "dish": "idli"}, {"action": "about"}),
        ("how much is it in total?", {"action": "chat"}, {"action": "view_cart"}),
        (
            "theek nahi hai, kuch aur dikhao",
            {"action": "decline"},
            {"action": "edit", "edit": "swap"},
        ),
        ("I don't want anything else", {"action": "decline"}, {"action": "decline"}),
        ("theek nahi hai, kuch aur dikhao", {"action": "chat"}, {"action": "edit", "edit": "swap"}),
        ("show me something else", {"action": "chat"}, {"action": "edit", "edit": "swap"}),
        ("kya kuch aur hai?", {"action": "chat"}, {"action": "chat", "edit": None}),
        ("tell me something else about you", {"action": "chat"}, {"action": "chat"}),
        ("kuch aur nahi chahiye", {"action": "decline"}, {"action": "decline"}),
    ],
)
async def test_what_is_in_the_cart_already_is_not_mixed_up(
    message: str, said: dict[str, Any], meant: dict[str, Any]
) -> None:
    world = World()
    fields = said | {"also": [{"dish": dish} for dish in said.get("also", [])]}
    world.answers[FIRST] = [says("", [understood(**fields)])]
    intent = await read(world, message, WITH_DOSA)
    found = intent.model_dump() | {"also": [extra.dish for extra in intent.also]}
    assert {name: found[name] for name in meant} == meant


@pytest.mark.parametrize(
    ("message", "quantity"),
    [
        ("teen sau ke andar masala dosa bhejo", None),
        ("तीन सौ के अंदर मसाला डोसा भेजो", None),
        ("teen hazaar tak party ke liye dosa", None),
        ("teen masala dosa, teen sau ke andar", 3),
        ("3 dosa, teen sau tak", 3),
        ("teen log hain, dosa bhejo", 3),
        ("three dosas for do sau", 3),
    ],
)
async def test_the_three_of_three_hundred_is_no_quantity(
    message: str, quantity: int | None
) -> None:
    """Asked seven times, the model said three dosas six times."""
    world = World()
    world.answers[FIRST] = [says("", [understood(action="order", dish="dosa", quantity=3)])]
    assert (await read(world, message)).quantity == quantity


@pytest.mark.parametrize(
    ("message", "dish"),
    [
        ("the first one", "first one"),
        ("pehla wala", "first one"),
        ("dusra wala de do", "second one"),
        ("no, the 2nd", "second one"),
        ("दूसरा वाला", "second one"),
        ("doosri wali dedo", "second one"),
        # There is no third one, and the others say something else as well.
        ("teesra wala", None),
        ("add the second one", None),
        ("dusra wala hata do", None),
        ("pehla wala kaisa hai", None),
        ("second", "second one"),
    ],
)
async def test_a_place_in_the_list_is_read_without_a_model(message: str, dish: str | None) -> None:
    """The model repeats the limits of the request before."""
    world = World()
    repeated = {"action": "order", "dish": "rice", "avoid": ["milk"], "max_total": 300}
    world.answers[FIRST] = [says("", [understood(**repeated)])]
    lines = [Line("D1", "Fried Rice"), Line("D2", "Chilli Paneer")]
    intent = await read(world, message, Situation(city="Pune", cart=lines[:1], shown=lines))
    if dish:
        assert intent == TurnIntent(action=Action.ORDER, dish=dish)
    else:
        assert intent.max_total == 300


def test_an_allergen_in_hindi_letters_is_not_lost() -> None:
    """A model may copy the word. The first is checked, and the second leads to a warning."""
    intent = TurnIntent(action=Action.ORDER, avoid=["मूंगफली", "तिल", "प्याज"])
    assert parse_allergens(intent.avoid) == ([Allergen.PEANUT], ["til", "प्याज"])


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
        ("a dosa", "Dosa++ (", "Dosa++ ("),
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
