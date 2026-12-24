"""The language model client, with a fake clock and fake providers. No real model is called."""

import asyncio
import json
import math
import random
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx2
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.agent.llm import client as llm_client
from app.agent.llm.client import LlmClient, LlmUnavailableError, create_llm_client
from app.agent.llm.limits import ModelLimits
from app.agent.llm.models import MODELS, Provider, parse_models
from app.agent.llm.wire import InvalidReplyError, Reply, Tool, tool_result
from app.config import Settings
from app.db.engine import Database, create_engine
from app.db.models import LlmCall
from app.services.llm_log import CallRecord, CallStatus, DatabaseCallLog
from tests.test_catalog import user

pytestmark = pytest.mark.anyio

FIRST, SECOND, GROQ = "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "openai/gpt-oss-120b"
ALL = f"{FIRST},{SECOND},{GROQ}"
# 13:00 in India. The Gemini day ends half an hour later.
NOON = datetime(2026, 12, 24, 7, 30, tzinfo=UTC)
HELLO = [{"role": "user", "content": "hello"}]
SEARCH = Tool("search", "Finds dishes.", {"type": "object", "properties": {}})

type Answer = httpx2.Response | Exception


class Clock:
    def __init__(self, now: datetime = NOON) -> None:
        self.now = now
        self.slept: list[float] = []

    def __call__(self) -> datetime:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += timedelta(seconds=seconds)
        await asyncio.sleep(0)


class MemoryLog:
    def __init__(self) -> None:
        self.records: list[CallRecord] = []

    async def add(self, record: CallRecord) -> None:
        self.records.append(record)

    async def used_since(self, model: str, start: datetime) -> Sequence[tuple[datetime, int]]:
        return []


def says(
    text: str | None = "hi", calls: list[Any] | None = None, reason: str = "stop", **usage: int
) -> httpx2.Response:
    message: dict[str, Any] = {"role": "assistant", "content": text}
    if calls is not None:
        message["tool_calls"] = calls
    usage = usage or {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120}
    choice = {"message": message, "finish_reason": reason}
    return httpx2.Response(200, json={"choices": [choice], "usage": usage})


def wants(name: str = "search", arguments: str = "{}", **extra: Any) -> dict[str, Any]:
    function = {"name": name, "arguments": arguments}
    return {"id": "call_1", "type": "function", "function": function} | extra


