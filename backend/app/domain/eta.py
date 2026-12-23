"""How long an order takes: the slowest dish plus the ride."""

import math
from collections.abc import Iterable

from app.domain.places import Place

EARTH_RADIUS_KM = 6371.0
# A rough speed for a delivery scooter in city traffic.
RIDER_KM_PER_HOUR = 25.0


def distance_km(a: Place, b: Place) -> float:
    """Straight-line distance over the earth's surface (the haversine formula)."""
    lat_a, lat_b = math.radians(a.lat), math.radians(b.lat)
    half_lat = (lat_b - lat_a) / 2
    half_lng = math.radians(b.lng - a.lng) / 2
    h = math.sin(half_lat) ** 2 + math.cos(lat_a) * math.cos(lat_b) * math.sin(half_lng) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(h))


def travel_minutes(restaurant: Place, address: Place) -> int:
    return math.ceil(distance_km(restaurant, address) / RIDER_KM_PER_HOUR * 60)


def eta_minutes(prep_minutes: Iterable[int], travel: int) -> int:
    """The kitchen cooks everything at once, so only the slowest dish counts."""
    return max(prep_minutes) + travel
