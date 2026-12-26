"""Genie answers in English or in Hindi with English letters, and never in Devanagari."""

import json
import re
from typing import Any

import httpx2
import pytest
from sqlalchemy import select

from app.agent import cards, texts
from app.agent.hinglish import in_hinglish
from app.agent.intent import TurnIntent, names_other_city, without_city
from app.agent.language import Spoken, language_for
from app.config import Settings
from app.db.engine import Database
from app.db.models import ChatMessage
from app.domain.hindi import is_hindi, known_words, one_spelling
from app.domain.roman import _WORDS, romanize
from app.domain.vocabulary import ReplyLanguage
from app.main import create_app
from app.services.demo import DEMO_DOMAIN
from app.services.errors import DemoAccountError
from app.services.profiles import LanguageChange, set_reply_language
from evals.dataset import DISHES
from tests.conftest import WEB_ORIGIN
from tests.talk import Stage
from tests.test_accounts import new_email, sign_up
from tests.test_llm_client import says

ENGLISH, HINGLISH, MATCH = ReplyLanguage.ENGLISH, ReplyLanguage.HINGLISH, ReplyLanguage.MATCH
HINDI_LETTER = re.compile(r"[\u0900-\u097f]")
DOSA: dict[str, Any] = {"action": "order", "dish": "masala dosa"}


pytestmark = pytest.mark.anyio


@pytest.fixture
def stage(settings: Settings, database: Database) -> Stage:
    return Stage(settings, database)


# --- Hindi letters become English ones ----------------------------------------------------


@pytest.mark.parametrize(
    ("heard", "written"),
    [
        # The words that a phone heard on 25 Dec.
        (
            "Mumbai में क्या-क्या चीजे available है अभी. Chicken में कोई.",
            "Mumbai mein kya-kya cheezein available hai abhi. Chicken mein koi.",
        ),
        ("मुझे एक मसाला डोसा चाहिए", "mujhe ek masala dosa chahiye"),
        ("मुंबई में पनीर बिरयानी", "Mumbai mein paneer biryani"),
        ("३०० रुपये तक।", "300 rupaye tak."),
        # Nobody listed these, so they are written by their sound.
        ("दुकान नमक", "dukan namak"),
        ("Hot chai, crème brûlée ₹300", "Hot chai, crème brûlée ₹300"),
    ],
)
def test_hindi_letters_become_english_ones(heard: str, written: str) -> None:
    assert romanize(heard) == written
    assert romanize(written) == written


def test_no_letter_is_forgotten() -> None:
    every_letter = "".join(chr(code) for code in range(0x0900, 0x0980))
    for text in (every_letter, " ".join(every_letter), " ".join(f"क{c}ब" for c in every_letter)):
        assert not HINDI_LETTER.search(romanize(text))


def test_a_known_word_means_the_same_to_genie_afterwards() -> None:
    """The microphone writes in English letters now, and Genie has to understand that as well."""
    for word, ours in (known_words() | known_words(_WORDS)).items():
        assert one_spelling(romanize(word)) == one_spelling(ours)
        if word in known_words():
            assert one_spelling(romanize(word)) == one_spelling(word)


def test_cheese_is_not_a_thing() -> None:
    """The same Hindi word means both, and an allergy must not get lost."""
    assert romanize("मुझे चीज़ से एलर्जी है") == "mujhe cheese se allergy hai"
    assert romanize("चीज़ नहीं खाता") == "cheese nahi khata"
    assert romanize("एक चीज पिज्जा") == "ek cheese pizza"
    assert romanize("और कोई चीज़ है?") == "aur koi cheez hai?"


# --- Which language -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "hindi"),
    [
        ("Mumbai mein kya kya available hai", True),
        ("मुझे डोसा चाहिए", True),
        ("ek dosa bhej do yaar", True),
        ("I want a paneer pizza", False),
        ("Do you have a pita bread to order?", False),
        ("What is in the masala dosa?", False),
        ("", False),
    ],
)
def test_what_is_hindi(message: str, hindi: bool) -> None:
    assert is_hindi(message) is hindi


def test_no_dish_and_no_chip_is_hindi() -> None:
    assert [dish["name"] for dish in DISHES.values() if is_hindi(dish["name"])] == []
    assert [message for message in cards.CHIP_MESSAGES if is_hindi(message)] == []


