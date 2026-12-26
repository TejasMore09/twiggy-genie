"""Speech to text and text to speech, both at Groq. See DESIGN.md section 9.7.

Neither one can order anything. What was heard goes into the message box, and the user sends it.
"""

import asyncio
import logging
import math
import re
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID, uuid4

import httpx2
from pydantic import BaseModel, SecretStr, ValidationError

from app.agent.llm.client import after_refusal
from app.agent.llm.limits import ModelLimits, Use
from app.agent.llm.models import Model, Provider
from app.domain.roman import romanize
from app.services.clock import utc_now
from app.services.errors import (
    GenieBusyError,
    NothingHeardError,
    VoiceLimitError,
    VoiceUnavailableError,
)
from app.services.llm_log import CallLog, CallRecord, CallStatus

logger = logging.getLogger(__name__)

HEAR_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
SPEAK_URL = "https://api.groq.com/openai/v1/audio/speech"
# "Tokens" are seconds of sound here. Groq counts at least ten for each recording and allows
# 1,800 an hour, so this is stricter than it has to be.
WHISPER = Model(
    name="whisper-large-v3-turbo",
    provider=Provider.GROQ,
    requests_per_minute=10,
    requests_per_day=100,
    tokens_per_minute=1_800,
    tokens_per_day=7_200,
    input_price=Decimal("0.04") / 3600 * 1_000_000,
    output_price=Decimal(0),
)
# One token is one character, measured on 25 Dec. So the day ends after about 30 answers, long
# before the 100 requests are used.
ORPHEUS = Model(
    name="canopylabs/orpheus-v1-english",
    provider=Provider.GROQ,
    requests_per_minute=10,
    requests_per_day=100,
    tokens_per_minute=1_200,
    tokens_per_day=3_600,
    input_price=Decimal(22),
    output_price=Decimal(0),
)
# All visitors share the 100 requests a day, so one of them must not use them up.
PER_USER_AND_DAY = 15
LEAST_SECONDS = 10
MOST_SECONDS = 60
MOST_CHARACTERS = 200
VOICE = "hannah"
PATIENCE_SECONDS = 15
MAX_WAIT_SECONDS = 4

# What a browser can record, and the ending by which Groq knows the format.
ENDINGS = {"audio/webm": "webm", "audio/mp4": "mp4", "audio/ogg": "ogg", "audio/wav": "wav"}
# Whisper spells like the text before. Without this, "chole bhature" became "Cholbatore".
HINT = (
    "Ordering food in India, in English or Hindi: masala dosa, idli sambar, medu vada, chole "
    "bhature, paneer tikka, dal makhani, kadai paneer, aloo paratha, pav bhaji, dabeli, bhel puri, "
    "rogan josh, gulab jamun, rasmalai, thali. Teen sau ke andar, mungfali nahi, teekha."
)
# Letters that are neither Latin nor Devanagari. Whisper often writes Hindi the Urdu way.
_OTHER_SCRIPT = re.compile(r"[^\W\d_\u0000-\u024f\u0900-\u097f\u1e00-\u1eff]")


class VoiceLog(CallLog, Protocol):
    async def answered_for(self, user_id: UUID, model: str, start: datetime) -> int:
        """How many requests of this user the model has answered."""
        ...


class _Heard(BaseModel):
    text: str
    duration: float


