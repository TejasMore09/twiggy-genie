"""Finds out what the menu has for an intent, before the rules decide what to do.

The user's saved food rules are applied by the tools. What only the message says ("no soy",
"under 300") is checked here once more for every dish, so nothing can drop it on the way.
"""

import math
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from app.agent.intent import Situation, TurnIntent
from app.domain.menu_search import base_name, words
from app.domain.profile_words import parse_allergens
from app.services.catalog import RestaurantMatch

SPICY = 3
MILD = 2
HOTTEST = 5
MAX_CHOICES = 3
# The menu data does not say what is sweet or heavy, so these are words of its dish names.
SWEET = frozenset("brownie chikki custard jamun rasmalai".split())
HEAVY = frozenset("bhature biryani butter fried fry makhani manchurian mutton puri vada".split())
MAX_SHORTER_NAMES = 5
DIET_WORDS = {"veg": "vegetarian", "jain": "Jain", "eggetarian": "free of meat and fish"}


class ShopTools(Protocol):
    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]: ...

    async def find_restaurant(self, name: str) -> RestaurantMatch: ...


@dataclass(frozen=True)
class Option:
    """A dish that can be ordered now and that fits everything the user said."""

    dish_id: str
    dish: str
    restaurant_id: str
    restaurant: str
    price: int
    eta_minutes: int | None
    # For the model that chooses between them.
    cuisine: str = ""
    veg_type: str = ""
    spice_level: int = 0
    rating: float = 0
    place_rating: float = 0
    distance_km: float | None = None

    def __str__(self) -> str:
        return f"{self.dish} from {self.restaurant} (₹{self.price})"


class Problem(StrEnum):
    """Why there is no option."""

    UNKNOWN_RESTAURANT = "unknown_restaurant"
    CLOSED = "closed"
    # Only dishes this user must not have.
    BLOCKED = "blocked"
    # Dishes exist, but not at this price, spice or time.
    LIMITS = "limits"
    MISSING = "missing"


@dataclass(frozen=True)
class Findings:
    # Best first.
    options: Sequence[Option] = ()
    problem: Problem | None = None
    # For BLOCKED: our own sentences, such as "Contains egg, which the user is allergic to."
    reasons: Sequence[str] = ()
    # Something close that is safe, if there is a problem.
    alternatives: Sequence[Option] = ()
    # For UNKNOWN_RESTAURANT.
    similar_names: Sequence[str] = ()
    # False if a search was cut off and could not be narrowed enough. Then nobody may say
    # that there is none.
    complete: bool = True


async def in_menu(
    shop: ShopTools, restaurant_id: str, intent: TurnIntent, situation: Situation
) -> list[Option]:
    """What fits at this one restaurant, best first."""
    options, _ = await _Lookup(shop, situation)._menu(restaurant_id, intent)
    return options


async def look_up(shop: ShopTools, intent: TurnIntent, situation: Situation) -> Findings:
    return await _Lookup(shop, situation).run(intent)


