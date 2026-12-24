"""Asks the first model that has room, and falls back to the next one if it fails."""

import asyncio
import logging
import math
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

import httpx2
from pydantic import SecretStr

from app.agent.llm.limits import ModelLimits, Use
from app.agent.llm.models import URLS, Model, Provider, parse_models
from app.agent.llm.wire import (
    InvalidReplyError,
    Message,
    Reply,
    Tool,
    ToolChoice,
    build_request,
    estimate_tokens,
    read_finish_reason,
    read_reply,
    read_usage,
    retry_seconds,
    tool_result,
)
from app.config import Settings
from app.services.clock import utc_now
from app.services.errors import ServiceError
from app.services.llm_log import CallLog, CallRecord, CallStatus

logger = logging.getLogger(__name__)

# An answer usually takes one or two seconds. If another model has room, waiting much longer for
# this one is slower than asking the other. The last model gets more time.
CALL_TIMEOUT_SECONDS = 6
LAST_CALL_TIMEOUT_SECONDS = 15
# A person is watching, so a longer wait than this goes to the next model instead.
MAX_WAIT_SECONDS = 4
PAUSE_AFTER_FAILURE_SECONDS = 60

type Check = Callable[[Reply], None]


class LlmUnavailableError(ServiceError):
    code = "LLM_UNAVAILABLE"

    def __init__(self, retry_after_seconds: float) -> None:
        super().__init__("Genie cannot answer right now.", "Try again in a minute.")
        # Infinite if every model has used up its day.
        self.retry_after_seconds = retry_after_seconds

    @property
    def is_temporary(self) -> bool:
        return math.isfinite(self.retry_after_seconds)