class World:
    """Fake providers. `answers` are used up in order, and after that every model says hi."""

    def __init__(self, models: str = ALL, log: Any = None, clock: Clock | None = None) -> None:
        self.clock = clock or Clock()
        self.log = log or MemoryLog()
        self.answers: dict[str, list[Answer]] = {}
        self.requests: list[httpx2.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.on_request: Callable[[str], httpx2.Response | None] = lambda _: None
        keys = {Provider.GEMINI: SecretStr("gem-key"), Provider.GROQ: SecretStr("groq-key")}
        self.http = httpx2.AsyncClient(transport=httpx2.MockTransport(self._handle))
        self.client = LlmClient(
            parse_models(models), keys, self.log, self.http, self.clock, self.clock.sleep
        )

    async def _handle(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        self.requests.append(request)
        self.bodies.append(body)
        if (refused := self.on_request(body["model"])) is not None:
            return refused
        waiting = self.answers.get(body["model"])
        answer = waiting.pop(0) if waiting else says()
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def asked(self) -> list[str]:
        return [body["model"] for body in self.bodies]

    async def ask(self, **options: Any) -> Reply:
        gemini_only = options.pop("gemini_only", False)
        turn = self.client.turn(uuid4(), gemini_only)
        return await turn.ask(options.pop("messages", HELLO), **options)


# --- Which model answers ------------------------------------------------------------------


async def test_the_first_model_answers() -> None:
    world = World()
    reply = await world.ask()
    assert (reply.model, reply.text, world.asked) == (FIRST, "hi", [FIRST])
    [request] = world.requests
    assert request.url.host == "generativelanguage.googleapis.com"
    assert request.headers["Authorization"] == "Bearer gem-key"


@pytest.mark.parametrize(
    ("answer", "status"),
    [
        (httpx2.ReadTimeout("slow"), CallStatus.TIMEOUT),
        (httpx2.Response(429), CallStatus.RATE_LIMITED),
        (httpx2.Response(401), CallStatus.REFUSED),
        (httpx2.Response(404), CallStatus.REFUSED),
    ],
)
async def test_a_failing_model_is_left_alone_for_a_minute(
    answer: Answer, status: CallStatus
) -> None:
    world = World()
    world.answers[FIRST] = [answer]
    assert (await world.ask()).model == SECOND
    assert [record.status for record in world.log.records] == [status, CallStatus.OK]
    world.clock.now += timedelta(seconds=55)
    assert (await world.ask()).model == SECOND
    world.clock.now += timedelta(seconds=5)
    assert (await world.ask()).model == FIRST
    assert world.asked == [FIRST, SECOND, SECOND, FIRST]


@pytest.mark.parametrize(
    "answer",
    [
        httpx2.Response(500, text="oops"),
        httpx2.Response(503),
        httpx2.Response(200, text="<html>"),
        httpx2.ConnectError("no route"),
    ],
    ids=["500", "503", "html", "no route"],
)
async def test_a_busy_model_is_asked_again_soon_and_then_less_often(answer: Answer) -> None:
    world = World()
    world.answers[FIRST] = [answer] * 5
    # Genie waits up to 4 seconds for a model, so it asks again that much earlier.
    for pause in (10, 20, 40, 60, 60):
        assert (await world.ask()).model == SECOND
        assert [r.status for r in world.log.records[-2:]] == [
            CallStatus.PROVIDER_ERROR,
            CallStatus.OK,
        ]
        world.clock.now += timedelta(seconds=pause - 5)
        assert (await world.ask()).model == SECOND
        world.clock.now += timedelta(seconds=5)
    assert (await world.ask()).model == FIRST
    # One good answer, and the next hiccup is a short one again.
    world.answers[FIRST] = [answer]
    await world.ask()
    world.clock.now += timedelta(seconds=10)
    assert (await world.ask()).model == FIRST


async def test_a_refused_request_does_not_block_the_model() -> None:
    world = World()
    world.answers[FIRST] = [httpx2.Response(400)]
    assert (await world.ask()).model == SECOND
    assert (await world.ask()).model == FIRST


async def test_the_whole_call_has_a_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    async def trickle(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(5)
        return says()

    monkeypatch.setattr(llm_client, "LAST_CALL_TIMEOUT_SECONDS", 0.05)
    log = MemoryLog()
    keys = {Provider.GEMINI: SecretStr("k")}
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(trickle))
    client = LlmClient([MODELS[FIRST]], keys, log, http)
    with pytest.raises(LlmUnavailableError):
        await client.turn(uuid4()).ask(HELLO)
    assert [record.status for record in log.records] == [CallStatus.TIMEOUT]


@pytest.mark.parametrize("is_other_full", [False, True])
async def test_a_slow_model_gets_more_time_only_if_there_is_no_other(
    monkeypatch: pytest.MonkeyPatch, is_other_full: bool
) -> None:
    async def answer(request: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(0.3 if json.loads(request.content)["model"] == FIRST else 0)
        return says()

    monkeypatch.setattr(llm_client, "CALL_TIMEOUT_SECONDS", 0.05)
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(answer))
    keys = {Provider.GEMINI: SecretStr("k")}
    client = LlmClient([MODELS[FIRST], MODELS[SECOND]], keys, MemoryLog(), http)
    if is_other_full:
        client._limits[1].pause(60)
    turn = client.turn(uuid4())
    await turn.ask(HELLO)
    assert (turn.model, turn.calls) == ((FIRST, 1) if is_other_full else (SECOND, 2))


async def test_groq_comes_last_and_never_for_evals() -> None:
    world = World()
    for model in (FIRST, SECOND):
        world.answers[model] = [httpx2.Response(500)]
    reply = await world.ask()
    assert (reply.model, world.asked) == (GROQ, [FIRST, SECOND, GROQ])
    assert world.requests[-1].url.host == "api.groq.com"
    assert world.requests[-1].headers["Authorization"] == "Bearer groq-key"

    with pytest.raises(LlmUnavailableError) as error:
        await world.ask(gemini_only=True)
    assert len(world.asked) == 3
    assert error.value.retry_after_seconds == pytest.approx(10)


async def test_every_model_failing_is_an_error_people_can_read() -> None:
    world = World()
    world.answers = {name: [httpx2.Response(500)] for name in (FIRST, SECOND, GROQ)}
    with pytest.raises(LlmUnavailableError) as error:
        await world.ask()
    assert (error.value.code, world.asked) == ("LLM_UNAVAILABLE", [FIRST, SECOND, GROQ])


async def test_models_without_a_key_are_skipped() -> None:
    http = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda _: says()))
    settings = Settings(_env_file=None, groq_api_key=SecretStr("k"))
    reply = await create_llm_client(settings, MemoryLog(), http).turn(uuid4()).ask(HELLO)
    assert reply.model == GROQ
    without = create_llm_client(Settings(_env_file=None), MemoryLog(), http)
    with pytest.raises(LlmUnavailableError):
        await without.turn(uuid4()).ask(HELLO)


