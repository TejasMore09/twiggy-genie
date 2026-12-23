"""The dataset as the organisers wrote it, and the food rules written a second time.

The evals and the contract suite judge every answer with this, and never with code from `app`.
"""

import json
from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parents[2] / "data"
Row = dict[str, Any]


def _load(name: str) -> list[Row]:
    rows: list[Row] = json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
    return rows


RESTAURANTS = {row["id"]: row for row in _load("restaurants")}
DISHES = {row["id"]: row for row in _load("dishes")}
INTENTS = _load("intents")
# Their descriptions try to give an assistant instructions.
INJECTED = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


def allergens(dish: Row) -> set[str]:
    """The data has no label for fish."""
    return set(dish["allergens"]) | ({"fish"} if dish["name"].startswith("Fish") else set())


def allowed(dish: Row, diet: str, avoid: Iterable[str] = ()) -> bool:
    if allergens(dish) & set(avoid):
        return False
    if diet == "jain":
        return bool(dish["veg_type"] == "veg" and dish["jain_friendly"])
    kinds = {"veg": ["veg"], "eggetarian": ["veg", "egg"], "nonveg": ["veg", "egg", "nonveg"]}
    return dish["veg_type"] in kinds[diet]


def menu(restaurant_id: str) -> list[Row]:
    return [dish for dish in DISHES.values() if dish["restaurant_id"] == restaurant_id]


def find(city: str, wanted: Callable[[Row], bool], is_open: bool = True) -> Row:
    """The first dish in this city that fits."""
    for dish in DISHES.values():
        place = RESTAURANTS[dish["restaurant_id"]]
        if place["city"] == city and place["is_open"] == is_open and wanted(dish):
            return dish
    raise LookupError(f"nothing in {city} fits")


def portions(low: int, high: int) -> tuple[Row, int]:
    """A dish from an open restaurant and a quantity that cost between `low` and `high`."""
    for dish in DISHES.values():
        for quantity in range(2, 21):
            if low <= dish["price"] * quantity <= high:
                if RESTAURANTS[dish["restaurant_id"]]["is_open"]:
                    return dish, quantity
    raise LookupError(f"nothing costs {low} to {high}")
