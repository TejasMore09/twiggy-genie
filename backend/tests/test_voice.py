"""Voice in and out. Groq is played by the test, so nothing leaves this computer."""

import asyncio
import io
import json
import logging
import wave
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import httpx2
import pytest
from pydantic import SecretStr

from app.agent.llm import voice as voices
from app.agent.llm.voice import HINT, MOST_CHARACTERS, ORPHEUS, PER_USER_AND_DAY, WHISPER, Voice
from app.agent.llm.voice import spoken as read_out
from app.api.voice import MAX_BYTES
from app.config import Settings
from app.db.engine import Database
from app.main import create_app
from app.services.errors import ServiceError
from app.services.llm_log import CallRecord, CallStatus, DatabaseCallLog
from tests.conftest import WEB_ORIGIN
from tests.test_accounts import new_email, sign_up
from tests.test_catalog import DISHES, user
from tests.test_checkout import DOSA

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 25, 7, 30, tzinfo=UTC)
SOUND = b"RIFF....WAVE"
type Answer = httpx2.Response | Exception


def heard(text: str = " Two masala dosa.", duration: float = 5.6) -> httpx2.Response:
    return httpx2.Response(200, json={"text": text, "duration": duration, "language": "English"})


class MemoryLog:
    def __init__(self) -> None:
        self.records: list[CallRecord] = []

    async def add(self, record: CallRecord) -> None:
        self.records.append(record)

    async def used_since(self, model: str, start: datetime) -> Sequence[tuple[datetime, int]]:
        return [
            (r.created_at, r.input_tokens)
            for r in self.records
            if r.model == model and r.created_at >= start
        ]

    async def answered_for(self, user_id: UUID, model: str, start: datetime) -> int:
        return sum(
            r.user_id == user_id and r.model == model and r.created_at >= start and r.status == "ok"
            for r in self.records
        )


class Groq:
    """`answers` are used up in order, and after that everything works."""

    def __init__(self, *answers: Answer, log: Any = None, key: str | None = "groq-key") -> None:
        self.answers = list(answers)
        self.requests: list[httpx2.Request] = []
        self.log = log or MemoryLog()
        self.now = NOW
        self.me = uuid4()
        self.was_asked = asyncio.Event()
        self.may_answer = asyncio.Event()
        self.may_answer.set()
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))
        self.voice = Voice(SecretStr(key) if key else None, self.log, http, lambda: self.now)

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        await request.aread()
        self.requests.append(request)
        self.was_asked.set()
        await self.may_answer.wait()
        works = (
            heard() if "transcriptions" in str(request.url) else httpx2.Response(200, content=SOUND)
        )
        answer = self.answers.pop(0) if self.answers else works
        if isinstance(answer, Exception):
            raise answer
        return answer

    async def hear(self, user_id: UUID | None = None) -> str:
        return await self.voice.hear(user_id or self.me, b"sound", "audio/webm")

    async def refuses(self, user_id: UUID | None = None) -> str:
        with pytest.raises(ServiceError) as error:
            await self.hear(user_id)
        return error.value.code


# --- Speech to text -----------------------------------------------------------------------


async def test_what_is_sent_and_what_comes_back() -> None:
    groq = Groq()
    assert await groq.hear() == "Two masala dosa."
    [request] = groq.requests
    assert str(request.url) == voices.HEAR_URL
    assert request.headers["Authorization"] == "Bearer groq-key"
    body = request.content.decode()
    assert 'filename="recording.webm"' in body and "sound" in body
    assert HINT in body and WHISPER.name in body and 'name="language"' not in body
    assert str(groq.me) not in body
    [record] = groq.log.records
    assert (record.model, record.status, record.user_id) == (WHISPER.name, CallStatus.OK, groq.me)
    # Groq counts at least ten seconds, at 4 cents an hour.
    assert record.input_tokens == 10
    assert float(record.cost_usd) == pytest.approx(0.04 / 360)


async def test_a_longer_recording_costs_its_seconds() -> None:
    groq = Groq(heard(duration=42.2))
    await groq.hear()
    assert groq.log.records[0].input_tokens == 43


async def test_hindi_in_urdu_letters_is_asked_for_again_in_hindi() -> None:
    groq = Groq(heard("مجھے کچھ تیکھا چاہیے"), heard("मुझे कुछ तीखा चाहिए"))
    assert await groq.hear() == "mujhe kuch teekha chahiye"
    first, second = (request.content.decode() for request in groq.requests)
    assert 'name="language"' not in first
    assert 'name="language"\r\n\r\nhi\r\n' in second


