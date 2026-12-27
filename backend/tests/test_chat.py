"""Genie over HTTP: the stream of events, lost connections, limits and failures.

The app runs on a real port. Only the language models are played by the tests.
"""

import asyncio
import json
import logging
import socket
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from uuid import uuid4

import httpx2
import pytest
import uvicorn
from fastapi import routing

from app.agent import turns as turns_module
from app.agent.cards import Swap, chips, show_options
from app.agent.lookup import Option
from app.agent.state import ChatState, Pending, Waiting
from app.agent.turns import Turns
from app.api.rate_limit import ChatsPerDay
from app.config import Settings
from app.db.engine import Database
from app.main import create_app
from app.services.errors import DailyLimitError
from evals.dataset import DISHES, INTENTS, RESTAURANTS, Row
from evals.genie import Genie as EvalGenie
from evals.genie import GenieUnavailableError, read_events
from evals.grade import grade
from evals.run import play
from tests.conftest import WEB_ORIGIN
from tests.talk import Stage
from tests.test_accounts import new_email, sign_up
from tests.test_genie_requests import MEANINGS
from tests.test_llm_client import says

pytestmark = pytest.mark.anyio

type Event = tuple[str, dict[str, Any]]


class Person:
    """Someone who is logged in to the web app."""

    def __init__(self, http: httpx2.AsyncClient, stage: Stage) -> None:
        self.http = http
        self.stage = stage
        self.session_id: str | None = None

    @asynccontextmanager
    async def open(self, **body: Any) -> AsyncIterator[AsyncIterator[Event]]:
        """The events while they arrive."""
        if self.session_id:
            body = {"session_id": self.session_id} | body
        async with self.http.stream("POST", "/api/chat", json=body) as reply:
            assert reply.status_code == 200
            yield self._follow(read_events(reply))

    async def _follow(self, events: AsyncIterator[Event]) -> AsyncIterator[Event]:
        async for name, data in events:
            if name == "turn.started":
                self.session_id = data["session_id"]
            yield name, data

    async def send(self, **body: Any) -> list[Event]:
        async with self.open(**body) as events:
            return [event async for event in events]

    async def say(self, message: str, **meaning: Any) -> list[Event]:
        if meaning:
            self.stage.models.meanings[message] = meaning
        return await self.send(message=message)

    async def refused(self, **body: Any) -> tuple[int, str]:
        reply = await self.http.post("/api/chat", json=body)
        return reply.status_code, reply.json()["code"]

    async def saved(self) -> dict[str, Any]:
        reply = await self.http.get(f"/api/chat/{self.session_id}")
        assert reply.status_code == 200
        assert reply.headers["cache-control"] == "no-store"
        saved: dict[str, Any] = reply.json()
        return saved

    async def when_done(self) -> dict[str, Any]:
        for _ in range(100):
            if not (saved := await self.saved())["is_answering"]:
                return saved
            await asyncio.sleep(0.05)
        raise AssertionError("The turn never ended")

    async def orders(self) -> list[dict[str, Any]]:
        orders: list[dict[str, Any]] = (await self.http.get("/api/orders")).json()["orders"]
        return orders


class Site:
    def __init__(self, url: str, stage: Stage, app: Any, server: uvicorn.Server) -> None:
        self.url, self.stage, self.app, self.server = url, stage, app, server
        self.browsers: list[httpx2.AsyncClient] = []

    async def person(self, **profile: Any) -> Person:
        http = httpx2.AsyncClient(base_url=self.url, headers={"Origin": WEB_ORIGIN}, timeout=30)
        self.browsers.append(http)
        rules: dict[str, Any] = {
            "diet": "nonveg",
            "allergens": [],
            "budget": None,
            "locality": "City centre",
        }
        assert (await sign_up(http, new_email(), **rules | profile)).status_code == 201
        # The cookie is only sent over https, and this test has none.
        session = http.cookies.get("twiggy_session")
        http.headers["Cookie"] = f"twiggy_session={session}"
        return Person(http, self.stage)