def test_a_model_without_known_limits_is_refused() -> None:
    assert [model.name for model in parse_models(f" {GROQ}, {FIRST}")] == [GROQ, FIRST]
    with pytest.raises(ValueError, match="no limits are known for gemini-9"):
        parse_models(f"{FIRST},gemini-9")


# --- When a provider says how long to wait ------------------------------------------------


def gemini_429(delay: str, quota: str) -> httpx2.Response:
    details = [
        {
            "@type": "type.googleapis.com/google.rpc.QuotaFailure",
            "violations": [{"quotaId": quota}],
        },
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay},
    ]
    return httpx2.Response(429, json=[{"error": {"code": 429, "details": details}}])


@pytest.mark.parametrize(
    ("answer", "seconds"),
    [
        (gemini_429("22s", "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"), 22),
        (gemini_429("7.5s", "GenerateRequestsPerMinutePerProjectPerModel-FreeTier"), 7.5),
        (gemini_429("70236s", "GenerateRequestsPerDayPerProjectPerModel-FreeTier"), 70236),
        (httpx2.Response(429, headers={"Retry-After": "9"}), 9),
        (httpx2.Response(429, headers={"Retry-After": "Thu, 24 Dec 2026 08:00:00 GMT"}), 60),
        (httpx2.Response(503, headers={"Retry-After": "120"}), 120),
    ],
)
async def test_the_providers_retry_time_is_followed(answer: Answer, seconds: float) -> None:
    world = World(f"{FIRST},{SECOND}")
    world.answers[FIRST] = [answer]
    await world.ask()
    world.clock.now += timedelta(seconds=seconds - 4.5)
    assert (await world.ask()).model == SECOND
    world.clock.now += timedelta(seconds=4.5)
    assert (await world.ask()).model == FIRST
    assert world.clock.slept == []


async def test_a_short_wait_is_better_than_another_model() -> None:
    world = World()
    world.answers[FIRST] = [httpx2.Response(429, headers={"Retry-After": "30"})]
    await world.ask()
    world.clock.now += timedelta(seconds=26)
    assert (await world.ask()).model == FIRST
    assert world.clock.slept == [pytest.approx(4)]


# --- Our own counting ---------------------------------------------------------------------


