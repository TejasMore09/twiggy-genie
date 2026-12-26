""" "My usual" and "the same again" in the chat, and what Genie does with the user's votes."""

from typing import Any

import pytest

from app.agent.again_step import again_wish
from app.agent.state import Again
from tests.talk import Stage, Visitor
from tests.test_again import ELSEWHERE, PEANUT, PLACE, SAFE, set_profile
from tests.test_cart import DISH, change
from tests.test_catalog import BY_ID
from tests.test_checkout import DOSA, owner, set_open
from tests.test_offers import stage
from tests.test_ratings import delivered, rate

__all__ = ["owner", "stage"]

pytestmark = pytest.mark.anyio

NAME = BY_ID[PLACE]["name"]


@pytest.mark.parametrize(
    ("message", "wish"),
    [
        ("My usual", Again.USUAL),
        ("the usual, please!", Again.USUAL),
        ("Can I have my usual order?", Again.USUAL),
        ("order my usual for lunch", Again.USUAL),
        ("mera usual bhej do", Again.USUAL),
        ("hamesha wala order kar do", Again.USUAL),
        ("roz wala khana", Again.USUAL),
        ("वही हमेशा वाला", Again.USUAL),
        ("same again", Again.LAST),
        ("The same as last time please", Again.LAST),
        ("repeat my last order", Again.LAST),
        ("reorder", Again.LAST),
        ("my previous order again", Again.LAST),
        ("wahi phir se", Again.LAST),
        ("वही फिर से", Again.LAST),
        ("pichla order dobara kar do", Again.LAST),
        # These say something else as well, or ask.
        ("my usual but less spicy", None),
        ("my usual and a coke", None),
        ("what is my usual?", None),
        ("not my usual", None),
        ("where is my last order", None),
        ("cancel my last order", None),
        ("again", None),
        ("order", None),
        ("order it", None),
        ("yes", None),
        ("dosa again", None),
    ],
)
def test_words_that_ask_for_the_same(message: str, wish: Again | None) -> None:
    assert again_wish(message) is wish


async def regular(stage: Stage, **dishes: int) -> Visitor:
    """Somebody who got the same order twice."""
    visitor = await stage.visitor()
    for _ in range(2):
        await delivered(stage.database, visitor.id, **dishes)
    return visitor


async def test_the_usual_goes_into_the_cart_and_genie_still_asks(stage: Stage) -> None:
    visitor = await regular(stage, **{DOSA: 1, SAFE: 2})
    turn = await visitor.say("My usual")
    assert stage.models.prompts == []
    assert await visitor.items() == {DOSA: 1, SAFE: 2}
    assert turn.text.startswith("Your usual: 1 x ")
    assert turn.text.endswith(f" from {NAME}. Shall I place this order?")
    assert len(await visitor.orders()) == 2
    done = await visitor.say("yes")
    # Whether it needs a second yes depends on the total, and this one is below the limit.
    assert done.text.startswith("Your order is placed.")
    assert len(await visitor.orders()) == 3


async def test_a_new_user_has_no_usual(stage: Stage) -> None:
    visitor = await stage.visitor()
    turn = await visitor.say("my usual please")
    assert turn.text.startswith("I don't see a usual")
    assert (await visitor.items(), stage.models.prompts) == ({}, [])


async def test_a_usual_with_a_new_allergen_is_not_offered(stage: Stage) -> None:
    visitor = await regular(stage, **{PEANUT["id"]: 1})
    await set_profile(stage.database, visitor.id, allergens=["peanut"])
    turn = await visitor.say("my usual")
    assert turn.text.startswith("I don't see a usual")
    assert await visitor.items() == {}


async def test_an_allergen_said_in_the_chat_counts_too(stage: Stage) -> None:
    visitor = await regular(stage, **{PEANUT["id"]: 1, SAFE: 1})
    await visitor.say("hi, I am allergic to peanuts", action="chat", avoid=["peanut"])
    turn = await visitor.say("my usual")
    assert await visitor.items() == {SAFE: 1}
    assert PEANUT["name"] not in turn.text
    # The last order has the dish as well, and here the user should hear why it is missing.
    again = await visitor.say("same again")
    assert await visitor.items() == {SAFE: 1}
    assert f"I left out {PEANUT['name']}: " in again.text and "peanut" in again.text