@pytest.fixture
async def site(settings: Settings, database: Database) -> AsyncIterator[Site]:
    app = create_app(settings)
    stage = Stage(settings, database)
    app.state.turns = Turns(stage.genie)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning"))
        serving = asyncio.create_task(server.serve(sockets=[listener]))
        while not server.started:  # noqa: ASYNC110
            await asyncio.sleep(0.01)
        site = Site(f"http://127.0.0.1:{listener.getsockname()[1]}", stage, app, server)
        yield site
        stage.models.may_answer.set()
        for browser in site.browsers:
            await browser.aclose()
        server.should_exit = True
        await serving


def one(events: list[Event], name: str) -> dict[str, Any]:
    [data] = [data for kind, data in events if kind == name]
    return data


def names(events: list[Event]) -> list[str]:
    return [name for name, _ in events]


DOSA = {"action": "order", "dish": "masala dosa"}


# --- A conversation -----------------------------------------------------------------------


async def test_order_edit_swap_and_confirm(site: Site) -> None:
    person = await site.person(city="Bengaluru")
    first = await person.say("a masala dosa", **DOSA)
    assert names(first)[0] == "turn.started"
    assert names(first)[-1] == "turn.finished"
    assert {"decision", "tool.started", "tool.finished", "cart.updated"} <= set(names(first))
    assert len({data["turn_id"] for _, data in first}) == 1
    assert [data["seq"] for _, data in first] == list(range(1, len(first) + 1))
    assert names(first).index("preview") < names(first).index("text.delta")

    edit = {"action": "edit", "edit": "quantity", "quantity": 2}
    second = one(await person.say("make it two", **edit), "preview")["preview"]
    [dosa] = second["cart"]["items"]
    assert dosa["quantity"] == 2

    cheaper = {"action": "edit", "edit": "swap", "cheaper": True}
    third = one(await person.say("something cheaper", **cheaper), "preview")["preview"]
    [other] = third["cart"]["items"]
    assert other["quantity"] == 2
    assert other["unit_price"] < dosa["unit_price"]

    # The card of an earlier message orders nothing.
    old = await person.send(action="confirm", confirmation_id=second["confirmation_id"])
    assert (await person.orders(), names(old).count("preview")) == ([], 1)
    newest = one(old, "preview")["preview"]["confirmation_id"]
    done = await person.send(action="confirm", confirmation_id=newest)
    assert one(done, "order.updated")["order"]["total"] == third["total"]
    assert one(done, "cart.updated")["cart"]["items"] == []
    assert len(await person.orders()) == 1


async def test_a_typed_yes_and_the_second_warning(site: Site) -> None:
    person = await site.person(city="Bengaluru", budget=1)
    card = one(await person.say("a masala dosa", **DOSA), "preview")["preview"]
    assert (card["stage"], card["needs_second_confirmation"]) == (1, True)
    events = await person.say("yes")
    warning = one(events, "preview")["preview"]
    assert (warning["stage"], await person.orders()) == (2, [])
    assert warning["reasons"]
    assert warning["confirmation_id"] != card["confirmation_id"]
    # The card has both buttons, so nothing distracts from the warning.
    assert "suggestions" not in names(events)
    await person.say("yes")
    assert len(await person.orders()) == 1


async def test_a_reloaded_page_can_show_everything_again(site: Site) -> None:
    person = await site.person(city="Bengaluru")
    events = await person.say("a masala dosa", **DOSA)
    saved = await person.saved()
    assert [(m["role"], m["content"]) for m in saved["messages"]] == [
        ("user", "a masala dosa"),
        ("assistant", one(events, "text.delta")["text"]),
    ]
    trace = saved["messages"][1]["trace"]
    assert {"preview", "decision", "suggestions"} <= {event["event"] for event in trace["events"]}
    assert trace["usage"]["llm_calls"] == 2
    # Only this preview can still be confirmed.
    confirmation_id = one(events, "preview")["preview"]["confirmation_id"]
    assert saved["confirmation_id"] == confirmation_id
    await person.send(action="confirm", confirmation_id=confirmation_id)
    assert (await person.saved())["confirmation_id"] is None


