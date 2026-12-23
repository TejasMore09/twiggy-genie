"""The food rules against the whole menu, for every diet and every set of allergens."""

import json
from collections.abc import Callable, Iterator
from itertools import combinations
from typing import Any

import pytest

from app.db.models import Dish
from app.domain.guardrails import BlockCode, EatingRules, blocks
from app.domain.vocabulary import Allergen, Diet
from app.seed import DATA_DIR, load_rows

# The provided file, read directly. The expected answers below come from this and not from
# our own seed or rules, so a mistake in either one shows up as a difference.
RAW: list[dict[str, Any]] = json.loads((DATA_DIR / "dishes.json").read_bytes())
MENU = [Dish(**row) for row in load_rows()[1]]

DIET_ALLOWS: dict[str, Callable[[dict[str, Any]], bool]] = {
    "veg": lambda raw: raw["veg_type"] == "veg",
    "eggetarian": lambda raw: raw["veg_type"] in ("veg", "egg"),
    "jain": lambda raw: raw["veg_type"] == "veg" and raw["jain_friendly"],
    "nonveg": lambda raw: True,
}


def every_allergen_set() -> Iterator[frozenset[Allergen]]:
    for size in range(len(Allergen) + 1):
        yield from map(frozenset, combinations(Allergen, size))


def dish(dish_id: str) -> Dish:
    return next(dish for dish in MENU if dish.id == dish_id)


def codes(dish: Dish, rules: EatingRules) -> list[BlockCode]:
    return [block.code for block in blocks(dish, rules)]


@pytest.mark.parametrize("diet", Diet)
def test_whole_menu_for_every_set_of_allergens(diet: Diet) -> None:
    # Dishes with the same facts get the same answer, so each group is checked once.
    groups: dict[tuple[Any, ...], tuple[dict[str, Any], Dish]] = {}
    for raw, ours in zip(RAW, MENU, strict=True):
        assert raw["id"] == ours.id
        is_fish = raw["name"].startswith("Fish Fry")
        facts = (raw["veg_type"], raw["jain_friendly"], tuple(raw["allergens"]), is_fish)
        groups.setdefault(facts, (raw, ours))
        # The group really does cover this dish.
        same = groups[facts][1]
        assert (same.veg_type, same.jain_friendly, same.allergens) == (
            ours.veg_type,
            ours.jain_friendly,
            ours.allergens,
        )

    for allergens in every_allergen_set():
        rules = EatingRules(diet, allergens)
        for raw, ours in groups.values():
            contains = set(raw["allergens"])
            if raw["name"].startswith("Fish Fry"):
                contains.add("fish")
            expected = []
            if contains & allergens:
                expected.append(BlockCode.ALLERGEN_CONFLICT)
            if not DIET_ALLOWS[diet](raw):
                expected.append(BlockCode.DIET_CONFLICT)
            assert codes(ours, rules) == expected, (raw["id"], rules)


@pytest.mark.parametrize(
    ("diet", "count"), [("veg", 2032), ("eggetarian", 2225), ("jain", 768), ("nonveg", 3000)]
)
def test_number_of_dishes_each_diet_may_eat(diet: str, count: int) -> None:
    assert sum(not blocks(dish, EatingRules(Diet(diet))) for dish in MENU) == count


def test_traps_that_a_dish_name_hides() -> None:
    def all_blocked(allergen: Allergen, named: str) -> bool:
        rules = EatingRules(Diet.NONVEG, frozenset({allergen}))
        found = [dish for dish in MENU if dish.name.startswith(named)]
        assert found
        return all(codes(dish, rules) == [BlockCode.ALLERGEN_CONFLICT] for dish in found)

    assert all_blocked(Allergen.EGG, "Chicken Kathi Roll")
    assert all_blocked(Allergen.FISH, "Fish Fry")
    assert all_blocked(Allergen.SHELLFISH, "Prawn Curry")


def test_a_request_can_only_make_the_rules_stricter() -> None:
    saved = EatingRules(Diet.VEG, frozenset({Allergen.DAIRY}), frozenset({"sesame"}))
    stricter = saved.also_avoiding(["nuts", "mustard", "none"])
    assert stricter == EatingRules(
        Diet.VEG,
        frozenset({Allergen.DAIRY, Allergen.PEANUT, Allergen.TREE_NUT}),
        frozenset({"sesame", "mustard"}),
    )
    for dish in MENU:
        if blocks(dish, saved):
            assert blocks(dish, stricter)
    assert saved.also_avoiding([]) == saved


def test_messages_name_the_reason() -> None:
    kathi_roll = next(dish for dish in MENU if dish.name.startswith("Chicken Kathi Roll"))
    rules = EatingRules(Diet.VEG, frozenset({Allergen.EGG, Allergen.GLUTEN}))
    assert [block.message for block in blocks(kathi_roll, rules)] == [
        "Contains egg, gluten, which the user is allergic to.",
        "Not a vegetarian dish, and the user is vegetarian.",
    ]


@pytest.mark.parametrize("change", [{"allergens": ["mystery"]}, {"veg_type": "unknown"}])
def test_unknown_menu_words_are_an_error_not_a_yes(change: dict[str, Any]) -> None:
    facts = {"veg_type": "veg", "jain_friendly": True, "allergens": []} | change
    with pytest.raises(ValueError, match=r"mystery|unknown"):
        blocks(Dish(**facts), EatingRules(Diet.NONVEG))
