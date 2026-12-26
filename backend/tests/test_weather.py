"""The weather on the home page. The service is played by the test, mostly badly."""

import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx2
import pytest

from app.config import Settings
from app.db.engine import Database
from app.domain.day_part import INDIA, DayPart
from app.domain.places import CITY_CENTRE, LOCALITIES
from app.domain.vocabulary import City
from app.domain.weather import Feel, Weather
from app.main import create_app
from app.services import home, weather
from app.services.home import SUGGESTIONS, WEATHER_DISHES, HomeView, get_home
from app.services.weather import FRESH, PAUSE, WeatherService
from tests.conftest import WEB_ORIGIN
from tests.test_accounts import new_email, sign_up
from tests.test_catalog import CENTRES, EATS, expected, user
from tests.test_home import plain

pytestmark = pytest.mark.anyio

URL = "https://weather.test/v1/forecast"


def reply(celsius: Any = 24.4, code: Any = 0) -> httpx2.Response:
    return httpx2.Response(
        200, json={"current": {"temperature_2m": celsius, "weather_code": code, "interval": 900}}
    )


class Sky:
    """The service, and a clock that the test moves."""

    def __init__(self, *answers: httpx2.Response | Exception) -> None:
        self.answers = list(answers)
        self.requests: list[httpx2.Request] = []
        self.time = 1000.0
        http = httpx2.AsyncClient(transport=httpx2.MockTransport(self.answer))
        self.service = WeatherService(http, URL, lambda: self.time)

    async def answer(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        # Others get a chance to ask as well.
        await asyncio.sleep(0)
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.mark.parametrize(
    ("celsius", "code", "text", "feel"),
    [
        (24.4, 0, "24°C and clear in Pune", None),
        (18.0, 3, "18°C and cloudy in Pune", Feel.COLD),
        (18.1, 45, "18°C and foggy in Pune", None),
        (32.9, 1, "33°C and clear in Pune", None),
        (33.0, 2, "33°C and cloudy in Pune", Feel.HOT),
        # Rain is the better reason, also on a cold or a hot day.
        (12.0, 61, "12°C and raining in Pune", Feel.RAINY),
        (35.0, 95, "35°C and stormy in Pune", Feel.RAINY),
        # Snow, or a code that does not exist: no word that could be wrong.
        (21.0, 71, "21°C in Pune", None),
        (-0.4, 1234, "0°C in Pune", Feel.COLD),
    ],
)
async def test_what_the_weather_means(
    celsius: float, code: int, text: str, feel: Feel | None
) -> None:
    now = Weather(celsius, code)
    assert (now.text("Pune"), now.feel) == (text, feel)


async def test_only_the_centre_of_the_city_is_sent() -> None:
    sky = Sky(reply(31, 80))
    assert await sky.service.now_in(City.MUMBAI) == Weather(31, 80)
    [request] = sky.requests
    centre = LOCALITIES[City.MUMBAI][CITY_CENTRE]
    assert dict(request.url.params) == {
        "latitude": str(centre.lat),
        "longitude": str(centre.lng),
        "current": "temperature_2m,weather_code",
    }
    assert request.content == b""
    assert not {"cookie", "authorization", "referer"} & set(request.headers)


BROKEN: dict[str, httpx2.Response | Exception] = {
    "refused": httpx2.Response(429, json={"error": True, "reason": "Too many requests"}),
    "down": httpx2.Response(503, text="<html>Service unavailable</html>"),
    # An old answer that a broken service still sends is not believed.
    "down, with weather": httpx2.Response(500, content=reply(40.0, 0).content),
    "error with 200": httpx2.Response(200, json={"error": True, "reason": "no"}),
    "not json": httpx2.Response(200, text="<html>Hello</html>"),
    "nothing": httpx2.Response(200, text=""),
    "null": reply(None, None),
    "nonsense": reply(9999, 0),
    "moved": httpx2.Response(302, headers={"Location": "https://elsewhere.test"}),
    "no connection": httpx2.ConnectError("no route"),
    "timeout": httpx2.ReadTimeout("slow"),
}


@pytest.mark.parametrize("problem", BROKEN)
async def test_no_failure_reaches_the_visitor(problem: str) -> None:
    sky = Sky(BROKEN[problem], BROKEN[problem], reply())
    assert await sky.service.now_in(City.PUNE) is None
    # Nobody waits again right away, and after a while it is tried again.
    sky.time += PAUSE - 1
    assert await sky.service.now_in(City.PUNE) is None
    assert len(sky.requests) == 2
    sky.time += 1
    assert await sky.service.now_in(City.PUNE) == Weather(24.4, 0)


async def test_an_answer_is_used_for_half_an_hour_in_its_city() -> None:
    sky = Sky(reply(10), reply(20), reply(30))
    assert await sky.service.now_in(City.DELHI) == Weather(10, 0)
    assert await sky.service.now_in(City.CHENNAI) == Weather(20, 0)
    sky.time += FRESH - 1
    assert await sky.service.now_in(City.DELHI) == Weather(10, 0)
    assert len(sky.requests) == 2
    sky.time += 1
    assert await sky.service.now_in(City.DELHI) == Weather(30, 0)


async def test_an_old_answer_is_not_shown_when_the_service_fails_later() -> None:
    sky = Sky(reply(10), BROKEN["down"])
    await sky.service.now_in(City.DELHI)
    sky.time += FRESH
    assert await sky.service.now_in(City.DELHI) is None


async def test_visitors_at_the_same_time_share_one_request() -> None:
    sky = Sky(reply())
    found = await asyncio.gather(*[sky.service.now_in(City.PUNE) for _ in range(20)])
    assert found == [Weather(24.4, 0)] * 20
    assert len(sky.requests) == 1


async def test_a_service_that_never_answers_costs_a_moment(monkeypatch: pytest.MonkeyPatch) -> None:
    assert weather.PATIENCE == 2
    monkeypatch.setattr(weather, "PATIENCE", 0.05)

    async def never(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(30)
        return reply()

    service = WeatherService(httpx2.AsyncClient(transport=httpx2.MockTransport(never)), URL)
    async with asyncio.timeout(1):
        # Everybody who came at the same time leaves together, not one after the other.
        assert await asyncio.gather(*[service.now_in(City.PUNE) for _ in range(30)]) == [None] * 30


@pytest.mark.parametrize("problem", BROKEN)
async def test_one_failure_is_not_noticed(problem: str) -> None:
    """Seen on 26 Dec: the service answered 503 for Mumbai, and a second later 200."""
    sky = Sky(BROKEN[problem], reply())
    assert await sky.service.now_in(City.MUMBAI) == Weather(24.4, 0)


def test_a_bad_day_stays_within_the_free_limit() -> None:
    assert 2 * (24 * 60 * 60 / PAUSE) * len(City) < 10_000


async def test_a_slow_answer_is_there_for_the_next_visitor(monkeypatch: pytest.MonkeyPatch) -> None:
    """Seen live: 1 of 20 answers took more than two seconds, and then the home page had no
    weather for five minutes."""
    monkeypatch.setattr(weather, "PATIENCE", 0.05)
    may_answer, asked = asyncio.Event(), 0

    async def slow(_: httpx2.Request) -> httpx2.Response:
        nonlocal asked
        asked += 1
        await may_answer.wait()
        return reply()

    service = WeatherService(httpx2.AsyncClient(transport=httpx2.MockTransport(slow)), URL)
    assert await service.now_in(City.PUNE) is None
    assert await service.now_in(City.PUNE) is None
    may_answer.set()
    assert await service.now_in(City.PUNE) == Weather(24.4, 0)
    assert asked == 1


async def test_a_visitor_who_leaves_does_not_stop_the_request_of_the_others() -> None:
    may_answer = asyncio.Event()

    async def slow(_: httpx2.Request) -> httpx2.Response:
        await may_answer.wait()
        return reply()

    service = WeatherService(httpx2.AsyncClient(transport=httpx2.MockTransport(slow)), URL)
    leaves, stays = (asyncio.create_task(service.now_in(City.PUNE)) for _ in range(2))
    await asyncio.sleep(0)
    leaves.cancel()
    await asyncio.sleep(0)
    may_answer.set()
    assert await stays == Weather(24.4, 0)


async def test_even_the_slow_request_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    assert weather.SLOWEST == 10
    monkeypatch.setattr(weather, "SLOWEST", 0.05)

    async def never(_: httpx2.Request) -> httpx2.Response:
        await asyncio.sleep(30)
        return reply()

    service = WeatherService(httpx2.AsyncClient(transport=httpx2.MockTransport(never)), URL)
    async with asyncio.timeout(1):
        assert await service.now_in(City.PUNE) is None


async def test_the_log_says_what_the_service_answered(caplog: pytest.LogCaptureFixture) -> None:
    assert await Sky(httpx2.Response(429)).service.now_in(City.PUNE) is None
    assert "No weather for Pune: HTTP 429" in caplog.text


async def at(
    database: Database,
    monkeypatch: pytest.MonkeyPatch,
    hour: int,
    sky: Sky,
    **who: Any,
) -> HomeView:
    now = datetime(2026, 12, 25, hour, tzinfo=INDIA).astimezone(UTC)
    monkeypatch.setattr(home, "utc_now", lambda: now)
    return await get_home(database, await user(database, **who), sky.service)


@pytest.mark.parametrize("city", CENTRES)
@pytest.mark.parametrize("diet", EATS)
async def test_the_dish_for_the_weather_can_be_had(
    database: Database, monkeypatch: pytest.MonkeyPatch, city: str, diet: str
) -> None:
    profile = {"city": city, "diet": diet, "allergens": ["peanut"]}
    for celsius, code, feel in ((20, 63, "rainy"), (9, 0, "cold"), (38, 0, "hot")):
        for part, hour in zip(DayPart, (8, 12, 17, 20, 1), strict=True):
            view = await at(database, monkeypatch, hour, Sky(reply(celsius, code)), **profile)
            assert view.weather is not None
            assert view.weather.text.endswith(f" in {city}")
            dish = WEATHER_DISHES[Feel(feel)][part]
            assert view.suggestion is not None
            if expected(profile, {"query": dish}):
                assert view.suggestion.message == dish
                assert view.suggestion.label.startswith(f"{dish} for a {feel} ")
            else:
                ideas = [label for label, f in SUGGESTIONS[part] if expected(profile, plain(f))]
                assert view.suggestion.label == ideas[0]


@pytest.mark.parametrize("problem", [*BROKEN, None])
async def test_home_without_the_weather_is_complete(
    database: Database, monkeypatch: pytest.MonkeyPatch, problem: str | None
) -> None:
    """The step is done when this holds: Home works when the weather service is down."""
    who = {"city": "Pune", "diet": "veg"}
    user_id = await user(database, **who)
    now = datetime(2026, 12, 25, 8, tzinfo=INDIA).astimezone(UTC)
    monkeypatch.setattr(home, "utc_now", lambda: now)
    service = Sky(BROKEN[problem]).service if problem else None
    view = await get_home(database, user_id, service)
    assert view.weather is None
    assert view.suggestion and view.suggestion.label == "Idli sambar for breakfast"
    with_weather = await get_home(database, user_id, Sky(reply(24)).service)
    assert with_weather.weather
    # Ordinary weather is shown, and changes nothing else.
    assert with_weather.model_copy(update={"weather": None}) == view


async def test_the_route_shows_the_weather_and_its_source(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"weather_url": URL}))
    sky = Sky(reply(15, 45))
    app.state.weather = sky.service
    transport = httpx2.ASGITransport(app=app)
    headers = {"Origin": WEB_ORIGIN}
    async with httpx2.AsyncClient(
        transport=transport, base_url=WEB_ORIGIN, headers=headers
    ) as client:
        await sign_up(client, new_email())
        shown = json.loads((await client.get("/api/home")).content)["weather"]
    await app.state.database.close()
    assert shown["text"].startswith("15°C and foggy in ")
    assert shown["source"] == "Weather data by Open-Meteo.com"
    assert shown["source_url"] == "https://open-meteo.com/"


async def test_the_real_address_is_the_default_and_can_be_left_out(settings: Settings) -> None:
    assert Settings(_env_file=None).weather_url == "https://api.open-meteo.com/v1/forecast"
    assert create_app(settings).state.weather is None
    assert create_app(settings.model_copy(update={"weather_url": URL})).state.weather is not None
