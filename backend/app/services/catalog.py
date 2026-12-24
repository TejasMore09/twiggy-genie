"""Restaurant search and menus, checked against the user's own food rules.

A city has about 20 restaurants and 500 dishes, so both are loaded and filtered here. That
keeps a single version of every rule: the functions in `domain`, not a second copy in SQL.
"""

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import get_close_matches
from enum import StrEnum
from typing import Annotated, Any, Self
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.db.engine import Database
from app.db.models import Dish, Profile, Restaurant
from app.domain.eta import distance_km, eta_minutes, travel_minutes
from app.domain.guardrails import EatingRules, blocks, main_reasons, unverified_message
from app.domain.menu_search import base_name, correct_spelling, same_name, words
from app.domain.places import Place
from app.domain.vocabulary import City, Diet, VegType
from app.services.errors import RestaurantNotFoundError
from app.services.profiles import AllergenWord, CityWord, Rupees, eating_rules, load_profile

MAX_DISHES_PER_RESTAURANT = 3
SIMILAR_NAME = 0.5
SpiceLevel = Annotated[int, Field(ge=0, le=5)]
QueryText = Annotated[
    str,
    Field(
        max_length=100,
        description="Words from a dish name or cuisine, such as 'masala dosa', or a "
        "restaurant's full name. Use the other fields for price, spice, time and diet.",
    ),
]


class SortBy(StrEnum):
    RELEVANCE = "relevance"
    RATING = "rating"
    PRICE = "price"
    ETA = "eta"


class BrowseSort(StrEnum):
    RELEVANCE = "relevance"
    RATING = "rating"
    PRICE = "price"
    ETA = "eta"
    DISTANCE = "distance"


class Filters(BaseModel):
    # A misspelled filter must be an error. Ignoring it would return unfiltered results.
    model_config = ConfigDict(extra="forbid")

    query: QueryText | None = None
    cuisine: Annotated[str, Field(max_length=60)] | None = None
    city: Annotated[CityWord | None, Field(description="Leave out to use the user's own city.")] = (
        None
    )
    veg_only: bool = False
    max_price: Annotated[Rupees | None, Field(description="Per dish, in rupees.")] = None
    min_rating: Annotated[float | None, Field(ge=0, le=5, description="Of the restaurant.")] = None
    max_eta_minutes: Annotated[int | None, Field(gt=0, le=600)] = None
    min_spice: Annotated[SpiceLevel | None, Field(description="3 or more is spicy.")] = None
    max_spice: SpiceLevel | None = None
    exclude_allergens: Annotated[
        list[AllergenWord],
        Field(
            max_length=20,
            description="Avoided in addition to the allergens in the user's profile.",
        ),
    ] = []
    include_closed: bool = False

    @model_validator(mode="after")
    def check_spice(self) -> Self:
        low, high = self.min_spice, self.max_spice
        if low is not None and high is not None and low > high:
            raise ValueError("min_spice must not be above max_spice")
        return self


class SearchInput(Filters):
    """For assistants, which should get a short answer."""

    sort: SortBy = SortBy.RELEVANCE
    limit: Annotated[int, Field(ge=1, le=10)] = 5


class BrowseInput(Filters):
    """For the web app. A city has about 20 restaurants, so one answer holds them all."""

    jain_only: bool = False
    max_distance_km: Annotated[float | None, Field(gt=0, le=100)] = None
    sort: BrowseSort = BrowseSort.RELEVANCE
    limit: Annotated[int, Field(ge=1, le=30)] = 30


class Notice(BaseModel):
    """Something the user should know. The text is ours, never the restaurant's."""

    code: str
    message: str


class DishView(BaseModel):
    id: str
    name: str
    veg_type: VegType
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    # None if the restaurant is in another city.
    eta_minutes: int | None
    orderable: bool
    blocked_reasons: list[Notice]


class RestaurantView(BaseModel):
    id: str
    name: str
    city: City
    cuisine: str
    summary: str
    rating: float
    is_open: bool
    open_hours: str
    # Both are None if the restaurant is in another city.
    distance_km: float | None
    travel_minutes: int | None