@pytest.mark.parametrize("text", ["मुझे डोसा चाहिए", "crème brûlée, ₹300", "Teen sau ke andar…"])
async def test_what_genie_can_read_is_asked_for_once(text: str) -> None:
    groq = Groq(heard(text))
    assert await groq.hear() == text.replace("मुझे डोसा चाहिए", "mujhe dosa chahiye")
    assert len(groq.requests) == 1


@pytest.mark.parametrize("text", ["", "  ", " ...", "♪"])
async def test_nothing_was_said(text: str) -> None:
    assert await Groq(heard(text)).refuses() == "NOTHING_HEARD"


# --- When it does not work ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (httpx2.Response(400, json={"error": {"code": "model_terms_required"}}), "refused"),
        (httpx2.Response(401), "refused"),
        (httpx2.Response(429, headers={"retry-after": "7"}), "rate_limited"),
        (httpx2.Response(503), "provider_error"),
        (httpx2.ConnectError("no"), "provider_error"),
        (httpx2.ReadTimeout("slow"), "timeout"),
        (httpx2.Response(200, text="<html>"), "invalid_reply"),
        (httpx2.Response(200, json={"text": "no duration"}), "invalid_reply"),
    ],
)
async def test_every_failure_says_that_typing_works(answer: Answer, status: str) -> None:
    groq = Groq(answer)
    with pytest.raises(ServiceError) as error:
        await groq.hear()
    assert (error.value.code, error.value.hint) == ("VOICE_UNAVAILABLE", "You can always type.")
    assert [record.status for record in groq.log.records] == [status]
    # A failure does not count for the user, and later it works again.
    groq.now += timedelta(minutes=2)
    assert await groq.hear() == "Two masala dosa."


async def test_after_a_refusal_groq_is_left_alone_for_as_long_as_it_says() -> None:
    groq = Groq(httpx2.Response(429, headers={"retry-after": "30"}))
    assert await groq.refuses() == "VOICE_UNAVAILABLE"
    groq.now += timedelta(seconds=20)
    assert await groq.refuses() == "VOICE_UNAVAILABLE"
    assert len(groq.requests) == 1
    groq.now += timedelta(seconds=11)
    await groq.hear()


async def test_a_refused_request_does_not_use_up_the_day() -> None:
    groq = Groq(*[httpx2.Response(429, headers={"retry-after": "1"})] * 5)
    for _ in range(5):
        assert await groq.refuses(uuid4()) == "VOICE_UNAVAILABLE"
        groq.now += timedelta(seconds=30)
    for _ in range(100):
        await groq.hear(uuid4())
        groq.now += timedelta(seconds=30)
    assert await groq.refuses(uuid4()) == "VOICE_LIMIT"


async def test_a_call_that_hangs_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(voices, "PATIENCE_SECONDS", 0.05)
    groq = Groq()
    groq.may_answer.clear()
    assert await groq.refuses() == "VOICE_UNAVAILABLE"
    assert groq.log.records[0].status == CallStatus.TIMEOUT


async def test_without_a_key_nobody_is_asked() -> None:
    groq = Groq(key=None)
    assert await groq.refuses() == "VOICE_UNAVAILABLE"
    assert groq.requests == []


async def test_what_was_said_is_never_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG, logger="app")
    groq = Groq(httpx2.Response(500, text="secret words"), heard("secret words"))
    await groq.refuses()
    groq.now += timedelta(minutes=2)
    await groq.hear()
    assert "HTTP 500" in caplog.text
    assert "secret" not in caplog.text + str(groq.log.records)


# --- Limits -------------------------------------------------------------------------------


async def test_a_user_has_fifteen_a_day_of_each() -> None:
    groq = Groq()
    for _ in range(PER_USER_AND_DAY):
        await groq.hear()
        groq.now += timedelta(seconds=30)
    assert await groq.refuses() == "VOICE_LIMIT"
    assert len(groq.requests) == PER_USER_AND_DAY == 15
    # Speaking has its own fifteen, and so has the next user.
    assert await groq.voice.speak(groq.me, "Hello.") == SOUND
    assert await groq.hear(uuid4())
    groq.now += timedelta(days=1)
    assert await groq.hear()


async def test_all_users_share_a_hundred_a_day_also_after_a_restart() -> None:
    groq = Groq()
    for _ in range(50):
        await groq.hear(uuid4())
        groq.now += timedelta(seconds=30)
    after = Groq(log=groq.log)
    after.now = groq.now
    for _ in range(50):
        await after.hear(uuid4())
        after.now += timedelta(seconds=30)
    assert await after.refuses(uuid4()) == "VOICE_LIMIT"
    assert len(after.requests) == 50


async def test_ten_in_a_minute() -> None:
    groq = Groq()
    for _ in range(10):
        await groq.hear(uuid4())
    assert await groq.refuses() == "VOICE_UNAVAILABLE"
    assert len(groq.requests) == 10


