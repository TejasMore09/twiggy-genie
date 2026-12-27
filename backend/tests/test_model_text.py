"""What a model writes is checked before the user sees it.

An independent review saw "I have updated your dietary preference to vegetarian", which no tool of
the chat can do, and once the answer "_c".
"""

import pytest

from app.agent import texts
from app.agent.hinglish import in_hinglish
from app.agent.intent import TurnIntent
from app.agent.model_text import claims_an_action, is_garbled
from app.config import Settings
from app.db.engine import Database
from app.services.profiles import get_profile
from tests.talk import Answer, Stage
from tests.test_llm_client import says

pytestmark = pytest.mark.anyio

CLAIMS = [
    "I have updated your dietary preference to vegetarian.",
    "I've updated your profile.",
    "I changed your address.",
    "I've now saved that for you.",
    "I just set your diet to veg.",
    "I have successfully removed the peanut allergy.",
    "I added it to your cart.",
    "I've put it into your cart.",
    "Your diet has been changed to vegetarian.",
    "Your changes were saved.",
    "Your preference is now vegetarian.",
    "I'll update your profile right away.",
    "Done! You will only see vegetarian dishes.",
    "Sure. Updated your preferences.",
    "Maine aapki diet update kar di hai.",
    "Diet badal di hai.",
    "Aapki pasand save ho gayi hai.",
]
TRUE = [
    "Your saved diet is vegetarian.",
    "Your diet is set to vegetarian, so I only show vegetarian dishes.",
    "You can change your diet on the account page.",
    "I have not changed anything.",
    "Tell me a dish and I will add it to your cart.",
    "Name a dish, and I put it into the cart.",
    "The dish is made with added sugar.",
    "Dosa Co 25 has a masala dosa for ₹272.",
    "Aap account page par diet badal sakte hain.",
    "Yes, it is.",
]
GARBLED = [
    "_c",
    "c",
    "okay",
    "...",
    "<|end|>",
    "_c _d _e",
    '{"dish": "masala dosa"}',
    "functions.search_restaurants",
    "1 2 3 4 5 6 7 8",
    "bcd fgh jkl mnp",
    "``` ```",
    "\ufffd\ufffd what is it",
]


@pytest.mark.parametrize("text", CLAIMS)
def test_claims(text: str) -> None:
    assert claims_an_action(text)


@pytest.mark.parametrize("text", TRUE)
def test_true_sentences_are_left_alone(text: str) -> None:
    assert not claims_an_action(text)
    assert not is_garbled(text)


@pytest.mark.parametrize("text", GARBLED)
def test_garbled(text: str) -> None:
    assert is_garbled(text)


@pytest.fixture
def stage(settings: Settings, database: Database) -> Stage:
    return Stage(settings, database)


@pytest.mark.parametrize("claim", CLAIMS)
async def test_the_user_never_reads_a_claim(stage: Stage, claim: str) -> None:
    """The model insists. Two calls are enough to give up on it."""
    stage.models.talk = lambda _: says(claim)
    visitor = await stage.visitor(diet="nonveg")
    turn = await visitor.say("can you change my profile?", action="chat")
    nothing_ordered = "You have not ordered anything yet."
    assert turn.text in (texts.CANNOT_SAVE, texts.NOTHING_CHANGED, nothing_ordered)
    assert turn.usage["llm_calls"] == 3
    assert (await get_profile(stage.database, visitor.id)).diet == "nonveg"


async def test_a_claim_about_the_profile_says_where_to_change_it(stage: Stage) -> None:
    stage.models.talk = lambda _: says(CLAIMS[0])
    visitor = await stage.visitor()
    assert (await visitor.say("so?", action="chat")).text == texts.CANNOT_SAVE


@pytest.mark.parametrize("text", GARBLED)
async def test_the_user_never_reads_a_garbled_answer(stage: Stage, text: str) -> None:
    stage.models.talk = lambda _: says(text)
    visitor = await stage.visitor()
    assert (await visitor.say("hi", action="chat")).text == texts.LOST_FOR_WORDS


@pytest.mark.parametrize("first", [CLAIMS[0], "_c"])
async def test_the_second_chance_is_used(stage: Stage, first: str) -> None:
    answers = iter([first, "You could try a dosa."])
    stage.models.talk = lambda _: says(next(answers))
    visitor = await stage.visitor()
    assert (await visitor.say("hi", action="chat")).text == "You could try a dosa."


async def test_no_second_answer_at_all(stage: Stage) -> None:
    """After the first bad answer every model is down. The user still gets a sentence."""

    def talk(_: str) -> Answer:
        stage.models.is_down = True
        return says("_c")

    stage.models.talk = talk
    visitor = await stage.visitor()
    assert (await visitor.say("hi", action="chat")).text == texts.LOST_FOR_WORDS


async def test_change_my_diet_is_followed_in_this_chat_and_not_called_saved(stage: Stage) -> None:
    visitor = await stage.visitor(diet="nonveg")
    turn = await visitor.say("change my diet to vegetarian", action="chat")
    assert turn.text == texts.sentences(texts.DIET_NOTED["veg"], texts.SAVE_IT, texts.WHAT_TO_EAT)
    assert (await get_profile(stage.database, visitor.id)).diet == "nonveg"


def test_a_garbled_dish_is_no_dish() -> None:
    """Otherwise Genie says "There is no _c available in Pune"."""
    intent = TurnIntent.model_validate(
        {"action": "order", "dish": "_c", "cuisine": "x", "also": [{"dish": "_"}]}
    )
    assert (intent.dish, intent.cuisine, intent.also) == (None, None, [])
    kept = TurnIntent.model_validate({"action": "order", "dish": "डोसा"})
    assert kept.dish == "डोसा"


@pytest.mark.parametrize(
    "text", [texts.CANNOT_SAVE, texts.NOTHING_CHANGED, texts.LOST_FOR_WORDS, texts.SAVE_IT]
)
def test_the_new_sentences_exist_in_hinglish(text: str) -> None:
    assert not set(in_hinglish(text).split(". ")) & set(text.split(". "))