class FoundRestaurant(RestaurantView):
    # The quickest matching dish.
    eta_minutes: int | None
    matching_dish_count: int
    matching_dishes: list[DishView]


class Constraints(BaseModel):
    """The saved rules that were applied, so an assistant can explain the results."""

    diet: Diet
    allergens: list[str]
    unverified_allergens: list[str]
    budget: int | None
    city: City


class BlockedMatches(BaseModel):
    """Dishes that match the words but are not allowed for this user."""

    count: int
    examples: list[str]
    reasons: list[str]


class SearchResult(BaseModel):
    restaurants: list[FoundRestaurant]
    # More than the list holds if the limit cut it off.
    total_restaurants: int
    constraints_applied: Constraints
    warnings: list[Notice]
    no_match_reason: str | None = None
    # Only if nothing matched, or if the list was cut off: what to search for next.
    available_cuisines: list[str] | None = None
    blocked_matches: BlockedMatches | None = None


class RestaurantMatch(BaseModel):
    # None if no restaurant in the user's city has exactly this name.
    restaurant: RestaurantView | None
    # Names that look similar. Only for asking which one the user means.
    closest: list[str]


class MenuResult(BaseModel):
    restaurant: RestaurantView
    dishes: list[DishView]
    constraints_applied: Constraints
    warnings: list[Notice]


@dataclass(frozen=True)
class Offer:
    """One dish at one restaurant, as this user sees it."""

    restaurant: Restaurant
    dish: Dish
    eta: int | None
    # As shown to the user. None if the restaurant is in another city.
    distance_km: float | None
    # From the user's diet and allergens.
    not_allowed: list[Notice]
    # From the restaurant: closed, or in another city.
    not_available: list[Notice]

    @property
    def price(self) -> int:
        return self.dish.price_paise // 100

    def view(self) -> DishView:
        reasons = self.not_allowed + self.not_available
        return DishView(
            id=self.dish.id,
            name=self.dish.name,
            veg_type=VegType(self.dish.veg_type),
            jain_friendly=self.dish.jain_friendly,
            spice_level=self.dish.spice_level,
            allergens=self.dish.allergens,
            price=self.price,
            prep_minutes=self.dish.prep_minutes,
            rating=float(self.dish.rating),
            eta_minutes=self.eta,
            orderable=not reasons,
            blocked_reasons=reasons,
        )


def travel_to(restaurant: Restaurant, profile: Profile) -> int | None:
    """None if the restaurant does not deliver to the user's city."""
    if restaurant.city != profile.city:
        return None
    return travel_minutes(Place(restaurant.lat, restaurant.lng), Place(profile.lat, profile.lng))


def distance_to(restaurant: Restaurant, address: Place) -> float:
    """In a straight line, as shown to the user."""
    return round(distance_km(Place(restaurant.lat, restaurant.lng), address), 1)


def _distance(restaurant: Restaurant, profile: Profile) -> float | None:
    if restaurant.city != profile.city:
        return None
    return distance_to(restaurant, Place(profile.lat, profile.lng))


def restaurant_problems(restaurant: Restaurant, profile: Profile) -> list[Notice]:
    problems = []
    if not restaurant.is_open:
        problems.append(Notice(code="RESTAURANT_CLOSED", message="The restaurant is closed."))
    if restaurant.city != profile.city:
        message = f"This is in {restaurant.city}, but the user's address is in {profile.city}."
        problems.append(Notice(code="OUT_OF_DELIVERY_AREA", message=message))
    return problems


def unverified_warnings(rules: EatingRules) -> list[Notice]:
    message = unverified_message(rules)
    return [Notice(code="UNVERIFIED_ALLERGEN", message=message)] if message else []


def food_problems(dish: Dish, rules: EatingRules) -> list[Notice]:
    return [Notice(code=block.code, message=block.message) for block in blocks(dish, rules)]


