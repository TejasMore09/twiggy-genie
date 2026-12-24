"""What Genie offers when a wish is on no menu, and which reasons it gives."""

import pytest

from app.domain.guardrails import main_reasons
from app.domain.menu_search import words
from app.domain.similar_dishes import MAX_IDEAS, SIMILAR, similar_to
from evals.dataset import DISHES, RESTAURANTS


def test_every_idea_is_on_a_menu() -> None:
    menu = [
        words(dish["name"]) | words(RESTAURANTS[dish["restaurant_id"]]["cuisine"])
        for dish in DISHES.values()
    ]
    for idea in {idea for ideas in SIMILAR.values() for idea in ideas}:
        assert any(words(idea) <= names for names in menu), idea


def test_the_last_word_says_what_it_is() -> None:
    assert similar_to("cheese pizza") == ["pav", "street food", "paneer"]
    assert similar_to("Pizzas") == similar_to("pizza") == ["pav", "street food"]
    assert similar_to("something unheard of") == similar_to("") == []
    assert len(list(similar_to("pizza noodles dal chicken salad"))) == MAX_IDEAS


@pytest.mark.parametrize(
    ("blocked", "reasons"),
    [
        ([], []),
        ([["soy"], ["soy", "meat"], ["soy", "meat"]], ["soy"]),
        ([["egg", "meat"], ["egg", "meat"]], ["egg"]),
        ([["soy"], ["meat"], ["soy"]], ["soy", "meat"]),
        # The common one is not enough, so it is not alone.
        ([["meat"], ["meat", "soy"], ["egg"]], ["meat", "egg"]),
        ([[], ["soy"]], ["soy"]),
    ],
)
def test_the_fewest_reasons_that_explain_everything(
    blocked: list[list[str]], reasons: list[str]
) -> None:
    assert main_reasons(blocked) == reasons