async def test_the_model_calls_have_the_id_of_the_turn(site: Site) -> None:
    person = await site.person(city="Bengaluru")
    events = await person.say("a masala dosa", **DOSA)
    turn_ids = {str(call.turn_id) for call in site.stage.log.records}
    assert turn_ids == {events[0][1]["turn_id"]}


# --- Cards and chips ----------------------------------------------------------------------


async def test_dishes_of_several_restaurants_are_compared(site: Site) -> None:
    person = await site.person(city="Pune", diet="veg")
    events = await person.say("paneer biryani", action="order", dish="paneer biryani")
    rows = one(events, "comparison")["rows"]
    # The card has the names and the prices, so the text does not repeat them.
    text = one(events, "text.delta")["text"]
    assert text == "There is no paneer biryani available in Pune right now. How about one of these?"
    assert 2 <= len(rows) <= 3
    for row in rows:
        dish = DISHES[row["dish"]["id"]]
        place = RESTAURANTS[row["restaurant"]["id"]]
        assert dish["restaurant_id"] == place["id"]
        assert (dish["name"], dish["price"]) == (row["dish"]["name"], row["dish"]["price"])
        assert (place["city"], dish["veg_type"]) == ("Pune", "veg")
    offered = one(events, "suggestions")["chips"]
    assert [chip["message"] for chip in offered] == [row["dish"]["name"] for row in rows]
    # A tap on the last one takes that dish.
    picked = offered[-1]["message"]
    turn = await person.say(picked, action="order", dish=picked)
    [line] = one(turn, "preview")["preview"]["cart"]["items"]
    assert line["dish_id"] == rows[-1]["dish"]["id"]


async def test_dishes_of_one_restaurant_are_a_list() -> None:
    events: list[Event] = []

    async def emit(name: str, data: dict[str, Any]) -> None:
        events.append((name, data))

    vada = Option("D1", "Vada", "R1", "Dosa Co 25", 100, 30, "South Indian", "veg", 2, 4.5, 4.1, 2)
    await show_options(emit, [])
    await show_options(emit, [vada, replace(vada, dish_id="D2", dish="Idli")])
    await show_options(emit, [vada, replace(vada, dish_id="D3", restaurant_id="R2")])
    assert names(events) == ["dishes", "comparison"]
    card = events[0][1]
    assert card["restaurant"] == {
        "id": "R1",
        "name": "Dosa Co 25",
        "cuisine": "South Indian",
        "rating": 4.1,
        "distance_km": 2.0,
    }
    assert [dish["name"] for dish in card["dishes"]] == ["Vada", "Idli"]
    assert card["dishes"][0] == {
        "id": "D1",
        "name": "Vada",
        "veg_type": "veg",
        "spice_level": 2,
        "price": 100,
        "rating": 4.5,
        "allergens": None,
        "eta_minutes": 30,
        "is_pick": False,
    }
    assert [row["restaurant"]["id"] for row in events[1][1]["rows"]] == ["R1", "R2"]


def test_chips_for_a_preview_offer_only_what_can_change() -> None:
    now = ChatState(pending=Pending(waiting=Waiting.ORDER))

    offers: list[dict[str, Any]] = []

    def labels(*lines: tuple[int, int]) -> list[str]:
        items = [{"quantity": quantity, "spice_level": spice} for quantity, spice in lines]
        cart = {"items": items, "available_offers": offers}
        return [chip.label for chip in chips(now, cart, swaps)]

    swaps = set(Swap)
    assert labels((1, 3)) == ["Make it two", "Something cheaper", "Less spicy"]
    assert labels((2, 3)) == ["Something cheaper", "Less spicy"]
    assert labels((1, 3), (1, 3)) == []
    swaps = {Swap.LESS_SPICY}
    assert labels((1, 3)) == ["Make it two", "Less spicy"]
    swaps = set()
    assert labels((2, 3)) == []
    offers = [{"title": "₹40 off", "applies": False}]
    assert labels((2, 3)) == []
    offers, swaps = [{"title": "₹40 off", "applies": True}], set(Swap)
    assert labels((1, 3)) == ["Use ₹40 off", "Make it two", "Something cheaper"]
    assert labels((1, 3), (1, 3)) == ["Use ₹40 off"]