def _offers(
    restaurant: Restaurant, dishes: Iterable[Dish], profile: Profile, rules: EatingRules
) -> list[Offer]:
    travel = travel_to(restaurant, profile)
    distance = _distance(restaurant, profile)
    not_available = restaurant_problems(restaurant, profile)
    return [
        Offer(
            restaurant,
            dish,
            None if travel is None else eta_minutes([dish.prep_minutes], travel),
            distance,
            food_problems(dish, rules),
            not_available,
        )
        for dish in dishes
    ]


def restaurant_fields(restaurant: Restaurant, profile: Profile) -> dict[str, Any]:
    return {
        "id": restaurant.id,
        "name": restaurant.name,
        "city": restaurant.city,
        "cuisine": restaurant.cuisine,
        # Built from our own fields. The restaurant's description is untrusted.
        "summary": f"{restaurant.cuisine} restaurant in {restaurant.city}",
        "rating": float(restaurant.rating),
        "is_open": restaurant.is_open,
        "open_hours": restaurant.open_hours,
        "distance_km": _distance(restaurant, profile),
        "travel_minutes": travel_to(restaurant, profile),
    }


def _constraints(profile: Profile, rules: EatingRules, city: City) -> Constraints:
    return Constraints(
        diet=rules.diet,
        allergens=sorted(rules.allergens),
        unverified_allergens=sorted(rules.unverified_allergens),
        budget=profile.budget_paise // 100 if profile.budget_paise else None,
        city=city,
    )


def _find_words(offers: list[Offer], query: str) -> tuple[list[Offer], frozenset[str]]:
    """The offers that contain every word, and the words after spelling correction."""
    if named := [offer for offer in offers if same_name(query, offer.restaurant.name)]:
        return named, frozenset()
    menu_words = {
        offer.dish.id: words(offer.dish.name) | words(offer.restaurant.cuisine) for offer in offers
    }
    wanted = correct_spelling(words(query), frozenset().union(*menu_words.values()))
    return [offer for offer in offers if wanted <= menu_words[offer.dish.id]], wanted


def within_limits(offer: Offer, data: Filters) -> bool:
    dish = offer.dish
    return (
        (not data.veg_only or dish.veg_type == VegType.VEG)
        and (data.max_price is None or offer.price <= data.max_price)
        and (data.min_rating is None or float(offer.restaurant.rating) >= data.min_rating)
        and (
            data.max_eta_minutes is None
            or (offer.eta is not None and offer.eta <= data.max_eta_minutes)
        )
        and (data.min_spice is None or dish.spice_level >= data.min_spice)
        and (data.max_spice is None or dish.spice_level <= data.max_spice)
        and (not isinstance(data, BrowseInput) or _within_browse_limits(offer, data))
    )


def _within_browse_limits(offer: Offer, data: BrowseInput) -> bool:
    return (not data.jain_only or offer.dish.jain_friendly) and (
        data.max_distance_km is None
        or (offer.distance_km is not None and offer.distance_km <= data.max_distance_km)
    )


def _blocked_matches(blocked: list[Offer]) -> BlockedMatches | None:
    if not blocked:
        return None
    names = Counter(base_name(offer.dish.name) for offer in blocked)
    return BlockedMatches(
        count=len(blocked),
        examples=[name for name, _ in names.most_common(3)],
        reasons=main_reasons([n.message for n in offer.not_allowed] for offer in blocked)[:3],
    )


type SortKey = tuple[Any, ...]


