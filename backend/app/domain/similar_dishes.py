"""What to offer to someone whose wish is not on any menu, such as a pizza.

The menus have 45 dishes in 8 cuisines. This table is a matter of taste and not of safety: the
dishes it leads to are checked against the user's rules like all others.
"""

from collections.abc import Iterable

from app.domain.menu_search import words

MAX_IDEAS = 4
# The words of a wish, and what to search for instead, the closest first.
_SIMILAR = {
    "chinese noodles manchurian schezwan momo ramen thai asian": ("rice", "street food"),
    "pizza burger sandwich pasta fries wrap italian": ("pav", "street food"),
    "roll": ("kathi roll", "street food"),
    "cheese chicken mutton meat lamb egg omelette kebab tikka": ("paneer",),
    "prawn shrimp crab fish": ("seafood",),
    "dal curry sabzi thali roti naan paratha rajma": ("north indian",),
    "biryani pulao": ("rice", "north indian"),
    "dosa idli vada uttapam upma sambar": ("south indian",),
    "salad soup bowl": ("healthy",),
    "cake pastry kulfi halwa ladoo icecream cream": ("dessert",),
    "chaat samosa pakora": ("street food",),
}
SIMILAR = {word: ideas for names, ideas in _SIMILAR.items() for word in words(names)}


def similar_to(wish: str) -> Iterable[str]:
    """The last word comes first, because it says what the dish is: a cheese pizza is a pizza."""
    ideas = [
        idea
        for name in reversed(wish.split())
        for word in words(name)
        for idea in SIMILAR.get(word, ())
    ]
    return list(dict.fromkeys(ideas))[:MAX_IDEAS]