class LlmClient:
    """Shared by all turns, because the limits are."""

    def __init__(
        self,
        models: Sequence[Model],
        keys: Mapping[Provider, SecretStr | None],
        log: CallLog,
        http: httpx2.AsyncClient,
        clock: Callable[[], datetime] = utc_now,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._keys = {provider: key for provider, key in keys.items() if key}
        self._limits = [ModelLimits(m, clock) for m in models if m.provider in self._keys]
        self._log = log
        self._http = http
        self._clock = clock
        self._sleep = sleep
        self._counted = False
        self._counting = asyncio.Lock()

    def turn(
        self, user_id: UUID, gemini_only: bool = False, turn_id: UUID | None = None
    ) -> "LlmTurn":
        return LlmTurn(self, user_id, gemini_only, turn_id or uuid4())

    async def _count_earlier_calls(self) -> None:
        """Once, before the first call, so that a restart does not forget what was used."""
        async with self._counting:
            if self._counted:
                return
            now = self._clock()
            earlier = []
            for limits in self._limits:
                # Just after midnight the last minute began the day before.
                start = min(limits.model.day_start(now), now - timedelta(minutes=2))
                earlier.append(await self._log.used_since(limits.model.name, start))
            # Only when all were read, so that a second attempt counts nothing twice.
            for limits, calls in zip(self._limits, earlier, strict=True):
                limits.add_earlier(Use(at, tokens) for at, tokens in calls)
            self._counted = True

    async def _reserve(self, limits: ModelLimits, tokens: int) -> Use | None:
        """Waits a moment if that helps. None means: use another model."""
        waited = 0.0
        while seconds := limits.seconds_until_free(tokens):
            if waited + seconds > MAX_WAIT_SECONDS:
                return None
            await self._sleep(seconds)
            # Another turn may have taken the room meanwhile, so look again.
            waited += seconds
        return limits.reserve(tokens)


class LlmTurn:
    """The model calls of one chat turn, and what they add up to."""

    def __init__(self, client: LlmClient, user_id: UUID, gemini_only: bool, turn_id: UUID) -> None:
        self.id = turn_id
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.cost_usd = Decimal(0)
        # The model that answered last.
        self.model: str | None = None
        self._client = client
        self._user_id = user_id
        self._gemini_only = gemini_only

    async def ask(
        self,
        messages: Sequence[Message],
        tools: Sequence[Tool] = (),
        tool_choice: ToolChoice = "auto",
        max_output: int = 1000,
        check: Check | None = None,
    ) -> Reply:
        """`check` may raise InvalidReplyError. The model then gets one chance to correct its
        answer before the next model is asked."""
        await self._client._count_earlier_calls()
        shortest_wait = math.inf
        usable = [
            limits
            for limits in self._client._limits
            if limits.model.provider is Provider.GEMINI or not self._gemini_only
        ]
        for place, limits in enumerate(usable, start=1):
            asked = list(messages)
            for _ in range(2):
                body = build_request(limits.model, asked, tools, tool_choice, max_output)
                size = estimate_tokens(body) + max_output
                use = await self._client._reserve(limits, size)
                if use is None:
                    break
                has_next = any(
                    later.seconds_until_free(size) <= MAX_WAIT_SECONDS for later in usable[place:]
                )
                patience = CALL_TIMEOUT_SECONDS if has_next else LAST_CALL_TIMEOUT_SECONDS
                started = self._client._clock()
                # With "none" the model must answer in words, so any tool call is wrong.
                allowed = () if tool_choice == "none" else tools
                result = await self._send(limits, body, allowed, check, patience)
                if result.status is CallStatus.RATE_LIMITED:
                    # The provider did not count it either.
                    limits.release(use)
                use.tokens = result.input_tokens + result.output_tokens
                await self._record(limits.model, result, started)
                if result.status is CallStatus.OK and result.reply:
                    self.model = limits.model.name
                    return result.reply
                if result.status is not CallStatus.INVALID_REPLY:
                    break
                asked += _correction(result)
            shortest_wait = min(shortest_wait, limits.seconds_until_free(size))
        raise LlmUnavailableError(shortest_wait)

    async def _send(
        self,
        limits: ModelLimits,
        body: dict[str, Any],
        tools: Sequence[Tool],
        check: Check | None,
        patience: float,
    ) -> "_Result":
        model = limits.model
        key = self._client._keys[model.provider].get_secret_value()
        try:
            # For the whole call. The HTTP client only limits each step of it.
            async with asyncio.timeout(patience):
                response = await self._client._http.post(
                    URLS[model.provider],
                    json=body,
                    headers={"Authorization": f"Bearer {key}"},
                    timeout=patience,
                )
            if response.status_code != 200:
                # The body can repeat parts of the conversation, so only the code is logged.
                logger.warning("%s answered HTTP %d", model.name, response.status_code)
                return _Result(_after_refusal(limits, response))
            data = response.json()
            limits.answered()
        except (TimeoutError, httpx2.TimeoutException):
            limits.pause(PAUSE_AFTER_FAILURE_SECONDS)
            return _Result(CallStatus.TIMEOUT)
        except (httpx2.HTTPError, ValueError):
            # No connection, or an answer that is not JSON.
            limits.busy()
            return _Result(CallStatus.PROVIDER_ERROR)

        reply = None
        try:
            reply = read_reply(model, data, tools)
            if check:
                check(reply)
        except InvalidReplyError as error:
            logger.warning(
                "%s gave an unusable answer: finish_reason=%s, output_tokens=%d",
                model.name,
                read_finish_reason(data),
                read_usage(data)[1],
            )
            return _Result(CallStatus.INVALID_REPLY, *read_usage(data), reply, str(error))
        return _Result(CallStatus.OK, *read_usage(data), reply)

    async def _record(self, model: Model, result: "_Result", started: datetime) -> None:
        cost = model.cost(result.input_tokens, result.output_tokens)
        self.calls += 1
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens
        self.cost_usd += cost
        await self._client._log.add(
            CallRecord(
                user_id=self._user_id,
                turn_id=self.id,
                provider=model.provider,
                model=model.name,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                cost_usd=cost,
                latency_ms=round((self._client._clock() - started).total_seconds() * 1000),
                status=result.status,
                created_at=started,
            )
        )


@dataclass(frozen=True)
class _Result:
    """What came of one request."""

    status: CallStatus
    input_tokens: int = 0
    output_tokens: int = 0
    reply: Reply | None = None
    # Why the reply cannot be used.
    problem: str = ""


def _after_refusal(limits: ModelLimits, response: httpx2.Response) -> CallStatus:
    """What a refusal means, and how long to leave the model alone."""
    code = response.status_code
    # A 400 is about this one request. The model may be fine for the next one.
    seconds = retry_seconds(response)
    if code >= 500 and not seconds:
        limits.busy()
    elif code != 400:
        limits.pause(seconds or PAUSE_AFTER_FAILURE_SECONDS)
    if code == 429:
        return CallStatus.RATE_LIMITED
    return CallStatus.PROVIDER_ERROR if code >= 500 else CallStatus.REFUSED


def _correction(result: _Result) -> list[Message]:
    """What the model sees when it gets its second chance."""
    text = f"That answer could not be used. {result.problem}"
    if result.reply is None:
        return [{"role": "user", "content": text}]
    if result.reply.tool_calls:
        # Every tool call must be followed by its result.
        return [
            result.reply.message(),
            *(tool_result(call, text) for call in result.reply.tool_calls),
        ]
    return [result.reply.message(), {"role": "user", "content": text}]


def create_llm_client(settings: Settings, log: CallLog, http: httpx2.AsyncClient) -> LlmClient:
    keys = {Provider.GEMINI: settings.gemini_api_key, Provider.GROQ: settings.groq_api_key}
    return LlmClient(parse_models(settings.llm_models), keys, log, http)