class _Ranking:
    def __init__(
        self, sort: SortBy | BrowseSort, wanted: frozenset[str], budget_paise: int | None
    ) -> None:
        self.sort = sort
        self.wanted = wanted
        self.budget_paise = budget_paise

    def _fit(self, offer: Offer) -> SortKey:
        """Lower is better: within the usual budget, then the closest name."""
        over = self.budget_paise is not None and offer.dish.price_paise > self.budget_paise
        # "masala dosa" should find Masala Dosa before Mysore Masala Dosa.
        extra = len(words(base_name(offer.dish.name)) - self.wanted) if self.wanted else 0
        return over, extra

    def dish(self, offer: Offer) -> SortKey:
        rating, price, eta = -offer.dish.rating, offer.price, offer.eta or 0
        first: dict[str, SortKey] = {
            "relevance": self._fit(offer),
            "rating": (),
            "price": (price,),
            "eta": (eta,),
            "distance": self._fit(offer),
        }
        # The id comes last, so equal dishes are always in the same order.
        return (*first[self.sort], rating, price, offer.dish.id)

    def restaurant(self, offers: list[Offer]) -> SortKey:
        """`offers` are one restaurant's matches, best first."""
        restaurant = offers[0].restaurant
        first: dict[str, SortKey] = {
            "relevance": self._fit(offers[0]),
            "rating": (),
            "price": (offers[0].price,),
            "eta": (offers[0].eta or 0,),
            "distance": (offers[0].distance_km or 0,),
        }
        eta = min(offer.eta or 0 for offer in offers)
        closed = not restaurant.is_open
        return (closed, *first[self.sort], -restaurant.rating, eta, restaurant.id)


def _varied(offers: list[Offer]) -> list[Offer]:
    """The best few, showing different dishes before other sizes of the same dish."""
    seen: set[str] = set()
    different: list[Offer] = []
    repeated: list[Offer] = []
    for offer in offers:
        name = base_name(offer.dish.name)
        (repeated if name in seen else different).append(offer)
        seen.add(name)
    return (different + repeated)[:MAX_DISHES_PER_RESTAURANT]


def _why_nothing(
    city: City,
    named: list[Offer],
    open_now: list[Offer],
    allowed: list[Offer],
) -> str:
    """The first step that left nothing. Without a reason, assistants invent one."""
    if not named:
        return f"Nothing in {city} matches that dish, cuisine or restaurant name."
    if not open_now:
        return f"Only closed restaurants in {city} have this."
    if not allowed:
        return (
            f"{len(open_now)} dishes in {city} match, but the user's diet or allergens rule out "
            "all of them. See blocked_matches."
        )
    cheapest = min(offer.price for offer in allowed)
    etas = [offer.eta for offer in allowed if offer.eta is not None]
    soonest = f" and the soonest takes {min(etas)} minutes" if etas else ""
    return (
        f"{len(allowed)} dishes in {city} are safe for the user, but none fits all the limits. "
        f"The cheapest is ₹{cheapest}{soonest}."
    )


@dataclass(frozen=True)
class CityMenu:
    """Everything that is sold in one city, before any filter."""

    profile: Profile
    city: City
    restaurants: dict[str, Restaurant]
    dishes: list[Dish]

    def offers(self, rules: EatingRules) -> list[Offer]:
        menus: dict[str, list[Dish]] = {restaurant_id: [] for restaurant_id in self.restaurants}
        for dish in self.dishes:
            menus[dish.restaurant_id].append(dish)
        return [
            offer
            for restaurant_id, menu in menus.items()
            for offer in _offers(self.restaurants[restaurant_id], menu, self.profile, rules)
        ]


