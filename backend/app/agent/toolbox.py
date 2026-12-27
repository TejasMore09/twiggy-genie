"""What a model may do, and what it sees.

The model proposes and this code decides. It has no tool to preview, place or cancel an order.
Every limit of the user's message is added here to every call, and only a dish that the code
has checked against those limits can go into the cart.
"""

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import asdict
from typing import Any

from app.agent.diet_said import suits
from app.agent.intent import DietName, Situation, TurnIntent
from app.agent.llm.wire import Tool, ToolCall
from app.agent.lookup import Option, ShopTools, fits, option_of, search_arguments
from app.domain.taste import Vote
from app.services.errors import DishNotAllowedError, ServiceError

# Added to a dish only if the user has rated it, so nobody else's prompt changes.
OPINION = {None: "", Vote.UP: ", liked by this user", Vote.DOWN: ", disliked by this user"}
# Why a dish may not stay, by the diet that was stated in the chat.
NOT_SAID_DIET: dict[DietName | None, str] = {
    "eggetarian": "Contains meat, fish or seafood, which you asked me to leave out.",
    "veg": "Not a vegetarian dish, and you asked for vegetarian food.",
    "jain": "Not a Jain-friendly dish, and you asked for Jain food.",
}
MAX_TOOL_CALLS = 6
MAX_MENU_DISHES = 15

_TEXT = {"type": "string"}
SEARCH = Tool(
    "search_restaurants",
    "Find dishes in the user's city. The user's diet, allergens and limits are always applied. "
    "Without a query and a cuisine it lists the open restaurants.",
    {
        "type": "object",
        "properties": {
            "query": _TEXT | {"description": "Words from a dish name, such as 'masala dosa'."},
            "cuisine": _TEXT,
            "sort": _TEXT | {"enum": ["relevance", "rating", "price", "eta"]},
        },
    },
)
MENU = Tool(
    "get_menu",
    "The dishes of one restaurant that the user can order.",
    {
        "type": "object",
        "properties": {"restaurant_id": _TEXT, "query": _TEXT},
        "required": ["restaurant_id"],
    },
)
ADD = Tool(
    "add_to_cart",
    "Put one dish into the cart. Use an id from the list or from a tool result.",
    {"type": "object", "properties": {"dish_id": _TEXT}, "required": ["dish_id"]},
)
CART = Tool("view_cart", "What is in the cart now.", {"type": "object", "properties": {}})
LAST_ORDER = Tool(
    "track_order", "The user's latest order and its status.", {"type": "object", "properties": {}}
)