async def test_requests_per_minute() -> None:
    world = World(f"{FIRST},{SECOND}")
    for _ in range(15):
        await world.ask()
    assert (await world.ask()).model == SECOND
    assert world.asked == [FIRST] * 15 + [SECOND]
    world.clock.now += timedelta(seconds=62)
    assert (await world.ask()).model == FIRST


async def test_tokens_per_minute_use_the_real_numbers() -> None:
    world = World(GROQ)
    # The estimate is about 1,000 tokens, but the answer says 6,000.
    world.answers[GROQ] = [says(prompt_tokens=5500, completion_tokens=500, total_tokens=6000)]
    await world.ask()
    assert (await world.ask(max_output=1900)).model == GROQ
    with pytest.raises(LlmUnavailableError) as error:
        await world.ask(max_output=1900)
    assert error.value.retry_after_seconds == pytest.approx(62)
    # A request that could never fit is not sent either.
    world.clock.now += timedelta(days=2)
    with pytest.raises(LlmUnavailableError):
        await world.ask(max_output=8000)
    assert len(world.asked) == 2


async def test_parallel_turns_share_the_limit() -> None:
    world = World(f"{FIRST},{SECOND}")
    replies = await asyncio.gather(*(world.ask() for _ in range(30)))
    models = [reply.model for reply in replies]
    assert (models.count(FIRST), models.count(SECOND)) == (15, 15)


async def test_a_refused_request_gives_back_only_its_own_place() -> None:
    """Fifteen equal requests at the same moment, and the first one gets a 429."""
    world = World(FIRST)
    world.answers[FIRST] = [httpx2.Response(429, headers={"Retry-After": "0.001"})]
    results = await asyncio.gather(*(world.ask() for _ in range(15)), return_exceptions=True)
    assert sum(isinstance(result, Exception) for result in results) == 1
    [limits] = world.client._limits
    assert [use.tokens for use in limits._uses] == [120] * 14


def test_equal_requests_are_not_mixed_up() -> None:
    limits = ModelLimits(MODELS[GROQ], Clock())
    answered, refused = limits.reserve(1000), limits.reserve(1000)
    limits.release(refused)
    # Its real size arrives later, and has to count.
    answered.tokens = 7500
    assert limits.seconds_until_free(1000) == 62


async def test_the_retry_time_is_for_this_request() -> None:
    """A small request would fit now, but this one has to wait for the minute to end."""
    world = World(GROQ)
    world.answers[GROQ] = [says(prompt_tokens=5000, completion_tokens=0, total_tokens=5000)]
    await world.ask()
    long = [{"role": "user", "content": "x" * 9000}]
    with pytest.raises(LlmUnavailableError) as error:
        await world.ask(messages=long)
    assert error.value.retry_after_seconds == pytest.approx(62)


async def test_requests_per_day_end_at_midnight_pacific() -> None:
    world = World(FIRST)
    world.clock.now = NOON - timedelta(hours=3)
    for _ in range(500):
        await world.ask()
        world.clock.now += timedelta(seconds=5)
    with pytest.raises(LlmUnavailableError) as error:
        await world.ask()
    assert error.value.retry_after_seconds == math.inf
    world.clock.now = datetime(2026, 12, 24, 7, 59, 59, tzinfo=UTC)
    with pytest.raises(LlmUnavailableError):
        await world.ask()
    world.clock.now = datetime(2026, 12, 24, 8, 0, tzinfo=UTC)
    assert (await world.ask()).model == FIRST


async def test_the_reset_moves_with_american_summer_time() -> None:
    model = MODELS[FIRST]
    assert model.day_start(datetime(2027, 7, 1, 12, tzinfo=UTC)) == datetime(
        2027, 7, 1, 7, tzinfo=UTC
    )
    assert MODELS[GROQ].day_start(NOON) == NOON - timedelta(days=1)