class Voice:
    def __init__(
        self,
        key: SecretStr | None,
        log: VoiceLog,
        http: httpx2.AsyncClient,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self._key = key
        self._log = log
        self._http = http
        self._clock = clock
        self._limits = {model: ModelLimits(model, clock) for model in (WHISPER, ORPHEUS)}
        self._counted: set[Model] = set()
        self._counting = asyncio.Lock()
        self._busy: set[tuple[UUID, Model]] = set()

    async def hear(self, user_id: UUID, recording: bytes, kind: str) -> str:
        """What was said, in English, in Hindi or in both, and always in English letters."""
        with self._one_at_a_time(user_id, WHISPER):
            heard = await self._transcribe(user_id, recording, kind)
            if _OTHER_SCRIPT.search(heard):
                # Genie reads Hindi in these two scripts only.
                heard = await self._transcribe(user_id, recording, kind, language="hi")
        if not re.search(r"\w", heard):
            raise NothingHeardError("Didn't catch that. Try again, or type.")
        return romanize(heard)

    async def speak(self, user_id: UUID, text: str) -> bytes:
        """At most 200 characters of English, as a WAV file."""
        with self._one_at_a_time(user_id, ORPHEUS):
            body = {"model": ORPHEUS.name, "voice": VOICE, "input": text, "response_format": "wav"}
            reply = await self._ask(user_id, ORPHEUS, SPEAK_URL, len(text), {"json": body})
            return _with_length(reply.content)

    async def _transcribe(self, user_id: UUID, recording: bytes, kind: str, **language: str) -> str:
        fields = {"model": WHISPER.name, "prompt": HINT, "response_format": "verbose_json"}
        # The name of the file is ours, so nothing about the user is in it.
        sent = {
            "data": fields | {"temperature": "0"} | language,
            "files": {"file": (f"recording.{ENDINGS[kind]}", recording, kind)},
        }
        reply = await self._ask(user_id, WHISPER, HEAR_URL, MOST_SECONDS, sent)
        return _Heard.model_validate_json(reply.content).text.replace("\x00", "").strip()

    @contextmanager
    def _one_at_a_time(self, user_id: UUID, model: Model) -> Iterator[None]:
        """Otherwise many requests at once would all be the user's fifteenth."""
        if (user_id, model) in self._busy:
            raise GenieBusyError("Genie is still busy with the last one.", "Wait for it.")
        self._busy.add((user_id, model))
        try:
            yield
        finally:
            self._busy.remove((user_id, model))

    async def _ask(
        self, user_id: UUID, model: Model, url: str, units: int, sent: dict[str, Any]
    ) -> httpx2.Response:
        if self._key is None:
            raise VoiceUnavailableError
        day = self._clock() - timedelta(days=1)
        if await self._log.answered_for(user_id, model.name, day) >= PER_USER_AND_DAY:
            raise VoiceLimitError("You have used your voice requests for today.")
        limits = self._limits[model]
        use = await self._reserve(limits, units)
        started = self._clock()
        reply, status = await self._send(limits, url, self._key, sent)
        if status is CallStatus.RATE_LIMITED:
            limits.release(use)
        if model is WHISPER and status is CallStatus.OK and reply:
            try:
                seconds = _Heard.model_validate_json(reply.content).duration
                use.tokens = max(LEAST_SECONDS, math.ceil(seconds))
            except ValidationError:
                status = CallStatus.INVALID_REPLY
        await self._log.add(
            CallRecord(
                user_id=user_id,
                turn_id=uuid4(),
                provider=model.provider,
                model=model.name,
                input_tokens=use.tokens,
                output_tokens=0,
                cost_usd=model.cost(use.tokens, 0),
                latency_ms=round((self._clock() - started).total_seconds() * 1000),
                status=status,
                created_at=started,
            )
        )
        if reply is None or status is not CallStatus.OK:
            raise VoiceUnavailableError
        return reply

    async def _reserve(self, limits: ModelLimits, units: int) -> Use:
        """Waits a moment if that helps."""
        await self._count_earlier(limits)
        waited = 0.0
        while seconds := limits.seconds_until_free(units):
            if math.isinf(seconds):
                raise VoiceLimitError("Voice has reached its limit for today.")
            if waited + seconds > MAX_WAIT_SECONDS:
                raise VoiceUnavailableError
            await asyncio.sleep(seconds)
            waited += seconds
        return limits.reserve(units)

    async def _count_earlier(self, limits: ModelLimits) -> None:
        """Once, so that a restart does not forget what was used."""
        async with self._counting:
            if limits.model in self._counted:
                return
            start = limits.model.day_start(self._clock())
            earlier = await self._log.used_since(limits.model.name, start)
            limits.add_earlier(Use(at, units) for at, units in earlier)
            self._counted.add(limits.model)

    async def _send(
        self, limits: ModelLimits, url: str, key: SecretStr, sent: dict[str, Any]
    ) -> tuple[httpx2.Response | None, CallStatus]:
        headers = {"Authorization": f"Bearer {key.get_secret_value()}"}
        name = limits.model.name
        try:
            async with asyncio.timeout(PATIENCE_SECONDS):
                reply = await self._http.post(
                    url, headers=headers, timeout=PATIENCE_SECONDS, **sent
                )
        except (TimeoutError, httpx2.TimeoutException):
            limits.busy()
            return None, CallStatus.TIMEOUT
        except httpx2.HTTPError:
            limits.busy()
            return None, CallStatus.PROVIDER_ERROR
        if reply.status_code != 200:
            # Only the code. The rest can repeat what the user said.
            logger.warning("%s answered HTTP %d", name, reply.status_code)
            return None, after_refusal(limits, reply)
        limits.answered()
        return reply, CallStatus.OK


def _with_length(wav: bytes) -> bytes:
    """Orpheus writes "unknown" where a WAV file says how long it is. Not every browser plays
    that."""
    start = wav.find(b"data", 12) + 8
    if start < 20:
        return wav
    whole, sound = (n.to_bytes(4, "little") for n in (len(wav) - 8, len(wav) - start))
    return wav[:4] + whole + wav[8 : start - 4] + sound + wav[start:]


def spoken(answer: str, total: int | None) -> str:
    """The part of an answer that is read out, as it is spoken. `total` is the amount on the card
    next to it. If it does not all fit, the end and the total matter most: they hold the question
    that the user has to answer."""
    text = re.sub(r"[\[\]]", "", answer)  # Orpheus takes words in brackets as stage directions.
    text = re.sub(r"₹(\d+(?:,\d+)*)", lambda price: f"{price[1].replace(',', '')} rupees", text)
    text = re.sub(r"\b(\d+) x ", r"\1 ", text)
    said = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    if total is not None and "rupees" not in text:
        said.insert(len(said) - 1, f"The total is {total} rupees.")
    kept = [len(said) - 1]
    is_total = [i for i, sentence in enumerate(said[:-1]) if "rupees" in sentence][-1:]
    for index in [*is_total, *range(len(said) - 1)]:
        longer = sorted({*kept, index})
        if len(" ".join(said[i] for i in longer)) > MOST_CHARACTERS:
            break
        kept = longer
    text = " ".join(said[i] for i in kept)
    if len(text) > MOST_CHARACTERS:
        text = text[:MOST_CHARACTERS].rpartition(" ")[0]
    return text