class Toolbox:
    """For one turn."""

    def __init__(
        self,
        shop: ShopTools,
        intent: TurnIntent,
        situation: Situation,
        options: Sequence[Option] = (),
        replace_cart: bool = False,
        skipped: Collection[str] = (),
    ) -> None:
        self._shop = shop
        self._intent = intent
        self._situation = situation
        # Checked by the rules, so these and only these may be ordered.
        self._allowed = {option.dish_id: option for option in options}
        # If the user named a restaurant, no other one will do.
        self._only = {o.restaurant_id for o in options} if intent.restaurant else None
        self._before = {line.dish_id: line.quantity for line in situation.cart}
        if replace_cart:
            self._before = {}
        self._replace_cart = replace_cart
        # Restaurants the user already knows, for a question about other ones.
        self._skipped = skipped
        self._calls = 0
        self._spent = 0
        self.added: list[Option] = []
        self.cart: Mapping[str, Any] = {}

    @property
    def is_used_up(self) -> bool:
        return self._calls >= MAX_TOOL_CALLS

    async def run(self, call: ToolCall, tools: Iterable[Tool]) -> str:
        """The result for the model. A mistake is told to it as well, so that it can do better."""
        if call.name not in {tool.name for tool in tools}:
            return _error("There is no such tool.")
        if self.is_used_up:
            return _error("No more tool calls in this turn.")
        self._calls += 1
        given = {name: str(value) for name, value in call.arguments.items() if value is not None}
        try:
            match call.name:
                case SEARCH.name:
                    result = await self._search(given)
                case MENU.name:
                    result = await self._menu(given)
                case ADD.name:
                    result = await self._add(given.get("dish_id", ""))
                case CART.name:
                    result = _cart(await self._shop.call("view_cart"))
                case _:
                    result = _order(await self._shop.call("track_order"))
        except ServiceError as error:
            return _error(error.message, error.hint)
        return _json(result)

    async def _search(self, given: Mapping[str, str]) -> dict[str, Any]:
        wishes = {
            name: given[name][:100] for name in ("query", "cuisine") if given.get(name, "").strip()
        }
        if given.get("sort") in ("relevance", "rating", "price", "eta"):
            wishes["sort"] = given["sort"]
        # What the user named comes last, so that the model cannot replace it.
        wanted = search_arguments(self._intent, self._situation) | {"limit": 5}
        result = await self._shop.call("search_restaurants", **wishes | wanted)
        own_words = [
            wishes.pop(name) for name in ("query", "cuisine") if name in wishes.keys() - wanted
        ]
        nothing = ""
        if own_words and not result["total_restaurants"]:
            # A model asked which places are open may search for "chaat", find none, and tell the
            # user that everything is closed. So it gets the list without its own words.
            nothing = f"Nothing matches {' '.join(own_words)!r}. These are other open places. "
            result = await self._shop.call("search_restaurants", **wishes | wanted)
        places, known = [], [r for r in result["restaurants"] if r["id"] in self._skipped]
        for restaurant in result["restaurants"]:
            if restaurant in known:
                continue
            if dishes := self._usable(restaurant["matching_dishes"], restaurant):
                places.append(_place(restaurant) | {"dishes": dishes})
        total = result["total_restaurants"] - len(known)
        note = nothing + _honest_note(result, len(places), total)
        return {"places": places} | ({"note": note} if note else {})

    async def _menu(self, given: Mapping[str, str]) -> dict[str, Any]:
        arguments = {"restaurant_id": given.get("restaurant_id", "")}
        query = self._intent.dish or self._intent.cuisine or given.get("query", "")[:100]
        if query.strip():
            arguments["query"] = query
        result = await self._shop.call("get_menu", **arguments)
        dishes = self._usable(result["dishes"], result["restaurant"])
        shown = _place(result["restaurant"]) | {"dishes": dishes[:MAX_MENU_DISHES]}
        hidden = len(result["dishes"]) - len(shown["dishes"])
        note = f"{hidden} more dishes are not shown, most because this user cannot have them."
        return shown | ({"note": note} if hidden else {})

    def _usable(
        self, dishes: Iterable[Mapping[str, Any]], restaurant: Mapping[str, Any]
    ) -> list[dict[str, Any]]:
        """Dishes that may be ordered, which from now on the model can add."""
        if self._only is not None and restaurant["id"] not in self._only:
            return []
        fitting = [dish for dish in dishes if fits(dish, self._intent, self._situation)]
        self._allowed |= {dish["id"]: option_of(dish, restaurant) for dish in fitting}
        return [_dish(dish) for dish in fitting]

    async def _add(self, dish_id: str) -> dict[str, Any]:
        if self.added:
            return {"error": "A dish was already chosen."}
        option = self._allowed.get(dish_id)
        if option is None:
            return {"error": "Not a dish that fits. Use an id from the list or a tool result."}
        # How many is the user's decision, so the model is not asked.
        await self.add(option, self._intent.quantity or 1)
        return _cart(self.cart)

    def allows(self, option: Option, quantity: int) -> bool:
        limit = self._intent.max_total
        return limit is None or self._spent + option.price * quantity <= limit

    async def add(self, option: Option, quantity: int) -> None:
        """Sets the exact number, so that a repeated call changes nothing."""
        if not suits(asdict(option), self._situation.diet):
            # An offer from before the user stated the diet.
            raise DishNotAllowedError(
                "DIET_CONFLICT", f"{option.dish}: {NOT_SAID_DIET[self._situation.diet]}", ""
            )
        arguments: dict[str, Any] = {
            "dish_id": option.dish_id,
            "quantity": self._before.get(option.dish_id, 0) + quantity,
            "mode": "set",
            "exclude_allergens": list(self._situation.avoid),
        }
        if self._replace_cart and not self.added:
            arguments["replace_cart"] = True
        self.cart = await self._shop.call("add_to_cart", **arguments)
        self._spent += option.price * quantity
        self.added.append(option)


def describe_options(options: Iterable[Option]) -> str:
    """One line for each dish, for a prompt."""
    return "\n".join(
        f"{o.dish_id}: {o.dish}, ₹{o.price}, spice {o.spice_level}/5, {o.veg_type}, "
        f"{o.eta_minutes} min, rated {o.rating}, from {o.restaurant} ({o.cuisine}, "
        f"rated {o.place_rating}, {o.distance_km} km)"
        f"{OPINION[o.your_vote]}"
        for o in options
    )


def _place(restaurant: Mapping[str, Any]) -> dict[str, Any]:
    place = {name: restaurant[name] for name in ("id", "name", "cuisine", "rating")}
    if offer := restaurant["offer"]:
        place["offer"] = f"{offer['title']} from ₹{offer['min_total']}"
    return place


def _dish(dish: Mapping[str, Any]) -> dict[str, Any]:
    kept = ("id", "name", "price", "spice_level", "veg_type", "rating", "eta_minutes")
    return {name: dish[name] for name in kept} | {"allergens": dish["allergens"]}


def _honest_note(result: Mapping[str, Any], shown: int, total: int) -> str:
    """A model must not read a short list as "that is all there is"."""
    if total == 0:
        return str(result["no_match_reason"] or "There are no other places.")
    if shown == total:
        return ""
    cuisines = ", ".join(result["available_cuisines"] or [])
    note = (
        f"Only {shown} of {total} matching places are shown. Say so if you list them, and do not "
        "say that there is no more."
    )
    return f"{note} To see others, search with a cuisine: {cuisines}" if cuisines else note


def _cart(cart: Mapping[str, Any]) -> dict[str, Any]:
    """Without the delivery address, which no model needs to know."""
    return {
        "restaurant": cart["restaurant"]["name"] if cart["restaurant"] else None,
        "items": [f"{line['quantity']} x {line['name']}" for line in cart["items"]],
        "total": cart["total"],
    }


def _order(order: Mapping[str, Any]) -> dict[str, Any]:
    kept = {name: order[name] for name in ("status", "total", "minutes_remaining", "placed_at")}
    items = [f"{line['quantity']} x {line['name']}" for line in order["items"]]
    return kept | {"restaurant": order["restaurant"]["name"], "items": items}


def _error(message: str, hint: str = "") -> str:
    return _json({"error": f"{message} {hint}".strip()})


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)