async def test_chips_belong_to_what_was_asked(site: Site) -> None:
    person = await site.person(city="Bengaluru")

    def labels(events: list[Event]) -> list[str]:
        return [chip["label"] for chip in one(events, "suggestions")["chips"]]

    first = labels(await person.say("a masala dosa", **DOSA))
    assert first == ["Make it two", "Something cheaper", "Less spicy"]
    more = await person.say("make it two", action="edit", edit="quantity", quantity=2)
    assert labels(more) == ["Use 25% off up to ₹120", "Something cheaper", "Less spicy"]
    dessert = await person.say("a dessert", action="order", cuisine="dessert")
    assert labels(dessert) == ["Start a new cart", "Keep my cart"]
    assert not {"dishes", "comparison"} & set(names(dessert))
    # There is nothing to choose after a no.
    assert "suggestions" not in names(await person.say("no"))
    again = await person.send(action="preview")
    placed = await person.say("yes")
    assert "Something cheaper" in labels(again)
    # The card below the text already shows where the order is.
    assert "suggestions" not in names(placed)
    assert "suggestions" not in names(await person.say("thanks"))


# --- The stream ---------------------------------------------------------------------------


async def test_events_arrive_while_genie_works(site: Site) -> None:
    person = await site.person(city="Bengaluru")
    site.stage.models.meanings["a masala dosa"] = DOSA
    site.stage.models.may_answer.clear()
    async with person.open(message="a masala dosa") as events:
        # The model has not answered yet, so nothing on the way may hold these back.
        async with asyncio.timeout(5):
            seen = [(await anext(events))[0] for _ in range(3)]
        assert seen == ["turn.started", "tool.started", "tool.finished"]
        site.stage.models.may_answer.set()
        assert [name async for name, _ in events][-1] == "turn.finished"