async def test_nothing_of_the_last_order_is_allowed(stage: Stage) -> None:
    visitor = await regular(stage, **{PEANUT["id"]: 1})
    await set_profile(stage.database, visitor.id, allergens=["peanut"])
    turn = await visitor.say("repeat my last order")
    assert turn.text.startswith("I can't order that again.")
    assert (turn.previews, await visitor.items()) == ([], {})


async def test_the_same_again_is_the_last_order(stage: Stage) -> None:
    visitor = await regular(stage, **{DOSA: 1})
    await delivered(stage.database, visitor.id, **{ELSEWHERE: 2})
    turn = await visitor.say("wahi phir se")
    assert turn.text.startswith("Pichli baar jaisa: ") and " se 2 x " in turn.text
    assert await visitor.items() == {ELSEWHERE: 2}
    assert stage.models.prompts == []


async def test_the_same_again_without_an_order(stage: Stage) -> None:
    turn = await (await stage.visitor()).say("same again")
    assert turn.text == "You have not ordered anything yet."


@pytest.mark.parametrize("yes", [True, False])
async def test_a_cart_of_another_restaurant_is_not_given_up_unasked(
    stage: Stage, yes: bool
) -> None:
    visitor = await regular(stage, **{DOSA: 1})
    await change(stage.database, visitor.id, ELSEWHERE)
    turn = await visitor.say("my usual")
    assert turn.text.endswith(f"Shall I start a new cart with your usual from {NAME}?")
    assert await visitor.items() == {ELSEWHERE: 1}
    [chips] = visitor.data("suggestions")
    assert [chip["label"] for chip in chips["chips"]] == ["Start a new cart", "Keep my cart"]
    await visitor.say("yes" if yes else "no")
    assert await visitor.items() == ({DOSA: 1} if yes else {ELSEWHERE: 1})
    # That yes was about the cart, and never about an order.
    assert len(await visitor.orders()) == 2


async def test_the_restaurant_is_closed(stage: Stage, owner: Any) -> None:
    visitor = await regular(stage, **{DOSA: 1})
    await owner(set_open(False))
    try:
        assert (await visitor.say("my usual")).text.startswith("I don't see a usual")
        assert "closed" in (await visitor.say("same again")).text
    finally:
        await owner(set_open(True))
    assert await visitor.items() == {}


async def test_a_limit_of_a_cart_that_is_gone_does_not_count(stage: Stage) -> None:
    visitor = await regular(stage, **{DOSA: 2})
    row = DISH[ELSEWHERE]
    place = BY_ID[row["restaurant_id"]]["name"]
    limit = row["price"] + 10
    wish = {"dish": row["name"], "restaurant": place, "max_total": limit}
    await visitor.say(f"{row['name']} from {place} under {limit}", action="order", **wish)
    assert (await visitor.say("my usual")).text.endswith(f"your usual from {NAME}?")
    turn = await visitor.say("yes")
    assert await visitor.items() == {DOSA: 2}
    assert turn.previews[0].total > limit
    assert "you mentioned" not in turn.text


async def test_the_model_hears_of_votes_only_if_there_are_any(stage: Stage) -> None:
    async def ask(visitor: Visitor) -> str:
        await visitor.say("a mysore masala dosa", action="order", dish="mysore masala dosa")
        return next(p for p in reversed(stage.models.prompts) if "Dishes that fit" in p)

    new = await ask(await stage.visitor())
    assert "by this user" not in new

    visitor = await stage.visitor()
    first = await visitor.say("a mysore masala dosa", action="order", dish="mysore masala dosa")
    assert first.finished
    [chosen] = await visitor.items()
    order = await delivered(stage.database, visitor.id)
    await rate(stage.database, visitor.id, order, 3, **{chosen: "down"})
    prompt = await ask(visitor)
    assert "disliked by this user" in prompt
    # The next dish is another one, because the best match is no longer the first of the list.
    assert chosen not in await visitor.items()