class _Lookup:
    def __init__(self, shop: ShopTools, situation: Situation) -> None:
        self._shop = shop
        self._situation = situation
        self._complete = True

    async def run(self, intent: TurnIntent) -> Findings:
        if intent.restaurant:
            match = await self._shop.find_restaurant(intent.restaurant)
            if match.restaurant is None:
                return Findings(
                    problem=Problem.UNKNOWN_RESTAURANT, similar_names=tuple(match.closest)
                )
            restaurant_id = match.restaurant.id
            if not match.restaurant.is_open:
                return Findings(
                    problem=Problem.CLOSED, alternatives=await self._alternatives(intent)
                )
        elif self._situation.cart_restaurant and not self._situation.may_replace_cart:
            # A cart holds dishes of one restaurant, so that one comes first.
            here, _ = await self._menu(self._situation.cart_restaurant[0], intent)
            if here:
                return Findings(options=here)
            restaurant_id = None
        else:
            restaurant_id = None

        options, reasons = await self._find(restaurant_id, intent)
        if options:
            return Findings(options=options)
        if intent.has_limits:
            complete = self._complete
            closest, _ = await self._find(restaurant_id, _without_limits(intent))
            if closest:
                return Findings(
                    problem=Problem.LIMITS,
                    alternatives=_choices(closest, intent),
                    complete=complete,
                )
        if intent.diet and not reasons:
            # The tools know only the saved diet, not one that just this message states.
            any_diet = _without_limits(intent).model_copy(update={"diet": None})
            if (await self._find(restaurant_id, any_diet))[0]:
                reasons = [f"None of the matches is {DIET_WORDS[intent.diet]}."]
        # Before the alternatives, whose searches say nothing about the wish itself.
        complete = self._complete
        return Findings(
            problem=Problem.BLOCKED if reasons else Problem.MISSING,
            reasons=reasons,
            alternatives=await self._alternatives(intent),
            complete=complete,
        )

    async def _find(
        self, restaurant_id: str | None, intent: TurnIntent
    ) -> tuple[list[Option], list[str]]:
        if restaurant_id:
            return await self._menu(restaurant_id, intent)
        return await self._search(intent)

    async def _search(self, intent: TurnIntent) -> tuple[list[Option], list[str]]:
        """Only an empty result means that there is nothing. The tool returns ten restaurants
        with three dishes each, and it does not know every wish, such as a Jain dish for a user
        whose profile is not Jain. So if it returns dishes and none of them fits, the right one
        may be among those it left out."""
        arguments = search_arguments(intent, self._situation)
        result = await self._shop.call("search_restaurants", **arguments)
        reasons = (result["blocked_matches"] or {}).get("reasons", [])
        found = result["restaurants"]
        if options := self._fitting(found, intent):
            return options, reasons
        if _cut_off(result):
            narrower = [] if "cuisine" in arguments else result["available_cuisines"] or []
            self._complete = self._complete and bool(narrower)
            for cuisine in narrower:
                part = await self._shop.call(
                    "search_restaurants", **arguments | {"cuisine": cuisine}
                )
                if options := self._fitting(part["restaurants"], intent):
                    return options, reasons
                self._complete = self._complete and not _cut_off(part)
                seen = {restaurant["id"] for restaurant in found}
                found += [place for place in part["restaurants"] if place["id"] not in seen]
        for restaurant in found:
            if restaurant["matching_dish_count"] > len(restaurant["matching_dishes"]):
                options, _ = await self._menu(restaurant["id"], intent)
                if options:
                    return options, reasons
        return [], reasons

    def _fitting(
        self, restaurants: Iterable[Mapping[str, Any]], intent: TurnIntent
    ) -> list[Option]:
        return [
            option_of(dish, restaurant)
            for restaurant in restaurants
            for dish in restaurant["matching_dishes"]
            if fits(dish, intent, self._situation)
        ]

    async def _menu(self, restaurant_id: str, intent: TurnIntent) -> tuple[list[Option], list[str]]:
        arguments = {"restaurant_id": restaurant_id}
        if query := intent.dish or intent.cuisine:
            arguments["query"] = query
        result = await self._shop.call("get_menu", **arguments)
        options = [
            option_of(dish, result["restaurant"])
            for dish in result["dishes"]
            if fits(dish, intent, self._situation)
        ]
        reasons = {
            notice["message"]
            for dish in result["dishes"]
            for notice in dish["blocked_reasons"]
            if notice["code"] in ("ALLERGEN_CONFLICT", "DIET_CONFLICT")
        }
        wanted = words(query or "")

        def rank(option: Option) -> tuple[int, int]:
            # "masala dosa" means Masala Dosa before Mysore Masala Dosa.
            return len(words(base_name(option.dish)) - wanted), option.price

        return sorted(options, key=rank), sorted(reasons)

    async def _alternatives(self, intent: TurnIntent) -> list[Option]:
        """The closest safe thing in the whole city: "egg fried rice" becomes "fried rice"."""
        for simpler in _simpler(intent):
            options, _ = await self._search(simpler)
            if options:
                return _choices(options, intent)
        return []


def _cut_off(result: Mapping[str, Any]) -> bool:
    return bool(result["total_restaurants"] > len(result["restaurants"]))


def search_arguments(intent: TurnIntent, situation: Situation) -> dict[str, Any]:
    """What the message asks for, in the words of the search tool."""
    least, most = situation.spice_range
    if intent.spice == "spicy":
        least = max(least, SPICY)
    if intent.spice == "mild":
        most = min(most, MILD)
    arguments = {
        "query": intent.dish,
        "cuisine": intent.cuisine,
        "veg_only": intent.diet in ("veg", "jain"),
        "max_price": intent.max_total // (intent.quantity or 1) if intent.max_total else None,
        "max_eta_minutes": intent.max_minutes,
        "min_spice": least or None,
        "exclude_allergens": sorted({*intent.avoid, *situation.avoid}),
        "sort": "price" if intent.cheaper else None,
        # The tool shows three dishes of each restaurant, so more restaurants mean more choice.
        "limit": 10,
    }
    found = {name: value for name, value in arguments.items() if value}
    # Zero is a real limit here: "less spicy" than mild means not spicy at all.
    return found | ({"max_spice": most} if most < HOTTEST else {})


