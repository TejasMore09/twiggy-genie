"""What the home page offers next to the chat. Every idea is searched for first, so none of them
leads to an empty page for this user. No language model is involved."""

from uuid import UUID

from pydantic import BaseModel

from app.db.engine import Database
from app.domain.day_part import DayPart, day_part
from app.domain.vocabulary import City, Diet
from app.domain.weather import Feel
from app.services.again import find_usual
from app.services.catalog import (
    BrowseInput,
    Listing,
    RestaurantView,
    find_named,
    load_city,
    restaurant_fields,
    within_limits,
)
from app.services.clock import utc_now
from app.services.orders import OrderView, arrived_orders
from app.services.profiles import eating_rules
from app.services.weather import WeatherService

MAX_OFFERS = 6
MAX_AGAIN = 3

type FilterValues = dict[str, bool | int | float | str]


class Chip(BaseModel):
    """A search in Explore, with the names that `GET /api/restaurants` uses."""

    label: str
    filters: FilterValues


class Suggestion(BaseModel):
    """A message to Genie."""

    label: str
    message: str


class CuisineView(Chip):
    """A cuisine, or a dish that many people look for by its name."""

    restaurant_count: int


class WeatherView(BaseModel):
    """The licence asks for a link to the source next to the weather."""

    text: str
    source: str = "Weather data by Open-Meteo.com"
    source_url: str = "https://open-meteo.com/"


class HomeView(BaseModel):
    day_part: DayPart
    greeting: str
    # None if the weather service does not answer. Everything else works without it.
    weather: WeatherView | None
    suggestion: Suggestion | None
    # What the user often orders, if it can be ordered now.
    usual: Suggestion | None
    # The last order, if it has arrived and has no rating yet.
    to_rate: OrderView | None
    # Old orders of which at least one dish can be ordered now. Each selection comes once.
    order_again: list[OrderView]
    chips: list[Chip]
    cuisines: list[CuisineView]
    # The best rated open places with an offer, where the user can eat something.
    offers: list[RestaurantView]


GREETINGS = {
    DayPart.MORNING: "Good morning.",
    DayPart.LUNCH: "Good afternoon.",
    DayPart.SNACK: "Good afternoon.",
    DayPart.DINNER: "Good evening.",
    DayPart.LATE_NIGHT: "Still awake?",
}

CHIPS: list[tuple[str, FilterValues]] = [
    ("Under ₹299", {"max_price": 299}),
    ("25 min or less", {"max_eta_minutes": 25}),
    ("Rated 4.5 or higher", {"min_rating": 4.5}),
    ("Veg dishes", {"veg_only": True}),
    ("Jain", {"jain_only": True}),
    ("Low spice", {"max_spice": 1}),
    ("With an offer", {"has_offer": True}),
]
# For these diets the chip would change nothing.
ALWAYS_VEG = {Diet.VEG, Diet.JAIN}

SHORTCUTS = ["Dosa", "Thali", "Noodles"]

# For each part of the day: what the button says, and the search that shows it can be had. The
# first one that finds something is taken. The last one is for a city or a diet without the others.
SUGGESTIONS: dict[DayPart, list[tuple[str, FilterValues]]] = {
    DayPart.MORNING: [
        ("Idli sambar for breakfast", {"query": "idli sambar"}),
        ("Aloo paratha for breakfast", {"query": "aloo paratha"}),
        ("Something mild for breakfast", {"max_spice": 1}),
    ],
    DayPart.LUNCH: [
        ("A veg thali for lunch", {"query": "veg thali"}),
        ("Dal makhani for lunch", {"query": "dal makhani"}),
        ("Something light for lunch", {"max_spice": 2}),
    ],
    DayPart.SNACK: [
        ("Pav bhaji as a snack", {"query": "pav bhaji"}),
        ("Medu vada as a snack", {"query": "medu vada"}),
        ("A snack in 30 minutes", {"max_eta_minutes": 30}),
    ],
    DayPart.DINNER: [
        ("Veg biryani for dinner", {"query": "veg biryani"}),
        ("Paneer butter masala for dinner", {"query": "paneer butter masala"}),
        ("A dinner under ₹400", {"max_price": 400}),
    ],
    DayPart.LATE_NIGHT: [
        ("Gulab jamun before bed", {"query": "gulab jamun"}),
        ("Fruit custard before bed", {"query": "fruit custard"}),
        ("Something quick, in 30 minutes", {"max_eta_minutes": 30}),
    ],
}