async def test_tokens_per_day() -> None:
    world = World(GROQ)
    big: dict[str, Any] = {"prompt_tokens": 6000, "completion_tokens": 900, "total_tokens": 6900}
    for _ in range(28):
        world.answers[GROQ] = [says(**big)]
        await world.ask()
        world.clock.now += timedelta(seconds=62)
    # 193,200 used, so 6,800 are left.
    with pytest.raises(LlmUnavailableError):
        await world.ask(max_output=6900)
    assert (await world.ask(max_output=6000)).model == GROQ


@pytest.mark.parametrize("seed", range(5))
async def test_a_strict_provider_never_has_to_refuse(seed: int) -> None:
    """The provider keeps its own count, written in a different way, for random traffic."""
    chance = random.Random(seed)  # noqa: S311
    world = World()
    seen: dict[str, list[tuple[datetime, int]]] = {FIRST: [], SECOND: [], GROQ: []}
    refusals = []

    def strict(name: str) -> httpx2.Response:
        now, model = world.clock.now, MODELS[name]
        minute = [tokens for at, tokens in seen[name] if (now - at).total_seconds() < 60]
        size = chance.randint(200, 900)
        if len(minute) >= model.requests_per_minute or sum(minute) > model.tokens_per_minute:
            refusals.append(name)
            return httpx2.Response(429)
        seen[name].append((now, size))
        return says(prompt_tokens=size - 50, completion_tokens=50, total_tokens=size)

    world.on_request = strict
    answered = 0
    for _ in range(600):
        world.clock.now += timedelta(seconds=chance.choice([0, 0, 0.2, 1, 3]))
        try:
            await world.ask()
            answered += 1
        except LlmUnavailableError:
            pass
    assert refusals == []
    # It must not be so careful that the free allowance is wasted.
    minutes = (world.clock.now - NOON).total_seconds() / 60
    assert answered >= 40 * minutes * 0.85
    assert all(seen.values())


# --- Answers we cannot use ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (says(None, []), "empty"),
        (says("  "), "empty"),
        (says(None, [wants("place_order")]), "no such tool. The tools are: search"),
        (says(None, [wants(arguments='{"query": ')]), "not valid JSON"),
        (says(None, [wants(arguments="[1]")]), "must be a JSON object"),
        (says("half a sen", reason="length"), "cut off"),
        (says("half a sen", reason="content_filter"), "stopped before its end"),
        (httpx2.Response(200, json={"choices": []}), "no usable content"),
        (httpx2.Response(200, json={"choices": [{"message": None}]}), "no usable content"),
        (httpx2.Response(200, json=[]), "no usable content"),
    ],
)
async def test_one_chance_to_correct_an_answer(answer: httpx2.Response, problem: str) -> None:
    world = World()
    world.answers[FIRST] = [answer]
    reply = await world.ask(tools=[SEARCH])
    assert (reply.model, reply.text, world.asked) == (FIRST, "hi", [FIRST, FIRST])
    assert problem in world.bodies[1]["messages"][-1]["content"]
    assert [record.status for record in world.log.records] == ["invalid_reply", "ok"]


@pytest.mark.parametrize("reason", ["stop", "content_filter", "length"])
async def test_an_empty_answer_is_asked_again_then_passed_on(
    reason: str, caplog: pytest.LogCaptureFixture
) -> None:
    world = World()
    world.answers[FIRST] = [says(None, reason=reason), says("", reason=reason)]
    reply = await world.ask()
    assert (reply.model, world.asked) == (SECOND, [FIRST, FIRST, SECOND])
    assert [record.status for record in world.log.records] == ["invalid_reply"] * 2 + ["ok"]
    line = f"{FIRST} gave an unusable answer: finish_reason={reason}, output_tokens=20"
    assert caplog.messages == [line, line]


async def test_a_tool_call_is_wrong_when_words_were_asked_for() -> None:
    world = World()
    world.answers[FIRST] = [says(None, [wants()], reason="tool_calls")]
    reply = await world.ask(tools=[SEARCH], tool_choice="none")
    assert (reply.text, world.asked) == ("hi", [FIRST, FIRST])
    assert "Answer in words" in world.bodies[1]["messages"][-1]["content"]


