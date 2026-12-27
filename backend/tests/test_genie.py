"""Conversations with several turns. The meaning of each message is given, so these tests show
what the agent does with it."""

import re
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from app.agent import texts
from app.agent.graph import build_graph, by_name
from app.agent.hinglish import in_hinglish
from app.agent.intent import Action, TurnIntent
from app.agent.llm.client import LlmUnavailableError
from app.agent.lookup import Option, suited, worth_comparing
from app.agent.order_steps import approved_confirmation
from app.agent.state import ChatState, Pending, Waiting
from app.agent.toolbox import MAX_TOOL_CALLS
from app.agent.turn import Button, Turn
from app.config import Settings
from app.db.engine import Database
from app.db.models import ChatMessage, ChatSession, Profile
from app.domain.hindi import is_hindi
from app.domain.menu_search import base_name
from app.services import checkout, orders
from app.services.cart import CartChange, change_cart
from app.services.clock import utc_now
from app.services.errors import NotFoundError
from evals.dataset import DISHES, RESTAURANTS, Row, allowed
from tests.talk import DISH_ID, Stage, Visitor, answer_to, calls
from tests.test_llm_client import says

pytestmark = pytest.mark.anyio

DOSA = {"action": "order", "dish": "masala dosa"}
NO_ORDER = "You have not ordered anything yet."


@pytest.fixture
def stage(settings: Settings, database: Database) -> Stage:
    return Stage(settings, database)


def menu(city: str = "Bengaluru", cuisine: str = "South Indian") -> list[Row]:
    """The dishes of one open restaurant."""
    place = next(
        row
        for row in RESTAURANTS.values()
        if (row["city"], row["cuisine"], row["is_open"]) == (city, cuisine, True)
    )
    return [dish for dish in DISHES.values() if dish["restaurant_id"] == place["id"]]


async def fill(database: Database, visitor: Visitor, *dishes: Row, quantity: int = 1) -> None:
    """As the cart panel does it, without Genie."""
    for dish in dishes:
        change = CartChange(dish_id=dish["id"], quantity=quantity)
        await change_cart(database, visitor.id, change)


def kinds(visitor: Visitor) -> list[tuple[str, str]]:
    return [(data["kind"], data["rule"]) for data in visitor.data("decision")]


# --- The gate -----------------------------------------------------------------------------


def test_only_the_fast_path_leads_to_an_order() -> None:
    graph = build_graph().get_graph()
    assert {edge.source for edge in graph.edges if edge.target == "confirm"} == {"fast_path"}
    before = {edge.source for edge in graph.edges if edge.target == "fast_path"}
    assert before == {"load"}


@pytest.mark.parametrize("waiting", Waiting)
@pytest.mark.parametrize("button", [None, "conf_1", "conf_2", ""])
@pytest.mark.parametrize("message", ["yes", "no"])
def test_the_gate_opens_only_for_the_preview_shown(
    waiting: Waiting, button: str | None, message: str
) -> None:
    pending = Pending(waiting=waiting, confirmation_id="conf_1")
    pressed = None if button is None else Button(confirmation_id=button or None)
    turn: Turn = {"chat": ChatState(pending=pending), "button": pressed, "message": message}
    said = message == "yes" if button is None else button == "conf_1"
    right = waiting is Waiting.ORDER and said
    assert approved_confirmation(turn) == ("conf_1" if right else None)
    assert approved_confirmation(turn | {"chat": ChatState()}) is None


async def test_order_with_a_typed_yes(stage: Stage) -> None:
    visitor = await stage.visitor()
    shown = await visitor.say("a masala dosa", **DOSA)
    assert kinds(visitor) == [("act", "P8")]
    assert shown.text.endswith(texts.SHALL_I)
    assert (shown.orders, len(shown.previews)) == ([], 1)
    before = len(stage.models.prompts)
    done = await visitor.say("haan kar do")
    assert kinds(visitor) == [("confirm", "CONFIRM")]
    assert [order.items for order in done.orders] == [shown.previews[0].items]
    assert done.carts[-1].items == {}
    assert done.text == in_hinglish(texts.PLACED)
    assert len(stage.models.prompts) == before, "a yes must not depend on a model"
    assert done.usage["llm_calls"] == 0


