"""Finds out what the menu has for an intent, before the rules decide what to do.

The user's saved food rules are applied by the tools. What only the message says ("no soy",
"under 300") is checked here once more for every dish, so nothing can drop it on the way.
"""

from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Protocol

from app.agent.intent import Situation, TurnIntent
from app.domain.menu_search import base_name
from app.domain.profile_words import parse_allergens
from app.services.catalog import RestaurantMatch

SPICY = 3
MILD = 2
MAX_CHOICES = 3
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


async def look_up(shop: ShopTools, intent: TurnIntent, situation: Situation) -> Findings:
    return await _Lookup(shop, situation).run(intent)


class _Lookup:
    def __init__(self, shop: ShopTools, situation: Situation) -> None:
        self._shop = shop
        self._situation = situation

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
            closest, _ = await self._find(restaurant_id, _without_limits(intent))
            if closest:
                return Findings(problem=Problem.LIMITS, alternatives=_choices(closest, intent))
        if intent.diet and not reasons:
            # The tools know only the saved diet, not one that just this message states.
            any_diet = _without_limits(intent).model_copy(update={"diet": None})
            if (await self._find(restaurant_id, any_diet))[0]:
                reasons = [f"None of the matches is {DIET_WORDS[intent.diet]}."]
        return Findings(
            problem=Problem.BLOCKED if reasons else Problem.MISSING,
            reasons=reasons,
            alternatives=await self._alternatives(intent),
        )

    async def _find(
        self, restaurant_id: str | None, intent: TurnIntent
    ) -> tuple[list[Option], list[str]]:
        if restaurant_id:
            return await self._menu(restaurant_id, intent)
        return await self._search(intent)

    async def _search(self, intent: TurnIntent) -> tuple[list[Option], list[str]]:
        result = await self._shop.call(
            "search_restaurants", **search_arguments(intent, self._situation)
        )
        options = [
            _option(dish, restaurant)
            for restaurant in result["restaurants"]
            for dish in restaurant["matching_dishes"]
            if fits(dish, intent, self._situation)
        ]
        if intent.diet and not options:
            # The search shows three dishes of each restaurant and has no filter for every
            # diet, so a fitting dish may be further down the menu.
            for restaurant in result["restaurants"]:
                options, _ = await self._menu(restaurant["id"], intent)
                if options:
                    break
        return options, (result["blocked_matches"] or {}).get("reasons", [])

    async def _menu(self, restaurant_id: str, intent: TurnIntent) -> tuple[list[Option], list[str]]:
        arguments = {"restaurant_id": restaurant_id}
        if query := intent.dish or intent.cuisine:
            arguments["query"] = query
        result = await self._shop.call("get_menu", **arguments)
        options = [
            _option(dish, result["restaurant"])
            for dish in result["dishes"]
            if fits(dish, intent, self._situation)
        ]
        reasons = {
            notice["message"]
            for dish in result["dishes"]
            for notice in dish["blocked_reasons"]
            if notice["code"] in ("ALLERGEN_CONFLICT", "DIET_CONFLICT")
        }
        # The menu comes in the order of the ids.
        return sorted(options, key=lambda option: option.price), sorted(reasons)

    async def _alternatives(self, intent: TurnIntent) -> list[Option]:
        """The closest safe thing in the whole city: "egg fried rice" becomes "fried rice"."""
        for simpler in _simpler(intent):
            options, _ = await self._search(simpler)
            if options:
                return _choices(options, intent)
        return []


def search_arguments(intent: TurnIntent, situation: Situation) -> dict[str, Any]:
    """What the message asks for, in the words of the search tool."""
    arguments = {
        "query": intent.dish,
        "cuisine": intent.cuisine,
        "veg_only": intent.diet in ("veg", "jain"),
        "max_price": intent.max_total // (intent.quantity or 1) if intent.max_total else None,
        "max_eta_minutes": intent.max_minutes,
        "min_spice": SPICY if intent.spice == "spicy" else None,
        "max_spice": MILD if intent.spice == "mild" else None,
        "exclude_allergens": [*intent.avoid, *situation.avoid],
        # The tool shows three dishes of each restaurant, so more restaurants mean more choice.
        "limit": 10,
    }
    return {name: value for name, value in arguments.items() if value}


def fits(dish: Mapping[str, Any], intent: TurnIntent, situation: Situation) -> bool:
    """Can this dish be ordered, and does it respect everything the user said?"""
    avoid, _ = parse_allergens([*intent.avoid, *situation.avoid])
    kinds = {"veg": ["veg"], "jain": ["veg"], "eggetarian": ["veg", "egg"]}
    eta = dish["eta_minutes"]
    return (
        dish["orderable"]
        and not set(avoid) & set(dish["allergens"])
        and (intent.diet is None or dish["veg_type"] in kinds[intent.diet])
        and (intent.diet != "jain" or dish["jain_friendly"])
        and (intent.spice != "spicy" or dish["spice_level"] >= SPICY)
        and (intent.spice != "mild" or dish["spice_level"] <= MILD)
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
    """A few different dishes to name in one sentence."""
    ranked = list(options)
    if intent.max_total:
        ranked.sort(key=lambda option: option.price)
    elif intent.max_minutes:
        ranked.sort(key=lambda option: option.eta_minutes or 0)
    different: dict[str, Option] = {}
    for option in ranked:
        different.setdefault(base_name(option.dish), option)
    return list(different.values())[:MAX_CHOICES]


def _option(dish: Mapping[str, Any], restaurant: Mapping[str, Any]) -> Option:
    return Option(
        dish_id=dish["id"],
        dish=dish["name"],
        restaurant_id=restaurant["id"],
        restaurant=restaurant["name"],
        price=dish["price"],
        eta_minutes=dish["eta_minutes"],
    )
