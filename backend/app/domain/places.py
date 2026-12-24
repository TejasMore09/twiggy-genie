"""The delivery areas a user can choose. A fixed list, so no geocoding service is needed."""

from dataclasses import dataclass

from app.domain.vocabulary import City

CITY_CENTRE = "City centre"


@dataclass(frozen=True)
class Place:
    lat: float
    lng: float


LOCALITIES: dict[City, dict[str, Place]] = {
    City.BENGALURU: {
        CITY_CENTRE: Place(12.9716, 77.5946),
        "Indiranagar": Place(12.9784, 77.6408),
        "Jayanagar": Place(12.9250, 77.5938),
        "Koramangala": Place(12.9352, 77.6245),
        "Malleshwaram": Place(13.0031, 77.5643),
    },
    City.CHENNAI: {
        CITY_CENTRE: Place(13.0827, 80.2707),
        "Adyar": Place(13.0012, 80.2565),
        "Anna Nagar": Place(13.0850, 80.2101),
        "Mylapore": Place(13.0368, 80.2676),
        "T. Nagar": Place(13.0418, 80.2341),
    },
    City.DELHI: {
        CITY_CENTRE: Place(28.6139, 77.2090),
        "Connaught Place": Place(28.6315, 77.2167),
        "Hauz Khas": Place(28.5494, 77.2001),
        "Karol Bagh": Place(28.6519, 77.1909),
        "Lajpat Nagar": Place(28.5677, 77.2433),
    },
    City.HYDERABAD: {
        CITY_CENTRE: Place(17.3850, 78.4867),
        "Banjara Hills": Place(17.4156, 78.4347),
        "Begumpet": Place(17.4447, 78.4664),
        "Charminar": Place(17.3616, 78.4747),
        "Secunderabad": Place(17.4399, 78.4983),
    },
    City.MUMBAI: {
        CITY_CENTRE: Place(19.0760, 72.8777),
        "Andheri": Place(19.1136, 72.8697),
        "Bandra": Place(19.0596, 72.8295),
        "Chembur": Place(19.0522, 72.9005),
        "Dadar": Place(19.0178, 72.8478),
        "Ghatkopar": Place(19.0860, 72.9082),
        "Goregaon": Place(19.1663, 72.8526),
        "Juhu": Place(19.1075, 72.8263),
        "Malad": Place(19.1874, 72.8484),
        "Mulund": Place(19.1726, 72.9425),
        "Powai": Place(19.1176, 72.9060),
    },
    City.PUNE: {
        CITY_CENTRE: Place(18.5204, 73.8567),
        "Koregaon Park": Place(18.5362, 73.8940),
        "Kothrud": Place(18.5074, 73.8077),
        "Shivajinagar": Place(18.5308, 73.8475),
        "Viman Nagar": Place(18.5679, 73.9143),
    },
}


def find_place(city: City, locality: str) -> Place:
    place = LOCALITIES[city].get(locality)
    if place is None:
        raise ValueError(f"Unknown locality in {city}. Use one of: {', '.join(LOCALITIES[city])}")
    return place