def fits(dish: Mapping[str, Any], intent: TurnIntent, situation: Situation) -> bool:
    """Can this dish be ordered, and does it respect everything the user said?"""
    avoid, _ = parse_allergens([*intent.avoid, *situation.avoid])
    kinds = {"veg": ["veg"], "jain": ["veg"], "eggetarian": ["veg", "egg"]}
    eta = dish["eta_minutes"]
    least, most = situation.spice_range
    return (
        dish["orderable"]
        and not set(avoid) & set(dish["allergens"])
        and (intent.diet is None or dish["veg_type"] in kinds[intent.diet])
        and (intent.diet != "jain" or dish["jain_friendly"])
        and (intent.spice != "spicy" or dish["spice_level"] >= SPICY)
        and (intent.spice != "mild" or dish["spice_level"] <= MILD)
        and least <= dish["spice_level"] <= most
        and (intent.max_total is None or dish["price"] * (intent.quantity or 1) <= intent.max_total)
        and (intent.max_minutes is None or (eta is not None and eta <= intent.max_minutes))
    )


def _without_limits(intent: TurnIntent) -> TurnIntent:
    return intent.model_copy(update={"max_total": None, "max_minutes": None, "spice": None})


def _simpler(intent: TurnIntent) -> Iterator[TurnIntent]:
    """The same wish with fewer words, then without the dish. Safety is never left out."""
    if intent.restaurant and intent.names_food:
        yield intent
    names = (intent.dish or "").split()
    shorter = [
        " ".join(names[start : start + length])
        for length in range(len(names) - 1, 0, -1)
        # The last words say what a dish is, the first ones what is special about it.
        for start in range(len(names) - length, -1, -1)
    ]
    for name in shorter[:MAX_SHORTER_NAMES]:
        yield intent.model_copy(update={"dish": name})
    yield intent.model_copy(update={"dish": None, "cuisine": None})


def _choices(options: Iterable[Option], intent: TurnIntent) -> list[Option]:
    ranked = list(options)
    if intent.max_total:
        ranked.sort(key=lambda option: option.price)
    elif intent.max_minutes:
        ranked.sort(key=lambda option: option.eta_minutes or 0)
    return different_dishes(ranked)


def different_dishes(options: Iterable[Option]) -> list[Option]:
    """A few to name in one sentence. Other sizes of the same dish are left out."""
    different: dict[str, Option] = {}
    for option in options:
        different.setdefault(base_name(option.dish), option)
    return list(different.values())[:MAX_CHOICES]


def suited(options: Sequence[Option], intent: TurnIntent) -> Sequence[Option]:
    """Without what nobody means by "something light" or "dinner", unless there is nothing else.
    Someone who names a dish or a cuisine gets exactly that."""
    if intent.names_food:
        return options
    unwanted = SWEET | HEAVY if intent.light else SWEET
    hottest = MILD if intent.light else HOTTEST
    return [
        option
        for option in options
        if not unwanted & words(option.dish) and option.spice_level <= hottest
    ] or options


def worth_comparing(pick: Option, options: Iterable[Option]) -> list[Option]:
    """Genie's pick and up to two others, so that the user can see what it was chosen from.

    First what the pick gives up: a closer restaurant, and one with a better rating. Then
    other restaurants, and last other dishes of the same one."""
    others = [
        option
        for option in options
        if (option.restaurant_id, base_name(option.dish))
        != (pick.restaurant_id, base_name(pick.dish))
    ]
    elsewhere = [option for option in others if option.restaurant_id != pick.restaurant_id]
    closer = [o for o in elsewhere if _distance(o) < _distance(pick)]
    better = [o for o in elsewhere if o.place_rating > pick.place_rating]
    wanted = [
        *sorted(closer, key=_distance)[:1],
        *sorted(better, key=lambda option: -option.place_rating)[:1],
        *elsewhere,
        *others,
    ]
    chosen = {pick.restaurant_id: pick}
    for option in wanted:
        chosen.setdefault(option.restaurant_id, option)
    if len(chosen) == 1:
        return [pick, *different_dishes(others)][:MAX_CHOICES]
    return list(chosen.values())[:MAX_CHOICES]


def _distance(option: Option) -> float:
    return math.inf if option.distance_km is None else option.distance_km


def option_of(dish: Mapping[str, Any], restaurant: Mapping[str, Any]) -> Option:
    return Option(
        dish_id=dish["id"],
        dish=dish["name"],
        restaurant_id=restaurant["id"],
        restaurant=restaurant["name"],
        price=dish["price"],
        eta_minutes=dish["eta_minutes"],
        cuisine=restaurant["cuisine"],
        veg_type=dish["veg_type"],
        spice_level=dish["spice_level"],
        rating=dish["rating"],
        place_rating=restaurant["rating"],
        distance_km=restaurant["distance_km"],
    )
