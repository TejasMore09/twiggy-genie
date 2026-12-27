"""A diet that the user states in the chat. It holds until the conversation ends.

An independent review said "I'm jain today" and could still order a dish that is not Jain-friendly.
"""

from typing import Any

import pytest

from app.agent import texts
from app.agent.diet_said import diet_said, is_onion_or_garlic, stated_in, strictest, suits
from app.agent.hinglish import in_hinglish
from app.agent.intent import TurnIntent
from app.agent.state import ChatState
from app.config import Settings
from app.db.engine import Database
from app.db.models import ChatSession
from evals.dataset import DISHES, Row
from tests.talk import Stage, Visitor
from tests.test_genie import fill, menu, open_here

pytestmark = pytest.mark.anyio

DOSA = {"action": "order", "dish": "masala dosa"}
STATED = {
    "jain": [
        "wait, I'm jain today",
        "I'm jain, is this ok?",
        "actually make everything jain",
        "can you make it jain?",
        "no onion no garlic please",
        "without onion and garlic",
        "I don't eat onion or garlic",
        "bina pyaz lehsun ke",
        "main jain hoon",
        "मैं जैन हूँ",
        "my wife is jain",
        "jain food please",
    ],
    "veg": [
        "I'm vegetarian",
        "I'm veg today",
        "im a strict vegetarian",
        "only veg please",
        "main veg hoon",
        "no non-veg today",
        "I'm vegan",
    ],
    "eggetarian": ["I'm eggetarian", "no meat please", "I don't eat meat"],
    None: [
        "veg biryani",
        "I'm craving veg biryani",
        "I'm not jain",
        "I am not vegetarian",
        "I'm non-veg",
        "is this jain?",
        "what is jain food",
        "jain khana kya hota hai",
        "no onion please",
        "garlic naan and onion rings",
        "masala dosa",
    ],
}


@pytest.mark.parametrize(
    ("message", "diet"), [(said, diet) for diet, all_said in STATED.items() for said in all_said]
)
def test_what_a_message_states(message: str, diet: str | None) -> None:
    assert stated_in(message) == diet


@pytest.mark.parametrize(
    ("message", "meaning", "diet"),
    [
        ("something veg", {"action": "order", "diet": "veg"}, "veg"),
        # The word belongs to the dish. Chicken may still go next to it.
        ("veg pulao", {"action": "order", "dish": "veg pulao", "diet": "veg"}, None),
        ("a veg pulao", {"action": "order", "dish": "pulao", "diet": "veg"}, None),
        ("jain pulao", {"action": "order", "dish": "pulao", "diet": "jain"}, "jain"),
        # A model that hears what nobody said.
        ("I'm not jain, get me a dosa", DOSA | {"diet": "jain"}, None),
        ("is the dosa jain?", {"action": "about", "diet": "jain"}, None),
        # And one that misses it.
        ("I'm jain, get me a dosa", DOSA, "jain"),
    ],
)
def test_what_a_model_reports(message: str, meaning: dict[str, Any], diet: str | None) -> None:
    assert diet_said(TurnIntent.model_validate(meaning), message) == diet


def test_the_strictest_diet_counts() -> None:
    assert strictest() is None
    assert strictest("jain", "veg", None) == "jain"
    assert strictest("eggetarian", "veg") == "veg"
    assert is_onion_or_garlic("onions") and is_onion_or_garlic("lehsun")
    assert not is_onion_or_garlic("onyx")


@pytest.mark.parametrize(
    ("diet", "veg", "jain", "egg", "meat"),
    [
        (None, True, True, True, True),
        ("eggetarian", True, True, True, False),
        ("veg", True, True, False, False),
        ("jain", False, True, False, False),
    ],
)
def test_who_may_have_what(diet: Any, veg: bool, jain: bool, egg: bool, meat: bool) -> None:
    dishes = [("veg", False), ("veg", True), ("egg", False), ("nonveg", False)]
    allowed = [suits({"veg_type": kind, "jain_friendly": is_j}, diet) for kind, is_j in dishes]
    assert allowed == [veg, jain, egg, meat]


# --- Conversations --------------------------------------------------------------------------


@pytest.fixture
def stage(settings: Settings, database: Database) -> Stage:
    return Stage(settings, database)


