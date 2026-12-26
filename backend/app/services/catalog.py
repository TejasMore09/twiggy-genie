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
from app.db.models import Dish, Offer, Profile, Restaurant
from app.domain.eta import distance_km, eta_minutes, travel_minutes
from app.domain.guardrails import EatingRules, blocks, main_reasons, unverified_message
from app.domain.menu_search import base_name, correct_spelling, same_name, words
from app.domain.offers import title
from app.domain.places import Place
from app.domain.taste import NO_TASTE, Taste, Vote
from app.domain.vocabulary import City, Diet, VegType
from app.services.errors import RestaurantNotFoundError
from app.services.profiles import AllergenWord, CityWord, Rupees, eating_rules, load_profile
from app.services.ratings import load_taste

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
    has_offer: Annotated[bool, Field(description="Only restaurants with an offer.")] = False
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
    # The user's own opinion, or None.
    your_vote: Vote | None
    # None if the restaurant is in another city.
    eta_minutes: int | None
    orderable: bool
    blocked_reasons: list[Notice]


class OfferView(BaseModel):
    """A discount that a restaurant has. It applies only if the user chooses it."""

    code: str
    title: str
    # The dishes together have to cost at least this much.
    min_total: int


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
    offer: OfferView | None


class RatedRestaurantView(RestaurantView):
    # The average of the user's own stars, or None. It is never mixed into `rating`.
    your_rating: float | None


class FoundRestaurant(RatedRestaurantView):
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
    restaurant: RatedRestaurantView
    dishes: list[DishView]
    constraints_applied: Constraints
    warnings: list[Notice]


@dataclass(frozen=True)
class Listing:
    """One dish at one restaurant, as this user sees it."""

    restaurant: Restaurant
    dish: Dish
    eta: int | None
    # As shown to the user. None if the restaurant is in another city.
    distance_km: float | None
    your_vote: Vote | None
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
            your_vote=self.your_vote,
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


def _listings(
    restaurant: Restaurant,
    dishes: Iterable[Dish],
    profile: Profile,
    rules: EatingRules,
    taste: Taste,
) -> list[Listing]:
    travel = travel_to(restaurant, profile)
    distance = _distance(restaurant, profile)
    not_available = restaurant_problems(restaurant, profile)
    return [
        Listing(
            restaurant,
            dish,
            None if travel is None else eta_minutes([dish.prep_minutes], travel),
            distance,
            taste.votes.get(dish.id),
            food_problems(dish, rules),
            not_available,
        )
        for dish in dishes
    ]


def offer_fields(offer: Offer) -> dict[str, Any]:
    return {
        "code": offer.code,
        "title": title(offer),
        "min_total": offer.min_total_paise // 100,
    }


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
        "offer": offer_fields(restaurant.offer) if restaurant.offer else None,
    }


def rated_fields(restaurant: Restaurant, profile: Profile, taste: Taste) -> dict[str, Any]:
    your_rating = {"your_rating": taste.stars.get(restaurant.id)}
    return restaurant_fields(restaurant, profile) | your_rating


def _constraints(profile: Profile, rules: EatingRules, city: City) -> Constraints:
    return Constraints(
        diet=rules.diet,
        allergens=sorted(rules.allergens),
        unverified_allergens=sorted(rules.unverified_allergens),
        budget=profile.budget_paise // 100 if profile.budget_paise else None,
        city=city,
    )


def _find_words(listings: list[Listing], query: str) -> tuple[list[Listing], frozenset[str]]:
    """The listings that contain every word, and the words after spelling correction."""
    if named := [listing for listing in listings if same_name(query, listing.restaurant.name)]:
        return named, frozenset()
    menu_words = {
        listing.dish.id: words(listing.dish.name) | words(listing.restaurant.cuisine)
        for listing in listings
    }
    wanted = correct_spelling(words(query), frozenset().union(*menu_words.values()))
    return [listing for listing in listings if wanted <= menu_words[listing.dish.id]], wanted


