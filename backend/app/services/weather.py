"""The weather in a city now, from Open-Meteo. It is only a nicety: whatever goes wrong there, the
answer here is None, and the home page is as it was without weather.
"""

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Annotated

import httpx2
from pydantic import BaseModel, Field

from app.domain.places import CITY_CENTRE, LOCALITIES
from app.domain.vocabulary import City
from app.domain.weather import Weather

logger = logging.getLogger(__name__)

# How long a visitor may wait for it, all in all.
PATIENCE = 2.0
# Most answers take a second, and some take three. Those come too late for this visitor, but not
# for the next one.
SLOWEST = 10.0
# For so long an answer is used again: at most 48 requests a day for each city.
FRESH = 30 * 60.0
# After two failures nobody waits again for a while. A whole day of failures is then at most 8,640
# requests for all six cities, and 10,000 are allowed.
PAUSE = 2 * 60.0


class _Current(BaseModel):
    temperature_2m: Annotated[float, Field(ge=-60, le=60)]
    weather_code: int


class _Reply(BaseModel):
    current: _Current


class WeatherService:
    def __init__(
        self, http: httpx2.AsyncClient, url: str, now: Callable[[], float] = time.monotonic
    ) -> None:
        self._http, self._url, self._now = http, url, now
        # For each city the last answer, and until when it counts.
        self._known: dict[City, tuple[Weather | None, float]] = {}
        # Visitors who come at the same time share one request.
        self._asking: dict[City, asyncio.Task[Weather | None]] = {}

    async def now_in(self, city: City) -> Weather | None:
        weather, until = self._known.get(city, (None, 0.0))
        if city in self._known and self._now() < until:
            return weather
        if city not in self._asking:
            self._asking[city] = asyncio.create_task(self._look(city))
        request = self._asking[city]
        # The request goes on if the visitor stops waiting for it.
        await asyncio.wait({request}, timeout=PATIENCE)
        return request.result() if request.done() else None

    async def _look(self, city: City) -> Weather | None:
        try:
            # The service sometimes answers 503, and a second later it is fine.
            weather = await self._ask(city) or await self._ask(city)
            self._known[city] = weather, self._now() + (FRESH if weather else PAUSE)
            return weather
        finally:
            del self._asking[city]

    async def _ask(self, city: City) -> Weather | None:
        # The centre of the city, and never where the user lives.
        centre = LOCALITIES[city][CITY_CENTRE]
        where = {"latitude": centre.lat, "longitude": centre.lng}
        try:
            async with asyncio.timeout(SLOWEST):
                response = await self._http.get(
                    self._url,
                    params=where | {"current": "temperature_2m,weather_code"},
                    timeout=SLOWEST,
                )
            if response.status_code != 200:
                logger.warning("No weather for %s: HTTP %d", city, response.status_code)
                return None
            current = _Reply.model_validate_json(response.content).current
        # A wrong answer is a ValueError.
        except (TimeoutError, httpx2.HTTPError, ValueError) as error:
            logger.warning("No weather for %s: %s", city, type(error).__name__)
            return None
        return Weather(current.temperature_2m, current.weather_code)