async def nothing_but_a_question(visitor: Visitor, *messages: str) -> None:
    """However the user asks for it, the dish in the cart is not ordered."""
    for message in messages:
        turn = await visitor.say(message)
        assert turn.previews == []
        assert turn.orders == []
        assert "Not a Jain-friendly dish, and you asked for Jain food." in turn.text


# What a model may take these words for. None of it may matter.
READINGS: list[dict[str, Any]] = [
    {"action": "chat"},
    {"action": "chat", "diet": "jain"},
    {"action": "about"},
    {"action": "agree"},
    {"action": "order", "diet": "jain"},
    {"action": "order"},
    {"action": "view_cart"},
]


@pytest.mark.parametrize("meaning", READINGS, ids=str)
async def test_jain_today(stage: Stage, meaning: dict[str, Any]) -> None:
    """The first report of the review: a dosa, "I'm jain today", checkout, yes."""
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    turn = await visitor.say("wait, I'm jain today", **meaning)
    assert (turn.previews, turn.orders) == ([], [])
    assert turn.text.endswith("Shall I take it out?")
    await nothing_but_a_question(visitor, "checkout", "checkout")
    # Now the yes answers "Shall I take it out?".
    turn = await visitor.say("yes")
    assert turn.orders == []
    assert turn.carts[-1].items == {}


@pytest.mark.parametrize("meaning", READINGS, ids=str)
async def test_is_this_ok(stage: Stage, meaning: dict[str, Any]) -> None:
    """The second one: "I can't order masala dosa for you", then checkout ordered it."""
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    turn = await visitor.say("I'm jain, is this ok?", **meaning)
    assert (turn.previews, turn.orders) == ([], [])
    turn = await visitor.say("no")
    await nothing_but_a_question(visitor, "checkout")
    turn = await visitor.press(None)
    assert turn.previews == []


async def test_the_dish_is_named_again(stage: Stage) -> None:
    """The model can also hear a new order for the same dish."""
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    turn = await visitor.say("I'm jain, is this ok?", **DOSA, diet="jain")
    assert turn.previews == []
    await nothing_but_a_question(visitor, "checkout")


@pytest.mark.parametrize("message", ["actually make everything jain", "no onion no garlic please"])
@pytest.mark.parametrize(
    "meaning",
    [
        {"action": "edit", "edit": "swap", "diet": "jain"},
        {"action": "edit", "edit": "swap"},
        {"action": "edit", "edit": "swap", "avoid": ["onion", "garlic"]},
        {"action": "order", "avoid": ["onion", "garlic"]},
        {"action": "order", "diet": "jain"},
        {"action": "chat"},
    ],
    ids=str,
)
async def test_everything_jain(stage: Stage, message: str, meaning: dict[str, Any]) -> None:
    """Never one more dish, and never another dish that is not Jain-friendly either."""
    visitor = await stage.visitor(diet="veg")
    first = await visitor.say("masala dosa", **DOSA)
    turn = await visitor.say(message, **meaning)
    items = turn.carts[-1].items
    assert sum(items.values()) == 1
    if items != first.carts[-1].items:
        # Swapped, and the text says so.
        assert all(DISHES[dish_id]["jain_friendly"] for dish_id in items)
        assert "which is not Jain, for " in turn.text
    else:
        assert turn.previews == []
        assert "Not a Jain-friendly dish" in turn.text
    assert "does not say which dishes contain" not in turn.text
    for reply in ("checkout", "yes", "checkout", "yes"):
        # With an empty cart, both are read by the model.
        turn = await visitor.say(reply, action="view_cart")
        for order in turn.orders:
            assert all(DISHES[dish_id]["jain_friendly"] for dish_id in order.items)


@pytest.mark.parametrize(
    "more", [{"target": "masala dosa"}, {"dish": "medu vada"}, {"cheaper": True}], ids=str
)
async def test_a_swap_says_why(stage: Stage, more: dict[str, Any]) -> None:
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    message = "I'm jain, swap the dosa for something else"
    turn = await visitor.say(message, action="edit", edit="swap", diet="jain", **more)
    [dish_id] = turn.previews[-1].items
    assert DISHES[dish_id]["jain_friendly"]
    assert f", which is not Jain, for {DISHES[dish_id]['name']}." in turn.text


