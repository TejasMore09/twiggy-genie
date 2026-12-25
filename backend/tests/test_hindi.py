"""One spelling for the Hindi words that people type in several ways."""

import pytest

from app.agent.approval import NO, NO_PHRASES, NOT, THANKS, YES, YES_PHRASES
from app.domain.hindi import one_spelling
from app.domain.profile_words import ALLERGEN_WORDS


@pytest.mark.parametrize(
    ("said", "ours"),
    [
        ("नहीं", "nahi"),
        ("NAHIN nhi nai", "nahi nahi nahi"),
        ("theek h", "theek hai"),
        ("krdo", "kar do"),
        # Two ways to type the same word: with a sign for the nose, and with a dot below.
        ("हाँ हां", "haan haan"),
        ("ज़्यादा ज्यादा", "zyada zyada"),
        ("\u095d \u0922\u093c", "\u0922 \u0922"),
        # Parts of other words, and words nobody listed, stay.
        ("Hot chai, हैलो", "hot chai, हैलो"),
        ("₹300 तक।", "₹300 tak।"),
    ],
)
def test_a_word_gets_our_spelling(said: str, ours: str) -> None:
    assert one_spelling(said) == ours
    assert one_spelling(ours) == ours


def test_the_lists_use_our_spelling() -> None:
    """A word that `one_spelling` changes would never be found in a list."""
    listed = [*YES, *YES_PHRASES, *NO, *NO_PHRASES, *NOT, *THANKS]
    listed += [word for words in ALLERGEN_WORDS.values() for word in words]
    assert [word for word in listed if one_spelling(word) != word] == []