async def test_after_two_wrong_answers_the_next_model_starts_fresh() -> None:
    world = World()
    world.answers[FIRST] = [says(""), says("")]
    assert (await world.ask()).model == SECOND
    assert world.asked == [FIRST, FIRST, SECOND]
    assert world.bodies[2]["messages"] == HELLO
    # A wrong answer is no reason to avoid the model next time.
    assert (await world.ask()).model == FIRST


async def test_the_caller_can_check_the_answer() -> None:
    def no_seven(reply: Reply) -> None:
        if [call for call in reply.tool_calls if call.arguments.get("spice") == 7]:
            raise InvalidReplyError("spice goes from 0 to 5.")

    world = World()
    world.answers[FIRST] = [
        says(None, [wants(arguments='{"spice": 7}')]),
        says(None, [wants(arguments='{"spice": 4}')]),
    ]
    reply = await world.ask(tools=[SEARCH], check=no_seven)
    assert reply.tool_calls[0].arguments == {"spice": 4}
    # Every tool call is followed by its result, or the providers refuse the conversation.
    _, call, result = world.bodies[1]["messages"]
    assert call["tool_calls"][0]["id"] == result["tool_call_id"] == "call_1"
    assert "spice goes from 0 to 5." in result["content"]


# --- What is sent -------------------------------------------------------------------------


SIGNATURE = {"google": {"thought_signature": "abc"}}


@pytest.mark.parametrize(
    ("answering", "extra"),
    [
        (FIRST, SIGNATURE),
        (SECOND, {"google": {"thought_signature": "skip_thought_signature_validator"}}),
        (GROQ, None),
    ],
)
async def test_a_tool_call_can_be_continued_by_any_model(answering: str, extra: Any) -> None:
    world = World(FIRST)
    world.answers[FIRST] = [
        says("Let me look.", [wants(arguments='{"query": "डोसा"}', extra_content=SIGNATURE)])
    ]
    reply = await world.ask(tools=[SEARCH])
    messages = [*HELLO, reply.message(), tool_result(reply.tool_calls[0], '{"found": 1}')]

    other = World(answering)
    await other.ask(messages=messages, tools=[SEARCH])
    _, call, result = other.bodies[0]["messages"]
    # Text next to a tool call makes Gemini refuse the message.
    assert set(call) == {"role", "tool_calls"}
    [sent] = call["tool_calls"]
    assert sent.get("extra_content") == extra
    assert json.loads(sent["function"]["arguments"]) == {"query": "डोसा"}
    assert (result["role"], result["tool_call_id"]) == ("tool", "call_1")


async def test_each_provider_gets_its_own_name_for_the_output_limit() -> None:
    for model, expected, other in [
        (FIRST, "max_tokens", "max_completion_tokens"),
        (GROQ, "max_completion_tokens", "max_tokens"),
    ]:
        world = World(model)
        await world.ask(max_output=300, tools=[SEARCH], tool_choice="required")
        [body] = world.bodies
        assert body[expected] == 300 and other not in body
        assert body["tool_choice"] == "required"
        assert body["tools"][0]["function"]["name"] == "search"
        await world.ask()
        assert "tools" not in world.bodies[1] and "tool_choice" not in world.bodies[1]


# --- Cost and the log ---------------------------------------------------------------------