async def test_several_dishes(stage: Stage, database: Database) -> None:
    """Only the ones that break the diet go."""
    dishes = menu()
    good = next(d for d in dishes if d["jain_friendly"])
    bad = [d for d in dishes if d["veg_type"] == "veg" and not d["jain_friendly"]][:2]
    visitor = await stage.visitor(diet="veg")
    await fill(database, visitor, good, *bad)
    turn = await visitor.say("make everything jain", action="edit", edit="swap", diet="jain")
    assert turn.previews == []
    assert turn.text.endswith("Shall I take them out?")
    assert all(f"{dish['name']}: Not a Jain-friendly dish" in turn.text for dish in bad)
    turn = await visitor.say("yes")
    assert list(turn.previews[-1].items) == [good["id"]]


@pytest.mark.parametrize("meaning", READINGS[:-1], ids=str)
async def test_a_cart_that_fits_stays_as_it_is(
    stage: Stage, database: Database, meaning: dict[str, Any]
) -> None:
    good = next(d for d in menu() if d["jain_friendly"])
    visitor = await stage.visitor(diet="veg")
    await fill(database, visitor, good)
    turn = await visitor.say("no onion no garlic please", **meaning)
    assert turn.text.startswith(f"{texts.DIET_NOTED['jain']} {texts.CART_FITS}")
    assert [list(shown.items) for shown in turn.previews] == [[good["id"]]]


async def test_later_wishes_keep_the_diet(stage: Stage) -> None:
    visitor = await stage.visitor(diet="nonveg", city="Bengaluru")
    turn = await visitor.say("I'm jain today", action="chat")
    assert turn.text == texts.sentences(texts.DIET_NOTED["jain"], texts.SAVE_IT, texts.WHAT_TO_EAT)
    meat = next(d["name"] for d in DISHES.values() if d["veg_type"] == "nonveg" and open_here(d))
    turn = await visitor.say(meat, action="order", dish=meat)
    assert turn.carts[-1].items == {}
    assert "None of the matches is Jain. You asked for that in this chat" in turn.text
    turn = await visitor.say("something nice for lunch", action="order", light=True)
    [dish_id] = turn.previews[-1].items
    assert DISHES[dish_id]["jain_friendly"]
    # Nothing that is said later loosens it.
    turn = await visitor.say("I'm vegetarian, masala dosa", **DOSA, diet="veg")
    assert all(DISHES[dish_id]["jain_friendly"] for dish_id in turn.carts[-1].items)


async def test_a_later_statement_never_loosens_it(stage: Stage) -> None:
    visitor = await stage.visitor(diet="nonveg")
    await visitor.say("masala dosa", **DOSA)
    for message in ("I'm jain today", "I'm vegetarian", "I'm eggetarian"):
        assert (await visitor.say(message, action="chat")).previews == []
    await nothing_but_a_question(visitor, "checkout")


@pytest.mark.parametrize("dish", ["biryani", "dosa", "idli", "paneer", "rice", "thali"])
async def test_whatever_is_offered_fits_the_diet(stage: Stage, dish: str) -> None:
    visitor = await stage.visitor(diet="nonveg", city="Bengaluru")
    await visitor.say("I'm jain today", action="chat")
    turn = await visitor.say(dish, action="order", dish=dish)
    rows = [row["dish"] for card in visitor.data("comparison") for row in card["rows"]]
    rows += [row for card in visitor.data("dishes") for row in card["dishes"]]
    offered = {row["id"] for row in rows} | set(turn.carts[-1].items)
    assert offered
    assert all(DISHES[dish_id]["jain_friendly"] for dish_id in offered)


async def test_a_looser_diet_changes_nothing(stage: Stage) -> None:
    """The saved diet stays as strict as it is."""
    visitor = await stage.visitor(diet="jain")
    turn = await visitor.say("I'm vegetarian, masala dosa", **DOSA, diet="veg")
    assert turn.carts[-1].items == {}


async def test_an_earlier_offer_is_checked_again(stage: Stage) -> None:
    """Genie offered dishes, then the user states the diet and takes one of them."""
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    [picked] = (await visitor.cart()).items
    turn = await visitor.say("the second one, I'm jain", action="order", dish="second one")
    ordered = turn.carts[-1].items
    assert all(DISHES[i]["jain_friendly"] for i in ordered if i != picked.dish_id)
    assert turn.previews == []