async def test_a_user_has_one_recording_at_a_time() -> None:
    groq = Groq()
    groq.may_answer.clear()
    first = asyncio.create_task(groq.hear())
    await groq.was_asked.wait()
    assert await groq.refuses() == "GENIE_BUSY"
    groq.may_answer.set()
    assert await first
    # Also after a failure the next one may come.
    groq.answers = [httpx2.Response(400)]
    assert await groq.refuses() == "VOICE_UNAVAILABLE"
    assert await groq.hear()


async def test_the_log_in_the_database_counts_answers_of_one_user(database: Database) -> None:
    log = DatabaseCallLog(database)
    mine, other = await user(database), await user(database)
    groq = Groq(heard(), heard(), httpx2.Response(400), log=log)
    groq.now = datetime.now(UTC)
    before = groq.now - timedelta(minutes=1)
    await groq.hear(mine)
    await groq.hear(other)
    await groq.refuses(mine)
    await groq.voice.speak(mine, "Hello.")
    assert await log.answered_for(mine, WHISPER.name, before) == 1
    assert await log.answered_for(mine, ORPHEUS.name, before) == 1
    assert await log.answered_for(mine, WHISPER.name, groq.now + timedelta(minutes=1)) == 0


# --- Text to speech -----------------------------------------------------------------------


async def test_what_is_sent_to_be_spoken() -> None:
    groq = Groq()
    assert await groq.voice.speak(groq.me, "Shall I place this order?") == SOUND
    [request] = groq.requests
    assert str(request.url) == voices.SPEAK_URL
    assert json.loads(request.content) == {
        "model": ORPHEUS.name,
        "voice": "hannah",
        "input": "Shall I place this order?",
        "response_format": "wav",
    }
    assert groq.log.records[0].input_tokens == 25
    assert float(groq.log.records[0].cost_usd) == pytest.approx(25 * 22 / 1_000_000)


async def test_the_sound_says_how_long_it_is() -> None:
    file = io.BytesIO()
    with wave.open(file, "wb") as sound:
        sound.setnchannels(1)
        sound.setsampwidth(2)
        sound.setframerate(24000)
        sound.writeframes(bytes(48000))
    right = file.getvalue()
    # The two places where Orpheus writes that it does not know.
    unknown = b"\xff" * 4
    from_groq = right[:4] + unknown + right[8:40] + unknown + right[44:]
    groq = Groq(httpx2.Response(200, content=from_groq))
    assert await groq.voice.speak(groq.me, "Hello.") == right


async def test_the_characters_of_a_day_are_shared_too() -> None:
    groq = Groq()
    for _ in range(18):
        await groq.voice.speak(uuid4(), "a" * 200)
        groq.now += timedelta(minutes=1)
    with pytest.raises(ServiceError) as error:
        await groq.voice.speak(uuid4(), "a" * 200)
    assert (error.value.code, len(groq.requests)) == ("VOICE_LIMIT", 18)


FILLER = "This sentence is here to fill the space up to the limit of two hundred characters. "


@pytest.mark.parametrize(
    ("answer", "total", "said"),
    [
        ("Your order is placed.", None, "Your order is placed."),
        (
            "Your usual: 2 x Masala Dosa from Dosa Hub. Shall I place this order?",
            1544,
            "Your usual: 2 Masala Dosa from Dosa Hub. The total is 1544 rupees. "
            "Shall I place this order?",
        ),
        # The amount is already in the text.
        (
            "That's ₹1,544, above the ₹300 you mentioned. Shall I place this order?",
            1544,
            "That's 1544 rupees, above the 300 rupees you mentioned. Shall I place this order?",
        ),
        ("One [whisper] line\n\nand another", None, "One whisper line and another"),
        # Too long: the question and the total stay, and then as much of the start as fits.
        (
            FILLER * 3 + "Shall I place this order?",
            272,
            FILLER + "The total is 272 rupees. Shall I place this order?",
        ),
        # Nothing is left out in the middle of the start.
        ("One. " + FILLER * 3 + "Two. Yes?", None, "One. " + FILLER + FILLER + "Yes?"),
        ("", 90, "The total is 90 rupees."),
    ],
)
def test_what_is_read_out(answer: str, total: int | None, said: str) -> None:
    assert read_out(answer, total).strip() == said


def test_a_long_sentence_is_cut_between_words() -> None:
    said = read_out("paneer " * 100, None)
    assert MOST_CHARACTERS - 10 < len(said) <= MOST_CHARACTERS
    assert set(said.split()) == {"paneer"}