@pytest.mark.parametrize(
    ("wanted", "message", "before", "answer"),
    [
        (MATCH, "mujhe biryani chahiye", ENGLISH, HINGLISH),
        (MATCH, "मुझे बिरयानी चाहिए", ENGLISH, HINGLISH),
        (MATCH, "I would like a biryani", HINGLISH, ENGLISH),
        # These say nothing about the language, so it stays.
        (MATCH, "yes", HINGLISH, HINGLISH),
        (MATCH, "masala dosa", HINGLISH, HINGLISH),
        (MATCH, "", HINGLISH, HINGLISH),
        (MATCH, cards.LESS_SPICY, HINGLISH, HINGLISH),
        (MATCH, "yes", ENGLISH, ENGLISH),
        # A choice counts for more than any message.
        (HINGLISH, "I would like a biryani", ENGLISH, HINGLISH),
        (ENGLISH, "mujhe biryani chahiye", HINGLISH, ENGLISH),
    ],
)
def test_the_language_of_an_answer(
    wanted: ReplyLanguage, message: str, before: Spoken, answer: Spoken
) -> None:
    assert language_for(wanted, message, before) is answer


# --- Genie's own sentences ----------------------------------------------------------------


def test_every_fixed_sentence_has_a_hinglish_version() -> None:
    fixed = [text for name, text in vars(texts).items() if name.isupper() and isinstance(text, str)]
    assert len(fixed) > 20
    for text in fixed:
        filled = text.replace("{}", "Poha")
        for sentence in re.split(r"(?<=[.?!]) ", filled):
            if len(sentence.split()) > 1:
                assert in_hinglish(sentence) != sentence


def test_facts_survive_the_translation() -> None:
    said = in_hinglish(
        "I picked Dal Makhani from Tadka Co 57. The total is ₹1,234. Shall I place this order?"
    )
    assert "Dal Makhani" in said and "Tadka Co 57" in said and "₹1,234" in said
    assert in_hinglish("Nobody wrote this one.") == "Nobody wrote this one."


async def test_a_hindi_conversation_is_answered_in_hinglish(stage: Stage) -> None:
    visitor = await stage.visitor()
    shown = await visitor.say("mujhe ek masala dosa chahiye", **DOSA)
    assert shown.text.endswith("Kya yeh order place kar doon?")
    assert (await visitor.press(visitor.confirmation_id)).text == in_hinglish(texts.PLACED)
    english = await visitor.say("What did I just order from you?", action="view_cart")
    assert english.text.startswith("Your cart is empty.")


async def test_a_model_that_writes_hindi_letters_is_corrected(stage: Stage) -> None:
    stage.models.talk = lambda _: says("Mumbai में chicken biryani मिल जाएगी।")
    visitor = await stage.visitor()
    turn = await visitor.say("so?", action="chat")
    assert turn.text.startswith("Mumbai mein chicken biryani")
    assert not HINDI_LETTER.search(json.dumps(visitor.events, ensure_ascii=False))


@pytest.mark.parametrize(
    "claim",
    ["मैंने ऑर्डर कर दिया है।", "Maine order kar diya hai.", "Dosa cart mein add ho gaya hai.",
     "Maine dosa cart mein daal diya hai."],
)  # fmt: skip
async def test_a_false_claim_in_hindi_never_reaches_the_user(stage: Stage, claim: str) -> None:
    stage.models.talk = lambda _: says(claim)
    visitor = await stage.visitor()
    await visitor.say("a masala dosa", **DOSA)
    try:
        said = (await visitor.say("so?", action="chat")).text
    except Exception as error:
        assert type(error).__name__ == "LlmUnavailableError"
    else:
        assert said == texts.NOTHING_ORDERED
    assert await visitor.orders() == []


async def test_the_prompt_names_the_language(stage: Stage) -> None:
    visitor = await stage.visitor()
    visitor.reply_in = HINGLISH
    await visitor.say("so?", action="chat")
    assert "Always answer in Hinglish" in stage.models.prompts[-1]
    visitor.reply_in = ENGLISH
    await visitor.say("so?", action="chat")
    assert "Always answer in English" in stage.models.prompts[-1]


async def test_listen_gets_the_english_version(stage: Stage) -> None:
    """The voice speaks English only, and garbled the same sentence in Hindi."""
    visitor = await stage.visitor()
    turn = await visitor.say("mera cart dikhao", action="view_cart")
    assert turn.text.startswith("Aapka cart khaali hai.")
    async with stage.database.for_user(visitor.id) as session:
        saved = (await session.scalars(select(ChatMessage).order_by(ChatMessage.id.desc()))).first()
    assert saved is not None and saved.trace is not None
    assert saved.content == turn.text
    assert saved.trace["english"].startswith("Your cart is empty.")


# --- The setting --------------------------------------------------------------------------