# One dish for each kind of weather and part of the day. It comes before the ideas above if it can
# be had, and in ordinary weather there is none.
WEATHER_DISHES: dict[Feel, dict[DayPart, str]] = {
    Feel.RAINY: {
        DayPart.MORNING: "Medu vada",
        DayPart.LUNCH: "Dal makhani",
        DayPart.SNACK: "Vada pav",
        DayPart.DINNER: "Veg hakka noodles",
        DayPart.LATE_NIGHT: "Gulab jamun",
    },
    Feel.COLD: {
        DayPart.MORNING: "Aloo paratha",
        DayPart.LUNCH: "Chole bhature",
        DayPart.SNACK: "Pav bhaji",
        DayPart.DINNER: "Dal makhani",
        DayPart.LATE_NIGHT: "Gulab jamun",
    },
    Feel.HOT: {
        DayPart.MORNING: "Idli sambar",
        DayPart.LUNCH: "Sprouts chaat",
        DayPart.SNACK: "Bhel puri",
        DayPart.DINNER: "Quinoa salad",
        DayPart.LATE_NIGHT: "Fruit custard",
    },
}
TIMES = {
    DayPart.MORNING: "morning",
    DayPart.LUNCH: "day",
    DayPart.SNACK: "evening",
    DayPart.DINNER: "evening",
    DayPart.LATE_NIGHT: "night",
}


def _count(listings: list[Listing], filters: FilterValues) -> int:
    """How many restaurants this search would show. `listings` can all be ordered now."""
    data = BrowseInput.model_validate(filters)
    named, _ = find_named(listings, data)
    return len({listing.restaurant.id for listing in named if within_limits(listing, data)})


def _suggest(listings: list[Listing], part: DayPart, feel: Feel | None) -> Suggestion | None:
    if feel:
        dish = WEATHER_DISHES[feel][part]
        if _count(listings, {"query": dish}):
            # Genie only needs the dish.
            return Suggestion(label=f"{dish} for a {feel} {TIMES[part]}", message=dish)
    ideas = (label for label, filters in SUGGESTIONS[part] if _count(listings, filters))
    label = next(ideas, None)
    return Suggestion(label=label, message=label) if label else None


def _again(orders: list[OrderView], orderable: set[str]) -> list[OrderView]:
    found: dict[frozenset[tuple[str, int]], OrderView] = {}
    for order in orders:
        if any(line.dish_id in orderable for line in order.items):
            same = frozenset((line.dish_id, line.quantity) for line in order.items)
            found.setdefault(same, order)
    return list(found.values())[:MAX_AGAIN]


async def get_home(
    database: Database, user_id: UUID, weather: WeatherService | None = None
) -> HomeView:
    menu = await load_city(database, user_id)
    rules = eating_rules(menu.profile)
    listings = [
        listing
        for listing in menu.listings(rules)
        if not listing.not_allowed and not listing.not_available
    ]
    part = day_part(utc_now())
    city = City(menu.profile.city)
    outside = await weather.now_in(city) if weather else None
    chips = [
        Chip(label=label, filters=filters)
        for label, filters in CHIPS
        if _count(listings, filters)
        and not ("veg_only" in filters and rules.diet in ALWAYS_VEG)
        and not ("jain_only" in filters and rules.diet is Diet.JAIN)
    ]
    names = sorted({listing.restaurant.cuisine for listing in listings})
    searches: list[tuple[str, FilterValues]] = [(name, {"cuisine": name}) for name in names]
    searches += [(name, {"query": name}) for name in SHORTCUTS]
    cuisines = [
        CuisineView(label=label, filters=filters, restaurant_count=count)
        for label, filters in searches
        if (count := _count(listings, filters))
    ]
    with_offer = {
        listing.restaurant.id: listing.restaurant
        for listing in listings
        if listing.restaurant.offer
    }
    usual = await find_usual(database, user_id)
    arrived = await arrived_orders(database, user_id)
    best = sorted(with_offer.values(), key=lambda place: (-place.rating, place.id))[:MAX_OFFERS]
    return HomeView(
        day_part=part,
        greeting=GREETINGS[part],
        weather=WeatherView(text=outside.text(city)) if outside else None,
        suggestion=_suggest(listings, part, outside.feel if outside else None),
        usual=Suggestion(label=f"Your usual from {usual.restaurant}", message="My usual")
        if usual
        else None,
        to_rate=arrived[0] if arrived and arrived[0].rating is None else None,
        order_again=_again(arrived, {listing.dish.id for listing in listings}),
        chips=chips,
        cuisines=cuisines,
        offers=[RestaurantView(**restaurant_fields(place, menu.profile)) for place in best],
    )