def test_the_hint_names_dishes_of_the_menus() -> None:
    dishes = HINT.partition(": ")[2].partition(". ")[0].split(", ")
    names = " | ".join(row["name"].lower() for row in DISHES)
    assert len(dishes) > 10
    assert [dish for dish in dishes if dish not in names] == []
    # Groq takes 224 tokens at most.
    assert len(HINT) < 400


# --- The routes ---------------------------------------------------------------------------


class Site:
    """The whole app, with Groq played by the test."""

    def __init__(self, settings: Settings) -> None:
        self.app = create_app(settings)
        self.groq = Groq(log=DatabaseCallLog(self.app.state.database))
        self.groq.now = datetime.now(UTC)
        self.app.state.voice = self.groq.voice

    def browser(self) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=self.app),
            base_url=WEB_ORIGIN,
            headers={"Origin": WEB_ORIGIN},
        )


async def test_a_recording_becomes_text(settings: Settings) -> None:
    site = Site(settings)
    async with site.browser() as browser:
        url, webm = "/api/voice/transcribe", {"Content-Type": "audio/webm;codecs=opus"}
        assert (await browser.post(url, content=b"sound", headers=webm)).status_code == 401
        await sign_up(browser, new_email())
        reply = await browser.post(url, content=b"sound", headers=webm)
        assert (reply.status_code, reply.json()) == (200, {"text": "Two masala dosa."})
        assert reply.headers["Cache-Control"] == "no-store"
        assert len(site.groq.requests) == 1

        evil = webm | {"Origin": "https://evil.example"}
        assert (await browser.post(url, content=b"sound", headers=evil)).status_code == 403
        for content, kind in (
            (b"", "audio/webm"),
            (b"sound", "text/html"),
            (b"sound", ""),
            (b"x" * (MAX_BYTES + 1), "audio/mp4"),
        ):
            bad = await browser.post(url, content=content, headers={"Content-Type": kind})
            assert (bad.status_code, bad.json()["code"]) == (422, "INVALID_ARGUMENT")
        assert len(site.groq.requests) == 1
        full = await browser.post(url, content=b"x" * MAX_BYTES, headers=webm)
        assert full.status_code == 200
    await site.app.state.database.close()


async def test_the_last_answer_is_read_out_and_only_to_its_user(settings: Settings) -> None:
    site = Site(settings)
    database: Database = site.app.state.database
    async with site.browser() as mine, site.browser() as other:
        me = await sign_up(mine, new_email(), diet="veg", allergens=[], budget=None)
        await sign_up(other, new_email())
        assert me.is_success
        await mine.post("/api/cart/items", json={"dish_id": DOSA, "quantity": 2})
        stream = (await mine.post("/api/chat", json={"action": "preview"})).text
        chat = json.loads(stream.split("data: ")[1].splitlines()[0])["session_id"]
        reply = await mine.post("/api/voice/speak", json={"session_id": chat})
        assert (reply.status_code, reply.content) == (200, SOUND)
        assert reply.headers["Content-Type"] == "audio/wav"
        assert reply.headers["Cache-Control"] == "no-store"
        said = json.loads(site.groq.requests[0].content)["input"]
        assert "That's 2 " in said and " for 544 rupees." in said
        address = (await mine.get("/api/me")).json()["profile"]
        assert address["address_line"] not in said and address["display_name"] not in said

        for browser, body, status in (
            (other, {"session_id": chat}, 404),
            (mine, {"session_id": str(uuid4())}, 404),
            (mine, {"text": "Read this for free."}, 422),
            (mine, {"session_id": chat, "text": "Read this for free."}, 422),
        ):
            assert (await browser.post("/api/voice/speak", json=body)).status_code == status
        assert len(site.groq.requests) == 1

        # Only the newest answer, in the same conversation.
        empty = {"dish_id": DOSA, "quantity": 0, "mode": "set"}
        assert (await mine.post("/api/cart/items", json=empty)).is_success
        await mine.post("/api/chat", json={"action": "preview", "session_id": chat})
        assert (await mine.post("/api/voice/speak", json={"session_id": chat})).is_success
        said = json.loads(site.groq.requests[1].content)["input"]
        assert said == "Your cart is empty. What would you like to eat?"
    await database.close()


async def test_voice_that_is_used_up_is_a_429(settings: Settings) -> None:
    site = Site(settings)
    async with site.browser() as browser:
        await sign_up(browser, new_email())
        webm = {"Content-Type": "audio/webm"}
        for _ in range(PER_USER_AND_DAY):
            site.groq.now += timedelta(seconds=30)
            reply = await browser.post("/api/voice/transcribe", content=b"x", headers=webm)
            assert reply.status_code == 200
        reply = await browser.post("/api/voice/transcribe", content=b"x", headers=webm)
        assert (reply.status_code, reply.json()["code"]) == (429, "VOICE_LIMIT")
    await site.app.state.database.close()