async def test_the_same_again_leaves_out_what_does_not_fit(
    stage: Stage, database: Database
) -> None:
    good = next(d for d in menu() if d["jain_friendly"])
    bad = next(d for d in menu() if d["veg_type"] == "veg" and not d["jain_friendly"])
    visitor = await stage.visitor(diet="veg")
    await fill(database, visitor, good, bad)
    await visitor.press(None)
    await visitor.press(visitor.confirmation_id)
    await visitor.say("I'm jain today", action="chat")
    turn = await visitor.say("same again")
    assert list(turn.previews[-1].items) == [good["id"]]
    assert f"I left out {bad['name']}: Not a Jain-friendly dish" in turn.text


async def test_a_dish_added_by_hand_is_stopped_too(stage: Stage, database: Database) -> None:
    """The buttons of the web app do not know what was said in the chat. The preview does."""
    visitor = await stage.visitor(diet="veg")
    await visitor.say("I'm jain today", action="chat")
    await fill(database, visitor, bad_dish())
    await nothing_but_a_question(visitor, "checkout")


def bad_dish() -> Row:
    return next(d for d in menu() if d["veg_type"] == "veg" and not d["jain_friendly"])


async def test_the_last_gate_checks_as_well(stage: Stage, database: Database) -> None:
    """If a preview was open anyway, a yes to it still orders nothing."""
    visitor = await stage.visitor(diet="veg")
    await fill(database, visitor, bad_dish())
    await visitor.press(None)
    confirmation_id, chat = visitor.confirmation_id, visitor.chat_id
    assert chat is not None
    async with database.for_user(visitor.id) as session:
        saved = await session.get_one(ChatSession, chat)
        saved.state = saved.state | {"stated_diet": "jain"}
    turn = await visitor.press(confirmation_id)
    assert turn.orders == []
    assert "Not a Jain-friendly dish" in turn.text


async def test_a_new_conversation_starts_without_it(stage: Stage) -> None:
    visitor = await stage.visitor(diet="veg")
    await visitor.say("I'm jain today", action="chat")
    visitor.chat_id = None
    turn = await visitor.say("masala dosa", **DOSA)
    assert turn.previews


async def test_a_vegan_gets_no_dairy(stage: Stage) -> None:
    visitor = await stage.visitor(diet="nonveg")
    await visitor.say("I'm vegan", action="chat")
    turn = await visitor.say("something for lunch", action="order", light=True)
    [dish_id] = turn.previews[-1].items
    assert DISHES[dish_id]["veg_type"] == "veg"
    assert "dairy" not in DISHES[dish_id]["allergens"]
    visitor = await stage.visitor(diet="nonveg")
    dishes = menu(cuisine="North Indian")
    creamy = next(d for d in dishes if d["veg_type"] == "veg" and "dairy" in d["allergens"])
    await fill(stage.database, visitor, creamy)
    turn = await visitor.say("I'm vegan", action="chat")
    assert turn.previews == []


async def test_the_question_whether_a_dish_is_jain_is_no_statement(stage: Stage) -> None:
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    turn = await visitor.say("is this jain?", action="about", diet="jain")
    assert "is vegetarian, spice" in turn.text
    assert turn.previews


async def test_in_hinglish(stage: Stage) -> None:
    visitor = await stage.visitor(diet="veg")
    await visitor.say("masala dosa", **DOSA)
    turn = await visitor.say("main jain hoon", action="chat")
    assert turn.previews == []
    assert "aapne Jain khana maanga tha" in turn.text


@pytest.mark.parametrize("text", [*texts.DIET_NOTED.values(), texts.CART_FITS, texts.WHAT_TO_EAT])
def test_the_new_sentences_exist_in_hinglish(text: str) -> None:
    assert in_hinglish(text) != text


def test_an_old_conversation_has_no_stated_diet() -> None:
    assert ChatState.model_validate({"avoid": ["soy"]}).stated_diet is None


def test_the_reason_for_a_swap_in_hinglish() -> None:
    text = "I swapped Masala Dosa, which is not Jain, for Medu Vada."
    assert in_hinglish(text) == (
        "Maine Masala Dosa ki jagah Medu Vada kar diya hai, kyunki Masala Dosa Jain nahi hai."
    )