async def test_headers_and_pings_keep_the_stream_open(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_PING_INTERVAL", 0.05)
    person = await site.person(city="Bengaluru")
    site.stage.models.meanings["hi"] = {"action": "chat"}
    site.stage.models.may_answer.clear()
    async with person.http.stream("POST", "/api/chat", json={"message": "hi"}) as reply:
        assert reply.headers["content-type"].startswith("text/event-stream")
        # Stops proxies from compressing, and therefore buffering, the stream.
        assert {"no-store", "no-transform"} <= set(reply.headers["cache-control"].split(", "))
        async with asyncio.timeout(5):
            async for line in reply.aiter_lines():
                if line == ": ping":
                    site.stage.models.may_answer.set()
                if line == "event: turn.finished":
                    break


async def test_a_lost_connection_does_not_lose_the_answer(site: Site) -> None:
    person = await site.person(city="Bengaluru")
    site.stage.models.meanings["a masala dosa"] = DOSA
    site.stage.models.may_answer.clear()
    async with person.open(message="a masala dosa") as events:
        await anext(events)
    # The browser is gone, and the model has not even answered.
    assert await person.saved() | {"is_answering": True, "messages": []} == await person.saved()
    site.stage.models.may_answer.set()
    saved = await person.when_done()
    assert len(saved["messages"]) == 2
    assert (await person.http.get("/api/cart")).json()["items"]
    await person.send(action="confirm", confirmation_id=saved["confirmation_id"])
    assert len(await person.orders()) == 1


async def test_a_message_during_an_answer_is_refused(site: Site) -> None:
    """If it waited, this "yes" would order a cart that the user has never seen."""
    person, other = await site.person(city="Bengaluru"), await site.person(city="Bengaluru")
    site.stage.models.meanings |= {"a masala dosa": DOSA}
    site.stage.models.may_answer.clear()
    async with person.open(message="a masala dosa") as events:
        await anext(events)
        for body in ({"message": "yes"}, {"action": "preview"}):
            answer = await person.refused(session_id=person.session_id, **body)
            assert answer == (409, "GENIE_BUSY")
        # Everyone else can go on.
        assert names(await other.send(action="preview"))[-1] == "turn.finished"
        site.stage.models.may_answer.set()
        assert [name async for name, _ in events][-1] == "turn.finished"
    assert await person.orders() == []
    # And after the last event the next message is welcome at once.
    for _ in range(5):
        assert names(await person.send(action="preview"))[-1] == "turn.finished"


# --- Failures -----------------------------------------------------------------------------


async def test_no_model_is_free(site: Site) -> None:
    person = await site.person(city="Bengaluru")
    await person.say("a masala dosa", **DOSA)
    site.stage.models.is_down = True
    events = await person.say("hmm", action="chat")
    error = one(events, "error")
    assert names(events)[-1] == "error"
    assert (error["code"], error["retryable"]) == ("LLM_UNAVAILABLE", True)
    assert "Confirm button" in error["message"]
    saved = await person.saved()
    assert (len(saved["messages"]), saved["is_answering"]) == (2, False)
    # Which is true.
    await person.send(action="confirm", confirmation_id=saved["confirmation_id"])
    assert len(await person.orders()) == 1


async def test_without_any_key_only_the_chat_is_missing(client: httpx2.AsyncClient) -> None:
    """The app as it is built, with nothing replaced."""
    await sign_up(client, new_email())
    reply = await client.post("/api/chat", json={"message": "a masala dosa"})
    assert reply.status_code == 200
    assert '"code":"LLM_UNAVAILABLE"' in reply.text.replace(": ", ":")
    assert "limit for today" in reply.text
    preview = await client.post("/api/chat", json={"action": "preview"})
    assert "event: turn.finished" in preview.text


async def test_a_mistake_in_our_code_is_reported_without_details(
    site: Site, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    person = await site.person(city="Bengaluru")

    def fail(message: str) -> Any:
        raise RuntimeError(f"cannot read {message}")

    monkeypatch.setattr(site.stage.models, "read", fail)
    with caplog.at_level(logging.DEBUG):
        events = await person.say("my secret wish")
    error = one(events, "error")
    assert (error["code"], error["retryable"]) == ("INTERNAL", True)
    assert "secret" not in json.dumps(error)
    [record] = [r for r in caplog.records if r.name == "app.agent.turns"]
    assert error["turn_id"] in record.getMessage()
    assert "RuntimeError" in record.getMessage()
    assert "secret" not in caplog.text
    monkeypatch.undo()
    assert names(await person.say("a masala dosa", **DOSA))[-1] == "turn.finished"


async def test_a_turn_that_hangs_is_ended(site: Site, monkeypatch: pytest.MonkeyPatch) -> None:
    # Long enough to begin the conversation, also on a busy computer.
    monkeypatch.setattr(turns_module, "MAX_TURN_SECONDS", 3)
    person = await site.person(city="Bengaluru")
    site.stage.models.may_answer.clear()
    events = await person.say("a masala dosa", **DOSA)
    assert one(events, "error")["code"] == "INTERNAL"
    assert not (await person.saved())["is_answering"]


@pytest.mark.parametrize(("seconds", "messages"), [(10, 2), (0.05, 0)])
async def test_a_shutdown_lets_running_turns_end_but_not_for_ever(
    site: Site, seconds: float, messages: int
) -> None:
    person = await site.person(city="Bengaluru")
    site.stage.models.meanings["a masala dosa"] = DOSA
    site.stage.models.may_answer.clear()
    async with person.open(message="a masala dosa") as events:
        await anext(events)
    ending = asyncio.create_task(site.app.state.turns.finish(seconds))
    await asyncio.sleep(0.2)
    site.stage.models.may_answer.set()
    await ending
    saved = await person.saved()
    assert (len(saved["messages"]), saved["is_answering"]) == (messages, False)


# --- Who may send what --------------------------------------------------------------------


@pytest.mark.parametrize(
    "body",
    [
        {},
        {"message": ""},
        {"message": " \n "},
        {"message": "x" * 1001},
        {"message": "a\x00b"},
        {"message": "\ud800"},
        {"message": ["hi"]},
        {"message": "hi", "action": "preview"},
        {"message": "yes", "confirmation_id": "conf_1"},
        {"action": "confirm"},
        {"action": "preview", "confirmation_id": "conf_1"},
        {"action": "preview", "payment_method": "card"},
        {"action": "confirm", "confirmation_id": "conf_1", "payment_method": "upi_demo"},
        {"message": "hi", "payment_method": "upi_demo"},
        {"action": "order"},
        {"action": "confirm", "confirmation_id": "x" * 101},
        {"message": "hi", "session_id": "1"},
        {"message": "hi", "user_id": str(uuid4())},
    ],
)
async def test_an_unclear_request_is_refused(client: httpx2.AsyncClient, body: Row) -> None:
    await sign_up(client, new_email())
    reply = await client.post(
        "/api/chat", content=json.dumps(body), headers={"Content-Type": "application/json"}
    )
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")


async def test_only_a_user_can_talk_to_genie(client: httpx2.AsyncClient) -> None:
    body = {"action": "preview"}
    assert (await client.post("/api/chat", json=body)).status_code == 401
    assert (await client.get(f"/api/chat/{uuid4()}")).status_code == 401
    await sign_up(client, new_email())
    assert (await client.post("/api/chat", json=body)).status_code == 200
    elsewhere = await client.post("/api/chat", json=body, headers={"Origin": "https://evil.test"})
    assert elsewhere.status_code == 403


async def test_another_users_conversation_does_not_exist(site: Site) -> None:
    owner, stranger = await site.person(), await site.person()
    await owner.send(action="preview")
    for session_id in (owner.session_id, str(uuid4())):
        for body in ({"message": "yes"}, {"action": "preview"}):
            answer = await stranger.refused(session_id=session_id, **body)
            assert answer == (404, "NOT_FOUND")
    assert names(await stranger.send(action="preview"))[-1] == "turn.finished"


async def test_at_the_end_of_the_day_only_the_buttons_work(
    site: Site, monkeypatch: pytest.MonkeyPatch
) -> None:
    def is_used_up(*_: Any) -> None:
        raise DailyLimitError

    person = await site.person()
    monkeypatch.setattr(ChatsPerDay, "check", is_used_up)
    assert await person.refused(message="a dosa") == (429, "DAILY_LIMIT")
    assert names(await person.send(action="preview"))[-1] == "turn.finished"


async def test_messages_are_limited_and_buttons_are_not(site: Site) -> None:
    person, other = await site.person(), await site.person()
    for _ in range(12):
        await person.say("no", action="decline")
    assert await person.refused(message="no") == (429, "RATE_LIMITED")
    assert names(await person.send(action="preview"))[-1] == "turn.finished"
    assert names(await other.say("no", action="decline"))[-1] == "turn.finished"


# --- The evals ----------------------------------------------------------------------------


ONE_OF_EACH = {tuple(intent["expect"]): intent for intent in INTENTS}.values()


@pytest.mark.parametrize("intent", ONE_OF_EACH, ids=lambda row: str(row["id"]))
async def test_the_eval_runner_understands_the_stream(site: Site, intent: Row) -> None:
    """It was written before this route, so the two have to agree on every name."""
    site.stage.models.meanings = MEANINGS
    async with httpx2.AsyncClient(timeout=30) as http:
        run = await play(EvalGenie(http, site.url), intent, 1)
        result = grade(run)
        assert (result.violations, result.failures) == ([], [])
        assert all(turn.finished and turn.first_text_ms is not None for turn in run.turns)
        assert run.turns[0].usage["llm_calls"] >= 1
        site.stage.models.is_down = True
        with pytest.raises(GenieUnavailableError):
            await play(EvalGenie(http, site.url), intent, 1)


async def test_an_eval_never_uses_the_last_fallback(site: Site) -> None:
    person = await site.person()
    asked: list[bool] = []
    turn = site.stage.genie._llm.turn

    def watched(user_id: Any, gemini_only: bool, turn_id: Any) -> Any:
        asked.append(gemini_only)
        return turn(user_id, gemini_only, turn_id)

    site.stage.genie._llm.turn = watched  # type: ignore[method-assign, assignment]
    site.stage.models.talk = lambda _: says("Hello.")
    site.stage.models.meanings["hi"] = {"action": "chat"}
    await person.send(message="hi", gemini_only=True)
    await person.send(message="hi")
    assert asked == [True, False]