def within_limits(listing: Listing, data: Filters) -> bool:
    dish = listing.dish
    return (
        (not data.veg_only or dish.veg_type == VegType.VEG)
        and (not data.has_offer or listing.restaurant.offer is not None)
        and (data.max_price is None or listing.price <= data.max_price)
        and (data.min_rating is None or float(listing.restaurant.rating) >= data.min_rating)
        and (
            data.max_eta_minutes is None
            or (listing.eta is not None and listing.eta <= data.max_eta_minutes)
        )
        and (data.min_spice is None or dish.spice_level >= data.min_spice)
        and (data.max_spice is None or dish.spice_level <= data.max_spice)
        and (not isinstance(data, BrowseInput) or _within_browse_limits(listing, data))
    )


def _within_browse_limits(listing: Listing, data: BrowseInput) -> bool:
    return (not data.jain_only or listing.dish.jain_friendly) and (
        data.max_distance_km is None
        or (listing.distance_km is not None and listing.distance_km <= data.max_distance_km)
    )


def _blocked_matches(blocked: list[Listing]) -> BlockedMatches | None:
    if not blocked:
        return None
    names = Counter(base_name(listing.dish.name) for listing in blocked)
    return BlockedMatches(
        count=len(blocked),
        examples=[name for name, _ in names.most_common(3)],
        reasons=main_reasons([n.message for n in listing.not_allowed] for listing in blocked)[:3],
    )


type SortKey = tuple[Any, ...]


class _Ranking:
    def __init__(
        self,
        sort: SortBy | BrowseSort,
        wanted: frozenset[str],
        budget_paise: int | None,
        taste: Taste = NO_TASTE,
    ) -> None:
        self.sort = sort
        self.wanted = wanted
        self.budget_paise = budget_paise
        self.taste = taste

    def _fit(self, listing: Listing) -> SortKey:
        """Lower is better: within the usual budget, then the closest name."""
        over = self.budget_paise is not None and listing.dish.price_paise > self.budget_paise
        # "masala dosa" should find Masala Dosa before Mysore Masala Dosa.
        extra = len(words(base_name(listing.dish.name)) - self.wanted) if self.wanted else 0
        return over, extra

    def dish(self, listing: Listing) -> SortKey:
        rating, price, eta = -listing.dish.rating, listing.price, listing.eta or 0
        first: dict[str, SortKey] = {
            # The user's own taste decides only between dishes that fit equally well.
            "relevance": (*self._fit(listing), self.taste.dish_rank(listing.dish.id)),
            "rating": (),
            "price": (price,),
            "eta": (eta,),
            "distance": self._fit(listing),
        }
        # The id comes last, so equal dishes are always in the same order.
        return (*first[self.sort], rating, price, listing.dish.id)

    def restaurant(self, listings: list[Listing]) -> SortKey:
        """`listings` are one restaurant's matches, best first."""
        restaurant = listings[0].restaurant
        first: dict[str, SortKey] = {
            "relevance": (
                *self._fit(listings[0]),
                self.taste.dish_rank(listings[0].dish.id),
                self.taste.place_rank(restaurant.id),
            ),
            "rating": (),
            "price": (listings[0].price,),
            "eta": (listings[0].eta or 0,),
            "distance": (listings[0].distance_km or 0,),
        }
        eta = min(listing.eta or 0 for listing in listings)
        closed = not restaurant.is_open
        return (closed, *first[self.sort], -restaurant.rating, eta, restaurant.id)


def _varied(listings: list[Listing]) -> list[Listing]:
    """The best few, showing different dishes before other sizes of the same dish."""
    seen: set[str] = set()
    different: list[Listing] = []
    repeated: list[Listing] = []
    for listing in listings:
        name = base_name(listing.dish.name)
        (repeated if name in seen else different).append(listing)
        seen.add(name)
    return (different + repeated)[:MAX_DISHES_PER_RESTAURANT]