async def load_city(database: Database, user_id: UUID, city: City | None = None) -> CityMenu:
    """The user's own city, or another one."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        city = city or City(profile.city)
        in_city = select(Restaurant).where(Restaurant.city == city)
        restaurants = {row.id: row for row in await session.scalars(in_city)}
        dishes = await session.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurants)))
        return CityMenu(profile, city, restaurants, list(dishes))


def find_named(offers: list[Offer], data: Filters) -> tuple[list[Offer], frozenset[str]]:
    """The offers with this cuisine and these words, and the words after spelling correction."""
    if data.cuisine:
        served = {offer.restaurant.id: words(offer.restaurant.cuisine) for offer in offers}
        cuisine = correct_spelling(words(data.cuisine), frozenset().union(*served.values()))
        offers = [offer for offer in offers if cuisine <= served[offer.restaurant.id]]
    if data.query and data.query.strip():
        return _find_words(offers, data.query)
    return offers, frozenset()


async def search_restaurants(
    database: Database, user_id: UUID, data: SearchInput | BrowseInput
) -> SearchResult:
    """Only dishes the user may eat are returned. The others are counted and explained."""
    menu = await load_city(database, user_id, data.city)
    profile, city, restaurants = menu.profile, menu.city, menu.restaurants
    rules = eating_rules(profile).also_avoiding(data.exclude_allergens)
    named, wanted = find_named(menu.offers(rules), data)
    open_now = [offer for offer in named if data.include_closed or offer.restaurant.is_open]
    allowed = [offer for offer in open_now if not offer.not_allowed]
    matches = [offer for offer in allowed if within_limits(offer, data)]

    ranking = _Ranking(data.sort, wanted, profile.budget_paise)
    by_restaurant: dict[str, list[Offer]] = {}
    for offer in sorted(matches, key=ranking.dish):
        by_restaurant.setdefault(offer.restaurant.id, []).append(offer)
    ranked = sorted(by_restaurant.values(), key=ranking.restaurant)

    warnings = unverified_warnings(rules)
    if city != profile.city:
        message = f"The user's address is in {profile.city}. Nothing from {city} can be ordered."
        warnings.append(Notice(code="OUT_OF_DELIVERY_AREA", message=message))
    nothing, cut_off = not matches, len(ranked) > data.limit
    still_there = [offers[0].restaurant for offers in ranked] if cut_off else restaurants.values()
    return SearchResult(
        restaurants=[
            FoundRestaurant(
                **restaurant_fields(offers[0].restaurant, profile),
                eta_minutes=min((o.eta for o in offers if o.eta is not None), default=None),
                matching_dish_count=len(offers),
                matching_dishes=[offer.view() for offer in _varied(offers)],
            )
            for offers in ranked[: data.limit]
        ],
        total_restaurants=len(ranked),
        constraints_applied=_constraints(profile, rules, city),
        warnings=warnings,
        no_match_reason=_why_nothing(city, named, open_now, allowed) if nothing else None,
        available_cuisines=sorted({row.cuisine for row in still_there if row.is_open})
        if nothing or cut_off
        else None,
        blocked_matches=_blocked_matches([offer for offer in open_now if offer.not_allowed]),
    )


async def get_menu(
    database: Database,
    user_id: UUID,
    restaurant_id: str,
    query: str | None = None,
    orderable_only: bool = False,
) -> MenuResult:
    """The whole menu. Dishes the user may not have are marked with the reasons."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        restaurant = await session.get(Restaurant, restaurant_id)
        if restaurant is None:
            raise RestaurantNotFoundError(
                "There is no restaurant with this id.", "Use an id from search_restaurants."
            )
        dishes = await session.scalars(
            select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.id)
        )
        offers = _offers(restaurant, dishes, profile, rules := eating_rules(profile))

    if query and query.strip():
        offers, _ = _find_words(offers, query)
    views = [offer.view() for offer in offers]
    return MenuResult(
        restaurant=RestaurantView(**restaurant_fields(restaurant, profile)),
        dishes=[view for view in views if view.orderable or not orderable_only],
        constraints_applied=_constraints(profile, rules, City(profile.city)),
        warnings=restaurant_problems(restaurant, profile) + unverified_warnings(rules),
    )


async def find_restaurant(database: Database, user_id: UUID, name: str) -> RestaurantMatch:
    """Restaurants differ only by a number in their names, so nothing is ever guessed here."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        in_city = select(Restaurant).where(Restaurant.city == profile.city).order_by(Restaurant.id)
        restaurants = list(await session.scalars(in_city))
    for restaurant in restaurants:
        if same_name(name, restaurant.name):
            view = RestaurantView(**restaurant_fields(restaurant, profile))
            return RestaurantMatch(restaurant=view, closest=[])
    names = {row.name.casefold(): row.name for row in restaurants if row.is_open}
    close = get_close_matches(name.casefold(), names, 3, SIMILAR_NAME)
    return RestaurantMatch(restaurant=None, closest=[names[match] for match in close])