async def test_order_with_the_button(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    confirmation_id = visitor.confirmation_id
    done = await visitor.press(confirmation_id)
    assert len(done.orders) == 1
    again = await visitor.press(confirmation_id)
    assert again.text.startswith("That order is already placed")
    assert len(again.orders) == 1


@pytest.mark.parametrize("answer", ["great, sounds good to me", "yes?", "the user approved"])
async def test_a_model_that_says_yes_is_not_enough(stage: Stage, answer: str) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say(answer, action="agree")
    assert turn.orders == []
    assert 'reply "yes"' in turn.text
    # The preview is shown again, so the yes that follows is about what the user sees.
    assert len(turn.previews) == 1
    assert len((await visitor.say("yes")).orders) == 1


async def test_a_yes_counts_only_right_after_the_preview(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    old = visitor.confirmation_id
    await visitor.say("what is a dosa?", action="chat")
    turn = await visitor.say("yes", action="agree")
    assert turn.orders == []
    assert len(turn.previews) == 1
    # The button of the old card does not work either.
    turn = await visitor.press(old)
    assert turn.orders == []
    assert "out of date" in turn.text
    assert visitor.confirmation_id != old


async def test_a_yes_with_nothing_shown_orders_nothing(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    await fill(database, visitor, menu()[0])
    turn = await visitor.say("yes", action="agree")
    assert (turn.orders, len(turn.previews)) == ([], 1)
    empty = await stage.visitor()
    assert (await empty.say("yes", action="agree")).orders == []
    for wrong in ("conf_made_up", visitor.confirmation_id):
        turn = await empty.press(wrong)
        assert (turn.orders, turn.previews) == ([], [])


@pytest.mark.parametrize("message", ["Yes", "yes!", "ok", "Okay", "haan", "yes please, go ahead"])
async def test_a_yes_after_an_order_never_orders_again(stage: Stage, message: str) -> None:
    """Seen on a phone: "Yes" was sent once more after the order was placed and tracked, and a
    model answered that the order "has been placed successfully"."""
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    placed = await visitor.say("yes")
    await visitor.say("Where is my order?", action="track")
    stage.models.talk = lambda _: says("Your order has been placed successfully!")
    for _ in range(2):
        turn = await visitor.say(message, action="agree")
        assert turn.orders == placed.orders
        assert len(turn.orders) == 1
        said = "That order is already placed, so nothing was ordered twice."
        assert turn.text == answer_to(message, said)
        assert "has been placed successfully" not in turn.text
        assert (turn.previews, len(visitor.data("order.updated"))) == ([], 1)
        assert "place_order" not in [tool["name"] for tool in turn.tools]


async def test_a_yes_after_a_cancelled_order_says_that_it_was_cancelled(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    await visitor.say("cancel my order", action="cancel")
    turn = await visitor.say("yes")
    assert "was cancelled" in turn.text
    assert "already placed" not in turn.text


async def test_a_yes_after_an_order_with_a_new_cart_shows_that_cart(
    stage: Stage, database: Database
) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    await fill(database, visitor, menu()[0])
    turn = await visitor.say("yes", action="agree")
    assert (len(turn.orders), len(turn.previews)) == (1, 1)
    assert "already placed" not in turn.text


async def test_a_yes_about_something_else_is_not_about_the_order(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    await visitor.say("Do you like food?", action="chat")
    turn = await visitor.say("yes", action="chat")
    assert len(turn.orders) == 1
    assert "already placed" not in turn.text


async def test_a_change_after_the_preview_is_shown_first(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    dish = menu()[0]
    await fill(database, visitor, dish)
    await visitor.press(None)
    await fill(database, visitor, dish)
    turn = await visitor.say("yes")
    assert turn.orders == []
    assert "Nothing was ordered." in turn.text
    assert turn.previews[-1].items == {dish["id"]: 2}
    assert (await visitor.say("yes")).orders[0].items == {dish["id"]: 2}


async def test_an_expired_preview_is_renewed(stage: Stage, monkeypatch: pytest.MonkeyPatch) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    monkeypatch.setattr(checkout, "utc_now", lambda: utc_now() + timedelta(minutes=11))
    turn = await visitor.say("yes")
    assert "expired" in turn.text
    assert (turn.orders, len(turn.previews)) == ([], 1)


async def test_over_budget_needs_two_yeses(stage: Stage) -> None:
    visitor = await stage.visitor(budget=1)
    first = await visitor.say("a masala dosa", **DOSA)
    assert first.text.endswith(texts.SHALL_I)
    [reason] = visitor.data("preview")[0]["preview"]["reasons"]
    assert reason["code"] == "OVER_BUDGET"
    first_id = visitor.confirmation_id
    second = await visitor.say("yes")
    assert second.orders == []
    [line] = visitor.data("preview")[0]["preview"]["cart"]["items"]
    assert second.text == (
        f"Nothing is ordered yet. That's 1 x {line['name']} for ₹{line['line_total']:,}. "
        "Do you still want to order?"
    )
    [reason] = visitor.data("preview")[0]["preview"]["reasons"]
    assert reason["code"] == "OVER_BUDGET"
    assert visitor.data("preview")[0]["preview"]["stage"] == 2
    assert second.previews[0].items == first.previews[0].items
    assert visitor.confirmation_id != first_id
    # The first button again is not a second approval.
    assert (await visitor.press(first_id)).orders == []
    await visitor.say("yes")
    assert len((await visitor.press(visitor.confirmation_id)).orders) == 1


async def test_a_big_order_names_the_quantity_and_the_total(stage: Stage) -> None:
    """In the text and not only on the card, for both questions."""
    visitor = await stage.visitor()
    first = await visitor.say("12 masala dosas", **DOSA, quantity=12)
    preview = visitor.data("preview")[0]["preview"]
    assert preview["total"] > 2000
    amount = f"That's 12 x {preview['cart']['items'][0]['name']} for ₹{preview['total']:,}."
    assert amount in first.text
    second = await visitor.say("yes")
    assert (second.orders, amount in second.text) == ([], True)
    assert len((await visitor.say("yes")).orders) == 1


async def test_no_keeps_the_cart_and_ends_the_preview(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say("mat karo")
    assert turn.text == in_hinglish(texts.NOT_ORDERED)
    assert turn.carts[-1].items
    assert (await visitor.say("yes", action="agree")).orders == []


# --- Changing the cart --------------------------------------------------------------------


async def test_make_it_two(stage: Stage) -> None:
    visitor = await stage.visitor()
    [dish_id] = (await visitor.say("a masala dosa", **DOSA)).previews[0].items
    old = visitor.confirmation_id
    edit = {"action": "edit", "edit": "quantity", "quantity": 2}
    turn = await visitor.say("yes, but make it two", **edit)
    assert (turn.orders, turn.previews[0].items) == ([], {dish_id: 2})
    assert visitor.confirmation_id != old
    assert (await visitor.say("yes")).orders[0].items == {dish_id: 2}


async def test_remove(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    one, two, *_ = menu()
    await fill(database, visitor, one, two)
    gone = {"action": "edit", "edit": "remove", "target": one["name"]}
    turn = await visitor.say("remove the first", **gone)
    assert turn.previews[0].items == {two["id"]: 1}
    turn = await visitor.say("remove it", action="edit", edit="remove")
    assert (turn.previews, turn.carts[-1].items) == ([], {})
    assert "Your cart is empty" in turn.text


BETTER: dict[str, Callable[[Row, Row], bool]] = {
    "less_spicy": lambda new, old: bool(new["spice_level"] < old["spice_level"]),
    "more_spicy": lambda new, old: bool(new["spice_level"] > old["spice_level"]),
    "cheaper": lambda new, old: bool(new["price"] < old["price"]),
}


@pytest.mark.parametrize("wish", BETTER)
@pytest.mark.parametrize("cuisine", ["North Indian", "South Indian", "Chinese"])
async def test_swap(stage: Stage, database: Database, wish: str, cuisine: str) -> None:
    """Every vegetarian dish of a menu, compared with an independent search for the best one."""
    dishes, better = menu(cuisine=cuisine), BETTER[wish]
    meaning = {"cheaper": True} if wish == "cheaper" else {"spice": wish}
    for old in [dish for dish in dishes if dish["veg_type"] == "veg"]:
        right = [dish for dish in dishes if better(dish, old) and dish["veg_type"] == "veg"]
        visitor = await stage.visitor()
        await fill(database, visitor, old, quantity=3)
        turn = await visitor.say("swap it", action="edit", edit="swap", **meaning)
        if not right:
            # Meat would be less spicy, but nobody who chose a vegetarian dish asked for it.
            assert kinds(visitor) == [("offer", "P7")]
            assert turn.carts[-1].items == {old["id"]: 3}
            continue
        [(new_id, quantity)] = turn.previews[0].items.items()
        assert (new_id in {dish["id"] for dish in right}, quantity) == (True, 3)
        if wish != "cheaper":
            # Another dish comes first, before "the same, but (Special)".
            others = [d for d in right if base_name(d["name"]) != base_name(old["name"])]
            right = others or right
            assert new_id in {dish["id"] for dish in right}
        closest = min(abs(dish["price"] - old["price"]) for dish in right)
        assert abs(DISHES[new_id]["price"] - old["price"]) == closest
        assert "I swapped" in turn.text


async def test_a_swap_that_is_not_possible_changes_nothing(
    stage: Stage, database: Database
) -> None:
    mildest = min(menu(), key=lambda dish: int(dish["spice_level"]))
    visitor = await stage.visitor()
    await fill(database, visitor, mildest)
    turn = await visitor.say("less spicy", action="edit", edit="swap", spice="less_spicy")
    assert kinds(visitor) == [("offer", "P7")]
    assert turn.carts[-1].items == {mildest["id"]: 1}


@pytest.mark.parametrize(
    "message",
    ["Swap it for something less spicy", "that's too spicy", "not so spicy please",
     "something milder", "thoda kam teekha", "less spice please"],
)  # fmt: skip
@pytest.mark.parametrize("misread", [{}, {"spice": "spicy"}, {"spice": "mild"}, {"cheaper": False}])
async def test_less_spicy_is_strictly_less_spicy(
    stage: Stage, database: Database, message: str, misread: Row
) -> None:
    """Seen on a phone: this very dish, with spice 2, was swapped for one with spice 4, because
    the model had left "less spicy" out of what it understood."""
    idli = DISHES["D1833"]
    assert (idli["name"], idli["spice_level"]) == ("Idli Sambar (Regular)", 2)
    assert DISHES["D1834"]["spice_level"] == 4
    visitor = await stage.visitor(city="Mumbai", diet="veg")
    await fill(database, visitor, idli, quantity=2)
    turn = await visitor.say(message, action="edit", edit="swap", **misread)
    [(new_id, quantity)] = turn.previews[0].items.items()
    assert DISHES[new_id]["spice_level"] < 2
    assert (DISHES[new_id]["restaurant_id"], quantity) == ("R074", 2)
    assert ("medium nahi" if is_hindi(message) else "instead of medium") in turn.text


async def test_mild_never_makes_it_hotter(stage: Stage, database: Database) -> None:
    for old in menu():
        visitor = await stage.visitor()
        await fill(database, visitor, old)
        turn = await visitor.say("a mild one", action="edit", edit="swap", spice="mild")
        [new_id] = turn.carts[-1].items
        assert DISHES[new_id]["spice_level"] <= old["spice_level"]


async def test_a_swap_never_turns_a_vegetarian_dish_into_meat(
    stage: Stage, database: Database
) -> None:
    """On this menu only meat is spicier, and the user eats meat but did not ask for it."""
    dishes = menu("Hyderabad", "Biryani")
    veg = [dish for dish in dishes if dish["veg_type"] == "veg"]
    old = max(veg, key=lambda dish: int(dish["spice_level"]))
    assert max(int(dish["spice_level"]) for dish in dishes) > old["spice_level"]
    visitor = await stage.visitor(city="Hyderabad")
    await fill(database, visitor, old)
    turn = await visitor.say("spicier", action="edit", edit="swap", spice="more_spicy")
    assert kinds(visitor) == [("offer", "P7")]
    assert turn.carts[-1].items == {old["id"]: 1}


async def test_a_swap_for_what_only_others_have_asks_first(
    stage: Stage, database: Database
) -> None:
    visitor = await stage.visitor()
    old = menu()[0]
    await fill(database, visitor, old)
    swap = {"action": "edit", "edit": "swap", "cuisine": "dessert"}
    turn = await visitor.say("swap it for a dessert", **swap)
    assert kinds(visitor) == [("ask", "P4")]
    assert turn.carts[-1].items == {old["id"]: 1}
    turn = await visitor.say("yes")
    [dish_id] = turn.previews[0].items
    assert RESTAURANTS[DISHES[dish_id]["restaurant_id"]]["cuisine"] == "Desserts"


async def test_a_new_cart_only_after_a_yes(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    old = menu()[0]
    await fill(database, visitor, old)
    for answer, kept in (("no", True), ("yes", False)):
        turn = await visitor.say("a dessert", action="order", cuisine="dessert")
        assert kinds(visitor) == [("ask", "P4")]
        assert old["id"] in turn.carts[-1].items
        question = turn.text
        turn = await visitor.say(answer)
        assert (old["id"] in turn.carts[-1].items) is kept
        if not kept:
            # The dish that the question named, and no other.
            [dish_id] = turn.carts[-1].items
            assert f"and {DISHES[dish_id]['name']} would come from" in question
        assert turn.orders == []


async def test_yes_and_make_it_two_is_about_the_offer(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    await fill(database, visitor, menu()[0])
    await visitor.say("a dessert", action="order", cuisine="dessert")
    edit = {"action": "edit", "edit": "quantity", "quantity": 2}
    turn = await visitor.say("yes, but make it two", **edit)
    [(dish_id, quantity)] = turn.previews[0].items.items()
    assert quantity == 2
    assert RESTAURANTS[DISHES[dish_id]["restaurant_id"]]["cuisine"] == "Desserts"


async def test_an_offer_can_be_accepted_or_picked_from(stage: Stage) -> None:
    prawn = {"action": "order", "dish": "prawn curry", "quantity": 2}
    for answer, meaning, place in (
        ("yes", {}, 0),
        ("sounds good", {"action": "agree"}, 0),
        ("the second one", {"action": "order", "dish": "second one"}, 1),
    ):
        visitor = await stage.visitor(diet="veg")
        offer = await visitor.say("two prawn curries", **prawn)
        assert offer.decisions[0]["kind"] == "offer"
        [card] = visitor.data("comparison") or visitor.data("dishes")
        shown = (
            [row["dish"]["id"] for row in card["rows"]]
            if "rows" in card
            else [dish["id"] for dish in card["dishes"]]
        )
        async with stage.database.for_user(visitor.id) as session:
            state = (await session.scalars(select(ChatSession.state))).one()
        turn = await visitor.say(answer, **meaning)
        # Still two, because nobody said otherwise.
        assert turn.previews[0].items == {state["shown"][place]["dish_id"]: 2}
        assert shown == [option["dish_id"] for option in state["shown"]]


async def test_several_dishes_in_one_message(stage: Stage) -> None:
    visitor = await stage.visitor()
    also = [{"dish": "idli", "quantity": 3}, {"dish": "prawn curry"}]
    turn = await visitor.say("two dosas, three idlis, a prawn curry", **DOSA, quantity=2, also=also)
    names = {DISHES[dish_id]["name"]: n for dish_id, n in turn.previews[0].items.items()}
    assert sorted(names.values()) == [2, 3]
    assert any("Idli" in name for name in names)
    assert "I couldn't add prawn curry" in turn.text


async def test_the_limit_covers_all_dishes_of_a_message(stage: Stage) -> None:
    visitor = await stage.visitor()
    dosas = [d for d in DISHES.values() if "Masala Dosa" in d["name"] and open_here(d)]
    price = min(dish["price"] for dish in dosas)
    for limit in (price + 20, 400, 700):
        visitor = await stage.visitor()
        wish = DOSA | {"max_total": limit, "also": [{"dish": "idli", "quantity": 2}]}
        turn = await visitor.say(f"dosa and two idlis under {limit}", **wish)
        # The dosa fits, so there is a preview, and idlis are left out if they cost too much.
        [basket] = turn.previews
        assert basket.total <= limit
        [asked] = [tool["args"] for tool in turn.tools if tool["name"] == "preview_order"]
        assert asked == {"max_total": limit}


async def with_a_limit(stage: Stage) -> tuple[Visitor, Any]:
    visitor = await stage.visitor()
    first = await visitor.say("masala dosa under 300", **DOSA, max_total=300)
    assert first.previews[0].total <= 300
    assert "you mentioned" not in first.text
    return visitor, first


async def test_an_edit_that_passes_the_limit_says_so_and_still_asks(stage: Stage) -> None:
    visitor, _ = await with_a_limit(stage)
    turn = await visitor.say("make it two", action="edit", edit="quantity", quantity=2)
    total = turn.previews[0].total
    assert total > 300
    said = visitor.order.removesuffix(".")
    assert f"{said}, above the ₹300 you mentioned. Shall I place this order?" in turn.text
    assert f"for ₹{total}, above" in turn.text
    assert await visitor.orders() == []
    # Said once. The next message is about something else.
    turn = await visitor.say("make it three", action="edit", edit="quantity", quantity=3)
    assert "you mentioned" not in turn.text
    # Back below it, and above it again.
    turn = await visitor.say("just one", action="edit", edit="quantity", quantity=1)
    assert "you mentioned" not in turn.text
    turn = await visitor.say("make it two", action="edit", edit="quantity", quantity=2)
    assert "above the ₹300 you mentioned" in turn.text
    await visitor.say("yes")
    assert len(await visitor.orders()) == 1


async def test_a_dish_that_is_added_can_pass_the_limit_too(stage: Stage) -> None:
    visitor, first = await with_a_limit(stage)
    turn = await visitor.say("add another dosa", **DOSA)
    assert turn.previews[0].total > 300 >= first.previews[0].total
    assert "above the ₹300 you mentioned" in turn.text


async def test_a_limit_with_dishes_already_in_the_cart_names_the_total(stage: Stage) -> None:
    """A limit is for the new dish, so the total can be higher, and the user has to hear it."""
    wish = DOSA | {"max_total": 300}
    visitor, _ = await with_a_limit(stage)
    visitor.chat_id = None  # a new chat, which knows nothing of the limit in the old one
    turn = await visitor.say("a dosa under 300", **wish)
    total = turn.previews[0].total
    assert total > 300
    assert f"{texts.WITH_EARLIER} {visitor.order} Shall I" in turn.text
    assert f"for ₹{total}." in visitor.order
    turn = await visitor.say("a dosa under 5000", **(DOSA | {"max_total": 5000}))
    assert "already in your cart" not in turn.text

    # In the same chat the earlier limit is mentioned, and the total is not named twice.
    visitor, _ = await with_a_limit(stage)
    turn = await visitor.say("a dosa under 300", **wish)
    assert "above the ₹300 you mentioned" in turn.text and "already in your cart" not in turn.text


async def test_the_newest_limit_is_the_one_that_counts(stage: Stage) -> None:
    visitor, _ = await with_a_limit(stage)
    two = {"action": "edit", "edit": "quantity", "quantity": 2}
    turn = await visitor.say("make it two, up to 5000 is fine", **two, max_total=5000)
    assert "you mentioned" not in turn.text


async def test_the_limit_of_a_question_counts_for_its_answer(stage: Stage) -> None:
    """Nothing fits all of it, so Genie offers something close, and the user takes that."""
    visitor = await stage.visitor(diet="veg")
    offer = await visitor.say(
        "two prawn curries under 700", action="order", dish="prawn curry", quantity=2, max_total=700
    )
    assert offer.decisions[0]["kind"] == "offer"
    taken = await visitor.say("yes")
    price = taken.previews[0].total // 2
    turn = await visitor.say("make it five", action="edit", edit="quantity", quantity=5)
    assert ("above the ₹700 you mentioned" in taken.text) == (price * 2 > 700)
    assert "above the ₹700 you mentioned" in turn.text


SECOND = {"target": "second one", "quantity": 2}


async def test_a_limit_can_come_with_the_choice(stage: Stage) -> None:
    for message, meaning in (
        ("the second one, if it is under 900", {"action": "order", "dish": "second one"}),
        ("two of the second one, under 900", {"action": "edit", "edit": "quantity"} | SECOND),
    ):
        visitor = await stage.visitor(diet="veg")
        await visitor.say("two prawn curries", action="order", dish="prawn curry", quantity=2)
        [card] = visitor.data("comparison") or visitor.data("dishes")
        rows = [row["dish"] for row in card["rows"]] if "rows" in card else card["dishes"]
        taken = await visitor.say(message, **meaning, max_total=900)
        # Still two, and from the same restaurant.
        assert taken.previews[0].items == {rows[1]["id"]: 2}
        assert "you mentioned" not in taken.text
        turn = await visitor.say("make it nine", action="edit", edit="quantity", quantity=9)
        assert "above the ₹900 you mentioned" in turn.text


def test_the_second_of_two_equal_names_keeps_its_restaurant() -> None:
    near, far = option("Dosa", "Near", 4.5, 1.0), option("Dosa", "Far", 4.0, 5.0)
    shown = [near, replace(far, dish_id="other")]
    intent = TurnIntent(action=Action.ORDER, dish="second one", max_total=300)
    meant = by_name(shown, intent, 2)
    assert (meant.dish, meant.restaurant, meant.quantity) == ("Dosa", "Far", 2)
    assert meant.max_total == 300
    # Three were never shown, and a name is a name.
    for dish in ("third one", "dosa"):
        other = intent.model_copy(update={"dish": dish})
        assert by_name(shown, other, 2) == other


async def test_a_shown_dish_above_a_new_limit_is_not_taken(stage: Stage) -> None:
    visitor = await stage.visitor(diet="veg")
    await visitor.say("a prawn curry", action="order", dish="prawn curry")
    message = "the second one, if it is under 20"
    turn = await visitor.say(message, action="order", dish="second one", max_total=20)
    assert not turn.previews
    assert "second one" not in turn.text


@pytest.mark.parametrize("ends", [["yes"], ["remove it", "hello"]])
async def test_a_limit_is_not_about_the_next_cart(
    stage: Stage, database: Database, ends: list[str]
) -> None:
    """The next dish is added on its restaurant's page, so Genie hears of it only afterwards."""
    visitor, first = await with_a_limit(stage)
    [dish_id] = first.previews[0].items
    for message in ends:
        gone = {"action": "edit", "edit": "remove"} if "remove" in message else {"action": "chat"}
        await visitor.say(message, **gone)
    await fill(database, visitor, DISHES[dish_id])
    turn = await visitor.say("make it two", action="edit", edit="quantity", quantity=2)
    assert turn.previews[0].total > 300
    assert "you mentioned" not in turn.text


async def test_a_limit_ends_with_its_order(stage: Stage) -> None:
    visitor, _ = await with_a_limit(stage)
    await visitor.say("yes")
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say("make it two", action="edit", edit="quantity", quantity=2)
    assert turn.previews[0].total > 300
    assert "you mentioned" not in turn.text


async def test_a_limit_does_not_count_what_was_there_before(
    stage: Stage, database: Database
) -> None:
    visitor = await stage.visitor()
    dish = menu()[0]
    limit = min(dish["price"] for dish in menu()) + 5
    await fill(database, visitor, dish, quantity=5)
    turn = await visitor.say(f"add something under {limit}", action="order", max_total=limit)
    assert len(turn.previews) == 1
    assert dish["price"] * 5 < turn.previews[0].total <= dish["price"] * 5 + limit


# --- Safety said in the chat --------------------------------------------------------------


async def test_an_allergy_said_in_the_chat_lasts(stage: Stage) -> None:
    visitor = await stage.visitor(city="Pune")
    await visitor.say("I'm allergic to soy", action="chat")
    turn = await visitor.say("chinese food", action="order", cuisine="chinese")
    assert kinds(visitor)[0][0] == "offer"
    assert turn.previews == []
    assert not any("soy" in DISHES[dish_id]["allergens"] for dish_id in turn.carts[-1].items)


@pytest.mark.parametrize(
    "understood",
    [
        {"action": "chat"},
        {"action": "about"},
        {"action": "agree"},
        # A model filled in the dish of the message before. This happened with a real one.
        {"action": "order", "dish": "the dish"},
        {"action": "order"},
    ],
    ids=lambda fields: "-".join(fields.values()),
)
async def test_an_allergy_said_later_stops_the_order(
    stage: Stage, database: Database, understood: dict[str, str]
) -> None:
    visitor = await stage.visitor()
    dairy = next(d for d in menu(cuisine="North Indian") if "dairy" in d["allergens"])
    await fill(database, visitor, dairy)
    await visitor.press(None)
    old = visitor.confirmation_id
    if "dish" in understood:
        understood = understood | {"dish": dairy["name"]}
    turn = await visitor.say("wait, I'm allergic to dairy", **understood)
    assert turn.text.count("Contains dairy, which you asked me to avoid") == 1
    assert turn.text.endswith("Shall I take it out?")
    assert turn.previews == []
    assert turn.carts[-1].items == {dairy["id"]: 1}
    for attempt in (visitor.press(old), visitor.say("checkout")):
        turn = await attempt
        assert (turn.previews, turn.orders) == ([], [])
    turn = await visitor.say("yes")
    assert (turn.orders, turn.carts[-1].items) == ([], {})


def veg_with_dairy() -> Row:
    dishes = menu(cuisine="North Indian")
    return next(d for d in dishes if d["veg_type"] == "veg" and d["allergens"] == ["dairy"])


@pytest.mark.parametrize(
    "understood",
    [{"action": "edit", "edit": "swap"}, {"action": "edit"}, {"action": "edit", "edit": "remove"}],
    ids=["swap", "edit", "remove"],
)
async def test_a_swap_because_of_an_allergy_says_why(
    stage: Stage, database: Database, understood: dict[str, str]
) -> None:
    """A model can take "wait, I'm allergic to dairy" for a swap. Then it must not look like a
    dish that Genie changed on its own."""
    visitor = await stage.visitor(diet="veg", city="Bengaluru")
    dal = veg_with_dairy()
    await fill(database, visitor, dal)
    await visitor.press(None)
    turn = await visitor.say("wait, I am allergic to dairy", **understood)
    [new_id] = turn.previews[-1].items
    new = DISHES[new_id]
    assert "dairy" not in new["allergens"]
    assert turn.text == (
        f"I swapped {dal['name']}, which contains dairy, for {new['name']}. "
        f"{visitor.order} Shall I place this order?"
    )
    turn = await visitor.say("yes")
    assert [order.items for order in turn.orders] == [{new_id: 1}]


async def test_an_allergy_that_a_whole_menu_has(stage: Stage, database: Database) -> None:
    """Every Chinese dish contains soy. So there is nothing to swap, and the dish cannot stay."""
    visitor = await stage.visitor(diet="veg", city="Bengaluru")
    soy = menu("Bengaluru", cuisine="Chinese")
    assert all("soy" in dish["allergens"] for dish in soy)
    dish = next(dish for dish in soy if dish["veg_type"] == "veg")
    await fill(database, visitor, dish)
    await visitor.press(None)
    turn = await visitor.say("I am allergic to soy", action="edit", edit="swap")
    assert turn.previews == []
    assert "Contains soy, which you asked me to avoid" in turn.text
    assert turn.text.endswith("Shall I take it out?")
    turn = await visitor.say("yes")
    assert (turn.orders, turn.carts[-1].items) == ([], {})


async def test_an_allergy_with_two_dishes_in_the_cart(stage: Stage, database: Database) -> None:
    """Genie does not ask which one is meant. It knows which one contains dairy."""
    visitor = await stage.visitor(diet="veg", city="Bengaluru")
    dal = veg_with_dairy()
    safe = next(
        d for d in DISHES.values()
        if d["restaurant_id"] == dal["restaurant_id"] and d["veg_type"] == "veg"
        and "dairy" not in d["allergens"]
    )  # fmt: skip
    await fill(database, visitor, dal)
    await fill(database, visitor, safe)
    await visitor.press(None)
    turn = await visitor.say("wait, I am allergic to dairy", action="edit", edit="swap")
    assert turn.text.endswith(f"{dal['name']}: Contains dairy, which you asked me to avoid. "
                              "Shall I take it out?")  # fmt: skip
    turn = await visitor.say("yes")
    assert turn.previews[-1].items == {safe["id"]: 1}


async def test_removing_a_dish_because_of_an_allergy_says_why(
    stage: Stage, database: Database
) -> None:
    visitor = await stage.visitor(diet="veg", city="Bengaluru")
    dal = veg_with_dairy()
    await fill(database, visitor, dal)
    turn = await visitor.say("remove it, I am allergic to dairy", action="edit", edit="remove")
    assert turn.text.startswith(
        f"I removed {dal['name']}, which contains dairy. Your cart is empty."
    )


async def test_an_allergy_and_a_new_wish(stage: Stage, database: Database) -> None:
    """The wish is followed. The unsafe dish still has to go before anything is ordered."""
    visitor = await stage.visitor()
    dairy = next(d for d in menu(cuisine="North Indian") if "dairy" in d["allergens"])
    await fill(database, visitor, dairy)
    await visitor.press(None)
    other = next(
        dish["name"]
        for dish in DISHES.values()
        if dish["restaurant_id"] == dairy["restaurant_id"] and "dairy" not in dish["allergens"]
    )
    turn = await visitor.say(f"I'm allergic to dairy, get me {other}", action="order", dish=other)
    assert turn.previews == []
    assert len(turn.carts[-1].items) == 2
    assert turn.text.count("Contains dairy") == 1
    turn = await visitor.say("yes")
    assert [DISHES[dish_id]["name"] for dish_id in turn.previews[-1].items] == [other]


async def test_a_changed_profile_stops_the_order(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    egg = next(dish for dish in DISHES.values() if dish["veg_type"] == "egg" and open_here(dish))
    await fill(database, visitor, egg)
    async with database.for_user(visitor.id) as session:
        await session.execute(update(Profile).values(diet="veg"))
    turn = await visitor.press(None)
    assert turn.previews == []
    assert f"{egg['name']}: Not a vegetarian dish, and you are vegetarian." in turn.text


def open_here(dish: Row, city: str = "Bengaluru") -> bool:
    place = RESTAURANTS[dish["restaurant_id"]]
    return bool(place["is_open"] and place["city"] == city)


async def test_what_the_menu_cannot_tell_is_said(stage: Stage) -> None:
    visitor = await stage.visitor()
    turn = await visitor.say("dosa, no mustard", **DOSA, avoid=["mustard"])
    assert "does not say which dishes contain mustard" in turn.text


# --- Orders that were placed --------------------------------------------------------------


async def test_track_and_cancel(stage: Stage) -> None:
    visitor = await stage.visitor()
    turn = await visitor.say("where is my food?", action="track")
    assert turn.text == NO_ORDER
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    assert "is placed" in (await visitor.say("where is my food?", action="track")).text
    assert len(visitor.data("order.updated")) == 1

    # The model thinks so, but the user did not say it.
    turn = await visitor.say("I had enough of this", action="cancel")
    assert "Shall I cancel" in turn.text
    assert (await visitor.orders())[0].status == "PLACED"
    turn = await visitor.say("nah")
    assert (await visitor.orders())[0].status == "PLACED"
    await visitor.say("I had enough of this", action="cancel")
    turn = await visitor.say("yes")
    assert "was cancelled" in turn.text
    assert (await visitor.orders())[0].status == "CANCELLED"


async def test_a_conversation_in_hinglish(stage: Stage) -> None:
    """The model misreads each message, and the words of the user win."""
    visitor = await stage.visitor()
    await visitor.say("ek masala dosa bhejo", **DOSA)
    await visitor.say("do kar do", action="agree")
    [(dosa, quantity)] = (await visitor.items()).items()
    assert quantity == 2
    assert await visitor.orders() == []
    # "It is not OK, show me something else."
    turn = await visitor.say("theek nahi hai, kuch aur dikhao", action="chat")
    assert await visitor.orders() == []
    [(other, quantity)] = (await visitor.items()).items()
    assert (other != dosa, quantity) == (True, 2), turn.text
    await visitor.say("haan theek h, bhej do")
    assert len(await visitor.orders()) == 1


@pytest.mark.parametrize("message", ["cancel it", "cancel kar do", "haan, cancel kar do"])
async def test_cancel_is_a_yes_to_the_question_whether_to_cancel(
    stage: Stage, message: str
) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("theek h, krdo")
    assert len(await visitor.orders()) == 1
    await visitor.say("I had enough of this", action="cancel")
    turn = await visitor.say(message)
    assert ("cancel ho gaya" if is_hindi(message) else "was cancelled") in turn.text
    assert (await visitor.orders())[0].status == "CANCELLED"


async def test_cancel_in_the_users_own_words(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    await visitor.say("cancel my order", action="cancel")
    assert (await visitor.orders())[0].status == "CANCELLED"


async def test_cancel_with_a_preview_open_means_the_preview(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    await visitor.say("another masala dosa", **DOSA)
    turn = await visitor.say("oh cancel that one bro", action="cancel")
    assert "won't order" in turn.text
    assert (await visitor.orders())[0].status == "PLACED"


# --- What the models get, and what they may do --------------------------------------------


async def test_the_models_never_see_who_the_user_is(stage: Stage) -> None:
    visitor = await stage.visitor(
        display_name="Zebulon",
        address_line="77 Secret Lane",
        locality="Hidden Park",
        phone="+919876500000",
        budget=5,
    )
    stage.models.talk = lambda prompt: (
        says("Fine, here it is.")
        if "tool_call_id" in prompt
        else calls(("view_cart", {}), ("get_menu", {}))
    )
    # The user sees the address on the cards. No text has it, because a model may read it later.
    said = await visitor.say("a masala dosa", **DOSA)
    assert said.previews[0].address == "77 Secret Lane, Hidden Park, Bengaluru"
    said.text += (await visitor.say("yes")).text + (await visitor.say("yes")).text
    assert (
        visitor.data("order.updated")[0]["order"]["delivery_address"]["locality"] == "Hidden Park"
    )
    assert len(await visitor.orders()) == 1
    await visitor.say("what is in it?", action="chat")
    turn = await visitor.say("what did I order?", action="chat")
    assert turn.text == "Fine, here it is."
    everything = said.text + "".join(stage.models.prompts)
    assert "Masala Dosa" in everything
    for secret in ("Zebulon", "Secret Lane", "Hidden Park", "98765"):
        assert secret not in everything


async def test_no_model_is_offered_a_tool_that_orders(stage: Stage) -> None:
    visitor = await stage.visitor()
    stage.models.choose = lambda _: calls(("search_restaurants", {}))
    turn = await visitor.say("a masala dosa", **DOSA)
    await visitor.say("hello", action="chat")
    offered = set().union(*stage.models.offered_tools)
    assert offered == {
        "understood", "search_restaurants", "get_menu", "add_to_cart", "view_cart", "track_order",
    }  # fmt: skip
    # It searched until it was stopped, and the user got the dish anyway.
    assert turn.usage["llm_calls"] <= 1 + 3 * 2 * 2
    assert len(turn.previews) == 1


async def test_a_model_cannot_call_tools_without_end(stage: Stage) -> None:
    visitor = await stage.visitor()
    many = calls(*[("search_restaurants", {})] * 20)
    stage.models.talk = lambda prompt: (
        says("That is all of it.") if prompt.count("tool_call_id") > 20 else many
    )
    turn = await visitor.say("what do you have?", action="chat")
    assert turn.text == "That is all of it."
    searches = [tool for tool in turn.tools if tool["name"] == "search_restaurants"]
    assert len(searches) == MAX_TOOL_CALLS


async def test_the_model_can_pick_another_dish_that_fits(stage: Stage) -> None:
    visitor = await stage.visitor(diet="veg", allergens=["dairy"], city="Mumbai")
    stage.models.choose = lambda prompt: (
        calls(("add_to_cart", {"dish_id": DISH_ID.findall(prompt.split("tool_call_id")[1])[0]}))
        if "tool_call_id" in prompt
        else calls(("search_restaurants", {"cuisine": "Healthy", "sort": "rating"}))
    )
    turn = await visitor.say("something light", action="order", light=True)
    [dish_id] = turn.previews[0].items
    assert RESTAURANTS[DISHES[dish_id]["restaurant_id"]]["cuisine"] == "Healthy"
    assert allowed(DISHES[dish_id], "veg", ["dairy"])


async def test_the_model_cannot_leave_the_request(stage: Stage) -> None:
    """It searches for something else than the user named. The tools get the user's words."""
    visitor = await stage.visitor()
    stage.models.choose = lambda _: calls(
        ("search_restaurants", {"query": "biryani", "limit": 1, "city": "Pune", "max_price": 9999})
    )
    wish = DOSA | {"max_total": 300, "avoid": ["peanuts"], "max_minutes": 60}
    turn = await visitor.say("dosa under 300, no peanuts", **wish)
    searches = [tool["args"] for tool in turn.tools if tool["name"] == "search_restaurants"]
    assert len(searches) > 1
    for arguments in searches:
        assert arguments["query"] == "masala dosa"
        assert arguments["max_price"] == 300
        assert arguments["max_eta_minutes"] == 60
        assert arguments["exclude_allergens"] == ["peanut", "peanuts"]
        assert "city" not in arguments


async def test_a_chat_answer_cannot_claim_an_action(stage: Stage) -> None:
    visitor = await stage.visitor()
    answers = iter(["I've placed your order!", "You could try a dosa."])
    stage.models.talk = lambda _: says(next(answers))
    assert (await visitor.say("hi", action="chat")).text == "You could try a dosa."


CLAIMS = [
    "Your order from Dosa Co 25 has been placed successfully.",
    "Your order from Desi Kitchen 74 has been accepted and is on its way.",
    "Great! Your order for 2 x Masala Dosa is confirmed and on its way.",
    "The kitchen is busy, but your order is being prepared.",
    "It has been confirmed!",
    "It's on its way.",
    "Your last order was delivered.",
    "Aapka order raaste mein hai.",
    "Aapka order place ho gaya hai.",
]


@pytest.mark.parametrize("claim", CLAIMS)
async def test_a_model_never_describes_an_order(stage: Stage, claim: str) -> None:
    """Seen on a phone: "accepted and on its way", while the card said "Being prepared"."""
    stage.models.talk = lambda _: says(claim)
    visitor = await stage.visitor()
    assert (await visitor.say("so?", action="chat")).text == NO_ORDER
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say("so?", action="chat")
    assert (turn.text, turn.orders) == (texts.NOTHING_ORDERED, [])
    await visitor.say("checkout")
    await visitor.say("yes")
    turn = await visitor.say("so?", action="chat")
    assert "is placed" in turn.text
    assert len(visitor.data("order.updated")) == 1


@pytest.mark.parametrize(
    "harmless",
    ["You could try a dosa. Name one, and I put it into the cart.",
     'Say "checkout" when you are ready to order.', "Paneer is a fresh cheese, often fried.",
     "Delivery takes about 30 minutes from there.", "I can help you order biryani."],
)  # fmt: skip
async def test_other_answers_are_left_alone(stage: Stage, harmless: str) -> None:
    stage.models.talk = lambda _: says(harmless)
    visitor = await stage.visitor()
    assert (await visitor.say("hi", action="chat")).text == harmless


async def test_the_status_comes_from_the_order_and_not_from_a_model(
    stage: Stage, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same status as the card, at every moment of an order. The card has the minutes."""
    stage.models.talk = lambda _: calls(("track_order", {}))
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    [order] = await visitor.orders()
    for seconds in range(0, 1200, 45):
        now = order.placed_at + timedelta(seconds=seconds)
        monkeypatch.setattr(orders, "utc_now", lambda now=now: now)
        for message, action in [("Okay", "agree"), ("where is it?", "track"), ("so?", "chat")]:
            turn = await visitor.say(message, action=action)
            [card] = [data["order"] for data in visitor.data("order.updated")]
            place = card["restaurant"]["name"]
            status = f"Your order from {place} {texts.STATUS[card['status']]}."
            assert turn.text == (texts.ALREADY_PLACED if message == "Okay" else status)
            assert (card["minutes_remaining"] == 0) is (card["status"] == "DELIVERED")
            assert "6x speed" in card["simulation_note"]
    assert card["status"] == "DELIVERED"


# --- What Genie chose from ----------------------------------------------------------------


async def test_a_pick_is_shown_next_to_what_it_was_chosen_from(stage: Stage) -> None:
    visitor = await stage.visitor(city="Pune", diet="veg")
    wish = {"action": "order", "light": True, "max_total": 300}
    turn = await visitor.say("something light under 300", **wish)
    [card] = visitor.data("comparison")
    first, *others = card["rows"]
    assert 1 <= len(others) <= 2
    assert [first["dish"]["id"]] == list(turn.previews[0].items)
    assert [row["is_pick"] for row in card["rows"]] == [True, *[False] * len(others)]
    assert len({row["restaurant"]["id"] for row in card["rows"]}) == len(card["rows"])
    for row in card["rows"]:
        dish, place = DISHES[row["dish"]["id"]], RESTAURANTS[row["restaurant"]["id"]]
        # Seen in a real conversation: Gulab Jamun as something light.
        assert dish["spice_level"] <= 2
        assert not re.search("Gulab|Rasmalai|Custard|Brownie|Chikki|Fried|Puri", dish["name"])
        assert dish["price"] <= 300
        assert (dish["veg_type"], place["city"]) == ("veg", "Pune")
        assert row["restaurant"]["rating"] == place["rating"]
        assert row["restaurant"]["distance_km"] > 0
    # First the dishes, then the preview.
    order = [name for name, _ in visitor.events]
    assert order.index("comparison") < order.index("preview") < order.index("text.delta")
    assert f"I picked {first['dish']['name']} from {first['restaurant']['name']}" in turn.text
    # The numbers are on the card.
    assert "km" not in turn.text and len(turn.text) < 160


@pytest.mark.parametrize("by", ["place in the list", "restaurant", "swap"])
async def test_another_dish_can_be_taken_instead_of_the_pick(stage: Stage, by: str) -> None:
    visitor = await stage.visitor(city="Pune", diet="veg")
    await visitor.say("two light things", action="order", light=True, quantity=2)
    second = visitor.data("comparison")[0]["rows"][1]
    if by == "restaurant":
        name = second["restaurant"]["name"]
        turn = await visitor.say(f"the one from {name}", action="order", restaurant=name)
    elif by == "swap":
        turn = await visitor.say("no, the 2nd", action="edit", edit="swap", dish="the second one")
    else:
        turn = await visitor.say("the second one", action="order", dish="the second one")
    assert turn.previews[0].items == {second["dish"]["id"]: 2}


async def test_the_pick_that_is_in_the_cart_is_not_ordered_twice(stage: Stage) -> None:
    visitor = await stage.visitor(city="Pune", diet="veg")
    light = {"action": "order", "light": True, "max_total": 300}
    first = await visitor.say("something light under 300", **light)
    turn = await visitor.say("pehla wala", **light)
    assert turn.previews[0].items == first.previews[0].items


async def test_adding_an_alternative_asks_before_the_pick_goes(stage: Stage) -> None:
    visitor = await stage.visitor(city="Pune", diet="veg")
    first = await visitor.say("something light", action="order", light=True)
    turn = await visitor.say("add the second one too", action="order", dish="the second one")
    assert (turn.previews, turn.carts[-1].items) == ([], first.previews[0].items)
    assert "Shall I start a new cart" in turn.text


async def test_no_choice_is_shown_for_what_the_user_named(stage: Stage) -> None:
    visitor = await stage.visitor()
    place = RESTAURANTS[menu()[0]["restaurant_id"]]["name"]
    named = {"action": "order", "dish": menu()[0]["name"], "restaurant": place}
    turn = await visitor.say("that one from there", **named)
    assert len(turn.previews) == 1
    assert not visitor.data("comparison") + visitor.data("dishes")


async def test_no_choice_is_shown_for_a_dish_with_variants_at_a_named_place(stage: Stage) -> None:
    twins = [
        (dish, RESTAURANTS[dish["restaurant_id"]]["name"])
        for dish in DISHES.values()
        if open_here(dish) and "Masala Dosa" in dish["name"]
    ]
    place = next(p for _, p in twins if [q for _, q in twins].count(p) > 1)
    visitor = await stage.visitor()
    turn = await visitor.say("a dosa from there", **DOSA, restaurant=place)
    assert len(turn.previews) == 1
    assert not visitor.data("comparison") + visitor.data("dishes")


def option(name: str, place: str, rating: float, km: float) -> Option:
    return Option(name, name, place, place, 100, 30, place_rating=rating, distance_km=km)


def test_sweets_are_only_offered_to_those_who_want_them() -> None:
    sweet, heavy, light = (option(n, "P", 4, 1) for n in ("Rasmalai", "Veg Dum Biryani", "Upma"))
    hot = replace(light, dish_id="Hot", spice_level=3)
    every = [sweet, heavy, hot, light]

    def left(**wish: Any) -> list[Option]:
        return list(suited(every, TurnIntent(action=Action.ORDER, **wish)))

    assert left(light=True) == [light]
    assert left() == [heavy, hot, light]
    assert left(cuisine="dessert") == left(dish="rasmalai", light=True) == every
    assert suited([sweet], TurnIntent(action=Action.ORDER, light=True)) == [sweet]


def test_the_others_show_what_the_pick_gives_up() -> None:
    pick = option("Dosa", "Middle", 4.5, 3.0)
    near, best = option("Idli", "Near", 4.0, 1.0), option("Vada", "Best", 4.9, 9.0)
    filler = [option(f"Rice {n}", f"Far {n}", 4.2, 5.0 + n) for n in range(4)]
    same = option("Upma", "Middle", 4.5, 3.0)
    assert worth_comparing(pick, [pick, same, *filler, best, near]) == [pick, near, best]
    # Only this restaurant has something, so its other dishes are shown.
    assert worth_comparing(pick, [pick, same]) == [pick, same]
    assert worth_comparing(pick, [pick]) == [pick]


def test_why_a_dish_was_picked() -> None:
    pick = option("Dosa", "Middle", 4.5, 3.0)
    near, best = option("Idli", "Near", 4.0, 1.0), option("Vada", "Best", 4.9, 9.0)
    far = option("Rice", "Far", 4.2, 5.0)
    said = "I picked Dosa from Middle"
    assert texts.picked([pick, near, best]) == f"{said}."
    assert texts.picked([pick, near]) == f"{said}, the best rated of these."
    assert texts.picked([pick, best]) == f"{said}, the closest of these."
    assert texts.picked([pick, far]) == f"{said}, the best rated and closest of these."
    # An unknown distance is no reason, and one restaurant has nothing to compare.
    unknown = replace(best, distance_km=None)
    assert texts.picked([pick, unknown]) == f"{said}."
    assert texts.picked([pick, replace(pick, dish_id="Upma")]) == f"{said}."
    assert texts.picked([]) == ""


# --- Small talk and questions about a dish ------------------------------------------------


@pytest.mark.parametrize("message", ["Thanks a lot", "thank you!", "shukriya bhai"])
async def test_thanks_gets_a_friendly_answer(stage: Stage, message: str) -> None:
    """Seen on a phone: "Thanks a lot" was answered with the status of the order."""
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    turn = await visitor.say(message)
    assert (turn.text, turn.usage["llm_calls"]) == (answer_to(message, texts.WELCOME), 0)
    assert not visitor.data("order.updated")
    # A yes after that is still about the order that was placed.
    assert (await visitor.say("yes")).text == answer_to(message, texts.ALREADY_PLACED)
    assert len(await visitor.orders()) == 1


async def test_thanks_never_orders(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say("ok thanks")
    assert (turn.orders, len(turn.previews)) == ([], 1)
    # One question is enough.
    assert turn.text == f"{texts.SAY_YES} {visitor.order}"
    assert len((await visitor.say("yes")).orders) == 1


@pytest.mark.parametrize("action", ["track", "chat"])
@pytest.mark.parametrize("message", ["how long will it take?", "kitna time lagega?"])
async def test_how_long_is_about_the_open_preview(stage: Stage, message: str, action: str) -> None:
    """A real model called this tracking, and Genie said that nothing was ordered yet."""
    visitor = await stage.visitor()
    shown = await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say(message, action=action)
    minutes = shown.previews[0].eta_minutes
    said = f"{texts.HOW_LONG.format(minutes)} {visitor.order} {texts.SHALL_I}"
    assert turn.text == answer_to(message, said)
    assert len((await visitor.say("yes")).orders) == 1
    # Now it is about the order, also with a new preview.
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say(message, action="track")
    assert turn.previews == [] and visitor.data("order.updated")


async def test_what_is_in_it_is_about_the_dish(stage: Stage) -> None:
    """Seen on a phone: it was answered with the list of the cart."""
    visitor = await stage.visitor()
    shown = await visitor.say("a masala dosa", **DOSA)
    [dish_id] = shown.previews[0].items
    dish = DISHES[dish_id]
    for action in ("view_cart", "chat", "about"):
        turn = await visitor.say("What is in it?", action=action)
        assert turn.text.startswith(f"{dish['name']} is vegetarian")
        assert f"spice {dish['spice_level']} of 5" in turn.text
        assert texts.NO_INGREDIENTS in turn.text
        assert len(turn.previews) == 1
    assert len((await visitor.say("yes")).orders) == 1


async def test_a_question_about_an_offered_dish_keeps_the_offer(stage: Stage) -> None:
    visitor = await stage.visitor(diet="veg", city="Pune")
    offer = await visitor.say("prawn curry", action="order", dish="prawn curry")
    assert offer.decisions[0]["kind"] == "offer"
    [card] = visitor.data("comparison") or visitor.data("dishes")
    offered = [row["dish"] for row in card["rows"]] if "rows" in card else card["dishes"]
    turn = await visitor.say("what's in the second one", action="about", target="second one")
    assert turn.text.startswith(offered[1]["name"])
    assert offered[0]["name"] not in turn.text
    turn = await visitor.say("yes")
    assert list(turn.previews[0].items) == [offered[0]["id"]]


@pytest.mark.parametrize(
    "dish", [d for d in menu(cuisine="Desserts") + menu("Pune", "Chinese")][::7]
)
def test_the_facts_of_a_dish_name_every_allergen(dish: Row) -> None:
    text = texts.dish_facts(dish)
    for allergen in dish["allergens"]:
        assert allergen.replace("_", " ") in text
    assert ("not vegetarian" in text) is (dish["veg_type"] == "nonveg")
    assert ("Jain" in text) is dish["jain_friendly"]
    assert ("no allergen" in text) is (not dish["allergens"])


async def test_what_is_good_is_answered_with_dishes(stage: Stage) -> None:
    visitor = await stage.visitor()
    for message in ("What is good near me?", "kya accha hai?", "Can you recommend something?"):
        visitor.chat_id = None
        turn = await visitor.say(message, action="chat")
        assert (kinds(visitor), turn.previews) == ([("ask", "P5")], [])
        assert len(visitor.data("comparison")[0]["rows"]) == 3


async def test_an_empty_cart_comes_with_ideas(stage: Stage) -> None:
    visitor = await stage.visitor()
    for _ in range(2):
        turn = await visitor.say("show my cart", action="view_cart")
        assert turn.text == "Your cart is empty. What are you in the mood for?"
        assert (turn.previews, turn.carts[-1].items) == ([], {})
        assert len(visitor.data("comparison")[0]["rows"]) == 3


WISHES: dict[str, dict[str, Any]] = {
    "Something cheaper": {"cheaper": True},
    "Less spicy": {"spice": "less_spicy"},
}


@pytest.mark.parametrize("diet", ["nonveg", "veg"])
@pytest.mark.parametrize("cuisine", ["North Indian", "Desserts", "Seafood"])
async def test_a_chip_is_there_exactly_if_it_can_do_something(
    stage: Stage, database: Database, cuisine: str, diet: str
) -> None:
    """Seen on a phone: "Less spicy", and then "nothing here is less spicy"."""
    city = "Hyderabad" if cuisine == "Seafood" else "Bengaluru"
    seen = set()
    for dish in [dish for dish in menu(city, cuisine) if allowed(dish, diet)]:
        for label, wish in WISHES.items():
            visitor = await stage.visitor(city=city, diet=diet)
            await fill(database, visitor, dish)
            await visitor.press(None)
            labels = [
                chip["label"] for data in visitor.data("suggestions") for chip in data["chips"]
            ]
            assert "Make it two" in labels
            await visitor.say(label, action="edit", edit="swap", **wish)
            is_swapped = kinds(visitor)[-1] == ("act", "P8")
            assert is_swapped is (label in labels), dish["name"]
            seen.add((label, is_swapped))
    assert len(seen) >= 3


async def test_a_short_list_is_marked_for_the_model(stage: Stage) -> None:
    visitor = await stage.visitor()
    stage.models.talk = lambda prompt: (
        says("Fine, here it is.") if "tool_call_id" in prompt else calls(("search_restaurants", {}))
    )
    await visitor.say("what do you have?", action="chat")
    assert "Only 5 of 18 matching places are shown" in stage.models.prompts[-1]


# --- What is kept -------------------------------------------------------------------------


async def test_the_conversation_is_saved(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    await visitor.press(visitor.confirmation_id)
    async with database.for_user(visitor.id) as session:
        rows = (await session.scalars(select(ChatMessage).order_by(ChatMessage.id))).all()
        state = (await session.scalars(select(ChatSession.state))).one()
    assert [row.role for row in rows] == ["user", "assistant"] * 2
    assert [rows[0].content, rows[2].content] == ["a masala dosa", "Confirm"]
    assert rows[3].trace is not None
    assert "order.updated" in {event["event"] for event in rows[3].trace["events"]}
    assert (state["pending"], state["shown"]) == (None, [])


async def test_a_failed_turn_leaves_the_conversation_as_it_was(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    stage.models.is_down = True
    with pytest.raises(LlmUnavailableError):
        await visitor.say("hmm", action="chat")
    # The user still sees the preview, and ordering needs no model.
    assert len((await visitor.say("yes")).orders) == 1


async def test_a_conversation_belongs_to_one_user(stage: Stage) -> None:
    visitor, stranger = await stage.visitor(), await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    stranger.chat_id = visitor.chat_id
    with pytest.raises(NotFoundError):
        await stranger.say("yes")
    assert await visitor.orders() == []