def _why_nothing(
    city: City,
    named: list[Listing],
    open_now: list[Listing],
    allowed: list[Listing],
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
    cheapest = min(listing.price for listing in allowed)
    etas = [listing.eta for listing in allowed if listing.eta is not None]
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
    taste: Taste

    def listings(self, rules: EatingRules) -> list[Listing]:
        menus: dict[str, list[Dish]] = {restaurant_id: [] for restaurant_id in self.restaurants}
        for dish in self.dishes:
            menus[dish.restaurant_id].append(dish)
        return [
            listing
            for restaurant_id, menu in menus.items()
            for listing in _listings(
                self.restaurants[restaurant_id], menu, self.profile, rules, self.taste
            )
        ]


async def load_city(database: Database, user_id: UUID, city: City | None = None) -> CityMenu:
    """The user's own city, or another one."""
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        city = city or City(profile.city)
        in_city = select(Restaurant).where(Restaurant.city == city)
        restaurants = {row.id: row for row in await session.scalars(in_city)}
        dishes = await session.scalars(select(Dish).where(Dish.restaurant_id.in_(restaurants)))
        taste = await load_taste(session, user_id)
        return CityMenu(profile, city, restaurants, list(dishes), taste)


def find_named(listings: list[Listing], data: Filters) -> tuple[list[Listing], frozenset[str]]:
    """The listings with this cuisine and these words, and the words after spelling correction."""
    if data.cuisine:
        served = {listing.restaurant.id: words(listing.restaurant.cuisine) for listing in listings}
        cuisine = correct_spelling(words(data.cuisine), frozenset().union(*served.values()))
        of_cuisine = [listing for listing in listings if cuisine <= served[listing.restaurant.id]]
        # Assistants also write "chicken" here. That is a dish, and not a reason to find nothing.
        listings = of_cuisine or _find_words(listings, data.cuisine)[0]
    if data.query and data.query.strip():
        return _find_words(listings, data.query)
    return listings, frozenset()


async def search_restaurants(
    database: Database, user_id: UUID, data: SearchInput | BrowseInput
) -> SearchResult:
    """Only dishes the user may eat are returned. The others are counted and explained."""
    menu = await load_city(database, user_id, data.city)
    profile, city, restaurants = menu.profile, menu.city, menu.restaurants
    rules = eating_rules(profile).also_avoiding(data.exclude_allergens)
    named, wanted = find_named(menu.listings(rules), data)
    open_now = [listing for listing in named if data.include_closed or listing.restaurant.is_open]
    allowed = [listing for listing in open_now if not listing.not_allowed]
    matches = [listing for listing in allowed if within_limits(listing, data)]

    ranking = _Ranking(data.sort, wanted, profile.budget_paise, menu.taste)
    by_restaurant: dict[str, list[Listing]] = {}
    for listing in sorted(matches, key=ranking.dish):
        by_restaurant.setdefault(listing.restaurant.id, []).append(listing)
    ranked = sorted(by_restaurant.values(), key=ranking.restaurant)

    warnings = unverified_warnings(rules)
    if city != profile.city:
        message = f"The user's address is in {profile.city}. Nothing from {city} can be ordered."
        warnings.append(Notice(code="OUT_OF_DELIVERY_AREA", message=message))
    nothing, cut_off = not matches, len(ranked) > data.limit
    still_there = (
        [listings[0].restaurant for listings in ranked] if cut_off else restaurants.values()
    )
    return SearchResult(
        restaurants=[
            FoundRestaurant(
                **rated_fields(listings[0].restaurant, profile, menu.taste),
                eta_minutes=min((o.eta for o in listings if o.eta is not None), default=None),
                matching_dish_count=len(listings),
                matching_dishes=[listing.view() for listing in _varied(listings)],
            )
            for listings in ranked[: data.limit]
        ],
        total_restaurants=len(ranked),
        constraints_applied=_constraints(profile, rules, city),
        warnings=warnings,
        no_match_reason=_why_nothing(city, named, open_now, allowed) if nothing else None,
        available_cuisines=sorted({row.cuisine for row in still_there if row.is_open})
        if nothing or cut_off
        else None,
        blocked_matches=_blocked_matches([listing for listing in open_now if listing.not_allowed]),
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
        taste = await load_taste(session, user_id)
        rules = eating_rules(profile)
        listings = _listings(restaurant, dishes, profile, rules, taste)

    if query and query.strip():
        listings, _ = _find_words(listings, query)
    views = [listing.view() for listing in listings]
    return MenuResult(
        restaurant=RatedRestaurantView(**rated_fields(restaurant, profile, taste)),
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
