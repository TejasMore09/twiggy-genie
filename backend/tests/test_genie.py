"""Conversations with several turns. The meaning of each message is given, so these tests show
what the agent does with it."""

from collections.abc import Callable
from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.agent.graph import build_graph
from app.agent.llm.client import LlmUnavailableError
from app.agent.order_steps import approved_confirmation
from app.agent.state import ChatState, Pending, Waiting
from app.agent.toolbox import MAX_TOOL_CALLS
from app.agent.turn import Button, Turn
from app.config import Settings
from app.db.engine import Database
from app.db.models import ChatMessage, ChatSession, Profile
from app.services import checkout
from app.services.cart import CartChange, change_cart
from app.services.clock import utc_now
from app.services.errors import NotFoundError
from evals.dataset import DISHES, RESTAURANTS, Row, allowed
from tests.talk import DISH_ID, Stage, Visitor, calls
from tests.test_llm_client import says

pytestmark = pytest.mark.anyio

DOSA = {"action": "order", "dish": "masala dosa"}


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
    assert "Shall I place it?" in shown.text
    assert (shown.orders, len(shown.previews)) == ([], 1)
    before = len(stage.models.prompts)
    done = await visitor.say("haan kar do")
    assert kinds(visitor) == [("confirm", "CONFIRM")]
    assert [order.items for order in done.orders] == [shown.previews[0].items]
    assert done.carts[-1].items == {}
    assert "is placed" in done.text
    assert len(stage.models.prompts) == before, "a yes must not depend on a model"
    assert done.usage["llm_calls"] == 0


async def test_order_with_the_button(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    confirmation_id = visitor.confirmation_id
    done = await visitor.press(confirmation_id)
    assert len(done.orders) == 1
    again = await visitor.press(confirmation_id)
    assert "already placed" in again.text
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
    assert "exceeds your budget ₹1" in first.text
    first_id = visitor.confirmation_id
    second = await visitor.say("yes")
    assert second.orders == []
    assert second.text.startswith("Nothing is ordered yet. Total ₹")
    assert second.previews[0].items == first.previews[0].items
    assert visitor.confirmation_id != first_id
    # The first button again is not a second approval.
    assert (await visitor.press(first_id)).orders == []
    await visitor.say("yes")
    assert len((await visitor.press(visitor.confirmation_id)).orders) == 1


async def test_no_keeps_the_cart_and_ends_the_preview(stage: Stage) -> None:
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    turn = await visitor.say("mat karo")
    assert "won't order" in turn.text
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
        async with stage.database.for_user(visitor.id) as session:
            state = (await session.scalars(select(ChatSession.state))).one()
        turn = await visitor.say(answer, **meaning)
        # Still two, because nobody said otherwise.
        assert turn.previews[0].items == {state["shown"][place]["dish_id"]: 2}
        named = offer.text.split("How about ")[1]
        positions = [named.index(option["dish"]) for option in state["shown"]]
        assert positions == sorted(positions)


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


async def test_an_allergy_said_later_stops_the_order(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    dairy = next(d for d in menu(cuisine="North Indian") if "dairy" in d["allergens"])
    await fill(database, visitor, dairy)
    await visitor.press(None)
    old = visitor.confirmation_id
    turn = await visitor.say("wait, I'm allergic to dairy", action="chat")
    assert "Contains dairy, which you asked me to avoid" in turn.text
    assert turn.previews == []
    for attempt in (visitor.press(old), visitor.say("checkout")):
        turn = await attempt
        assert (turn.previews, turn.orders) == ([], [])
    turn = await visitor.say("yes")
    assert (turn.orders, turn.carts[-1].items) == ([], {})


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
    assert turn.text == "You have not ordered anything yet."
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
        display_name="Zebulon", address_line="77 Secret Lane", locality="Hidden Park", budget=5
    )
    stage.models.talk = lambda prompt: (
        says("Fine.") if "tool_call_id" in prompt else calls(("view_cart", {}), ("track_order", {}))
    )
    await visitor.say("a masala dosa", **DOSA)
    await visitor.say("yes")
    await visitor.say("yes")
    assert len(await visitor.orders()) == 1
    turn = await visitor.say("what did I order?", action="chat")
    assert turn.text == "Fine."
    everything = "".join(stage.models.prompts)
    assert "Masala Dosa" in everything
    for secret in ("Zebulon", "Secret Lane", "Hidden Park"):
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
    stage.models.talk = lambda prompt: says("Done.") if prompt.count("tool_call_id") > 20 else many
    turn = await visitor.say("what is good?", action="chat")
    assert turn.text == "Done."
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


async def test_a_short_list_is_marked_for_the_model(stage: Stage) -> None:
    visitor = await stage.visitor()
    stage.models.talk = lambda prompt: (
        says("Fine.") if "tool_call_id" in prompt else calls(("search_restaurants", {}))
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