async def test_the_saved_setting_counts(stage: Stage, database: Database) -> None:
    visitor = await stage.visitor()
    await set_reply_language(database, visitor.id, LanguageChange(reply_language=ENGLISH))
    assert (await visitor.say("mera cart dikhao", action="view_cart")).text.startswith("Your cart")
    await set_reply_language(database, visitor.id, LanguageChange(reply_language=HINGLISH))
    assert (await visitor.say("Show me my cart please", action="view_cart")).text.startswith(
        "Aapka"
    )
    # What a browser sends counts for this one message only.
    visitor.reply_in = ENGLISH
    assert (await visitor.say("mera cart dikhao", action="view_cart")).text.startswith("Your cart")
    visitor.reply_in = None
    assert (await visitor.say("mera cart dikhao", action="view_cart")).text.startswith("Aapka")


async def test_the_setting_over_the_web(settings: Settings) -> None:
    app = create_app(settings)
    transport = httpx2.ASGITransport(app=app)
    route = "/api/profile/reply-language"
    async with (
        httpx2.AsyncClient(
            transport=transport, base_url=WEB_ORIGIN, headers={"Origin": WEB_ORIGIN}
        ) as mine,
        httpx2.AsyncClient(
            transport=transport, base_url=WEB_ORIGIN, headers={"Origin": WEB_ORIGIN}
        ) as other,
    ):
        assert (await mine.put(route, json={"reply_language": "english"})).status_code == 401
        await sign_up(mine, new_email())
        await sign_up(other, new_email())
        assert (await mine.put(route, json={"reply_language": "hinglish"})).status_code == 204
        assert (await mine.put(route, json={"reply_language": "hindi"})).status_code == 422
        assert (await mine.get("/api/me")).json()["profile"]["reply_language"] == "hinglish"
        assert (await other.get("/api/me")).json()["profile"]["reply_language"] == "match"
    await app.state.database.close()


async def test_a_demo_account_keeps_it_in_the_browser(settings: Settings) -> None:
    app = create_app(settings)
    transport = httpx2.ASGITransport(app=app)
    async with httpx2.AsyncClient(
        transport=transport, base_url=WEB_ORIGIN, headers={"Origin": WEB_ORIGIN}
    ) as demo:
        email = new_email().replace("@example.com", DEMO_DOMAIN)
        assert (await sign_up(demo, email)).json()["is_demo"] is True
        refused = await demo.put("/api/profile/reply-language", json={"reply_language": "hinglish"})
        assert (refused.status_code, refused.json()["code"]) == (403, DemoAccountError.code)
        body = {"action": "preview", "reply_in": "hinglish"}
        assert "Aapka cart khaali hai." in (await demo.post("/api/chat", json=body)).text
        assert (
            "Your cart is empty." in (await demo.post("/api/chat", json={"action": "preview"})).text
        )
        assert (await demo.get("/api/me")).json()["profile"]["reply_language"] == "match"
    await app.state.database.close()


# --- A city is not a restaurant -----------------------------------------------------------


@pytest.mark.parametrize(
    ("understood", "cleaned"),
    [
        ({"restaurant": "Mumbai"}, {"restaurant": None}),
        ({"dish": "chicken in Mumbai"}, {"dish": "chicken"}),
        ({"cuisine": "mumbai", "dish": "chicken"}, {"cuisine": None, "dish": "chicken"}),
        ({"restaurant": "Mumbai Masala House"}, {"restaurant": "Mumbai Masala House"}),
        ({"dish": "Hyderabadi Chicken Biryani"}, {"dish": "Hyderabadi Chicken Biryani"}),
    ],
)
def test_a_city_is_no_dish_and_no_restaurant(
    understood: dict[str, Any], cleaned: dict[str, Any]
) -> None:
    intent = without_city(TurnIntent(action="order", **understood))
    assert {name: getattr(intent, name) for name in cleaned} == cleaned


@pytest.mark.parametrize(
    ("message", "other"),
    [
        ("Any chicken in Mumbai?", True),
        ("मुंबई में चिकन", True),
        ("Any chicken in Pune?", False),
        ("Pune or Mumbai?", False),
        ("a Hyderabadi chicken biryani", False),
        ("chicken", False),
    ],
)
def test_another_city_is_noticed(message: str, other: bool) -> None:
    assert names_other_city(message, "Pune") is other


async def test_genie_says_where_it_looked(stage: Stage) -> None:
    visitor = await stage.visitor(city="Pune", diet="nonveg")
    turn = await visitor.say("Any chicken in Mumbai right now?", action="order", dish="chicken")
    assert turn.text.startswith("Your address is in Pune, so I only looked there.")
    turn = await visitor.say("Any chicken in Pune right now?", action="order", dish="chicken")
    assert "I only looked there" not in turn.text
