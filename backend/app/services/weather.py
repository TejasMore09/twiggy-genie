"""The weather in a city now, from Open-Meteo. It is only a nicety: whatever goes wrong there, the
answer here is None, and the home page is as it was without weather.
"""

import asyncio
import logging
import time
from collections import defaultdict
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
# For so long an answer is used again: at most 48 requests a day for each city.
FRESH = 30 * 60.0
# After a failure nobody waits again for a while.
PAUSE = 5 * 60.0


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
        self._asking: defaultdict[City, asyncio.Lock] = defaultdict(asyncio.Lock)

    async def now_in(self, city: City) -> Weather | None:
        async with self._asking[city]:
            weather, until = self._known.get(city, (None, 0.0))
            if city not in self._known or self._now() >= until:
                weather = await self._ask(city)
                self._known[city] = weather, self._now() + (FRESH if weather else PAUSE)
            return weather

    async def _ask(self, city: City) -> Weather | None:
        # The centre of the city, and never where the user lives.
        centre = LOCALITIES[city][CITY_CENTRE]
        where = {"latitude": centre.lat, "longitude": centre.lng}
        try:
            async with asyncio.timeout(PATIENCE):
                response = await self._http.get(
                    self._url, params=where | {"current": "temperature_2m,weather_code"}
                )
            response.raise_for_status()
            current = _Reply.model_validate_json(response.content).current
        # A wrong answer is a ValueError.
        except (TimeoutError, httpx2.HTTPError, ValueError) as error:
            logger.warning("No weather for %s: %s", city, type(error).__name__)
            return None
        return Weather(current.temperature_2m, current.weather_code)