async def test_a_turn_adds_up_all_its_calls() -> None:
    world = World()
    # Gemini's thinking is only in the total: 116 read, 28 + 516 written.
    world.answers[FIRST] = [
        says("", prompt_tokens=116, completion_tokens=28, total_tokens=660),
        httpx2.Response(500),
    ]
    world.answers[SECOND] = [says(prompt_tokens=1000, completion_tokens=100, total_tokens=1100)]
    turn = world.client.turn(user_id := uuid4())
    await turn.ask(HELLO)
    assert (turn.calls, turn.input_tokens, turn.output_tokens) == (3, 1116, 644)
    # 116 x 0.30 + 544 x 2.50 + 1000 x 0.25 + 100 x 1.50, for a million tokens.
    assert turn.cost_usd == Decimal("0.0017948")
    assert turn.model == SECOND
    assert {(record.user_id, record.turn_id) for record in world.log.records} == {
        (user_id, turn.id)
    }


async def test_no_text_and_no_key_reaches_the_logs(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    world = World()
    secret = "my peanut allergy"
    for model in (FIRST, SECOND, GROQ):
        world.answers[model] = [httpx2.Response(400, text=f"bad request: {secret}")]
    with pytest.raises(LlmUnavailableError) as error:
        await world.ask(messages=[{"role": "user", "content": secret}])
    for text in (caplog.text, str(world.log.records), str(error.value)):
        assert "peanut" not in text and "gem-key" not in text and "groq-key" not in text
    assert "answered HTTP 400" in caplog.text


async def test_a_restart_remembers_what_was_used(database: Database) -> None:
    """Two clients, one after the other, with the same database."""
    user_id = await user(database)
    log = DatabaseCallLog(database)
    # The table is shared with other tests, so this one has a day of its own.
    clock = Clock(datetime(2031, 1, 10, 12, tzinfo=UTC))
    before = World(f"{FIRST},{SECOND}", log, clock)
    before.answers[FIRST] = [
        httpx2.Response(429, headers={"Retry-After": "0.001"}),
        *(says(prompt_tokens=90, completion_tokens=10, total_tokens=100) for _ in range(14)),
    ]
    for _ in range(15):
        await before.client.turn(user_id).ask(HELLO)
        clock.now += timedelta(seconds=1)
    async with database.without_user() as session:
        rows = (
            await session.scalars(
                select(LlmCall).where(LlmCall.user_id == user_id).order_by(LlmCall.id)
            )
        ).all()
    assert [row.status for row in rows] == ["rate_limited", "ok"] + ["ok"] * 14
    assert (rows[-1].model, rows[-1].input_tokens, rows[-1].output_tokens) == (FIRST, 90, 10)
    assert rows[-1].cost_usd == Decimal("0.000052")

    after = World(f"{FIRST},{SECOND}", log, clock)
    # 14 calls count. The refused one does not, so there is room for exactly one.
    assert [(await after.client.turn(user_id).ask(HELLO)).model for _ in range(2)] == [
        FIRST,
        SECOND,
    ]
    [first, _] = after.client._limits
    assert sorted(use.tokens for use in first._uses) == [100] * 14 + [120]


async def test_a_lost_log_row_does_not_lose_the_answer(caplog: pytest.LogCaptureFixture) -> None:
    """The user does not exist, so the database refuses the row."""

    class Counted(DatabaseCallLog):
        async def used_since(self, model: str, start: datetime) -> list[tuple[datetime, int]]:
            return []

    nowhere = Database(create_engine(SecretStr("postgresql://nobody@127.0.0.1:1/none")))
    world = World(log=Counted(nowhere))
    assert (await world.ask()).text == "hi"
    assert "a model call was not logged" in caplog.text


async def test_a_failed_count_is_repeated_not_doubled() -> None:
    class Flaky(MemoryLog):
        reads = 0

        async def used_since(self, model: str, start: datetime) -> Sequence[tuple[datetime, int]]:
            self.reads += 1
            if self.reads == 2:
                raise OSError("database asleep")
            return [(NOON - timedelta(hours=1), 100)]

    world = World(f"{FIRST},{SECOND}", Flaky())
    with pytest.raises(OSError, match="asleep"):
        await world.ask()
    await world.ask()
    assert [len(limits._uses) for limits in world.client._limits] == [2, 1]
