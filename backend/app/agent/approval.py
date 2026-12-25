"""Did the user say yes? Decided by a list of words, never by a model.

Only a message that is entirely an approval counts. "Yes, but make it two" is a change and
"yes?" is a question, so neither of them orders anything. If a real yes is missed, Genie asks
for it once more, which costs a sentence. The other mistake would cost money.
"""

import re
import unicodedata

from app.domain.hindi import one_spelling

# Hindi words are written here as `one_spelling` writes them.
YES = frozenset(
    "yes yeah yep yup ok okay sure absolutely definitely confirm confirmed approve approved "
    "haan ji theek bilkul zaroor chalega 👍".split()
)
# Several words that only together mean yes.
YES_PHRASES = (
    "go ahead",
    "do it",
    "place it",
    "place the order",
    "place my order",
    "place order",
    "order it",
    "order kar do",
    "order kar dijiye",
    "order kar de",
    "order kar",
    "order karo",
    "kar do",
    "kar de",
    "kar dijiye",
    "bhej do",
    "bhej dijiye",
    "mangwa do",
    "mangwa lo",
    "sahi hai",
)
# These add nothing to a yes, and mean nothing without one. "Do" alone is missing on purpose: it
# is the Hindi word for two, and "do kar do" means "make it two".
POLITE = frozenset(
    "please pls it the my this order now hai na bhai yaar then and great perfect kar karo chalo "
    "accha".split()
)
NO = frozenset("no nope nah nahi na mat cancel stop dont ruko chhodo".split())
NO_PHRASES = (
    "do not",
    "not now",
    "leave it",
    "never mind",
    "nevermind",
    "rehne do",
    "forget it",
    "cancel kar do",
)
WITH_NO = frozenset(
    "thanks thank you please pls it the that my this order place karo kar karna now ji yaar bhai "
    "i want to chahiye kuch bhejo abhi chalo".split()
)
THANKS = frozenset("thanks thank thankyou thx thnx ty shukriya dhanyavad".split())
WITH_THANKS = frozenset(
    "you u a lot so much very many ton again genie for the that this your my help order food great "
    "good nice awesome perfect super cool ok okay ji bhai yaar bro bahut bohot badhiya mast "
    "👍".split()
)
CANCEL = re.compile(r"\bcancel(led|ling)?\b|\bradd\b")
NOT = frozenset("not dont nahi mat never without".split())


def plain(message: str) -> str:
    """Lower case, in one spelling, without punctuation. Only the question mark and the thumbs
    stay."""
    text = one_spelling(unicodedata.normalize("NFKC", message))
    # "don't" is one word, and a skin tone does not change what a thumb says.
    text = re.sub(r"['\u2019\U0001f3fb-\U0001f3ff\ufe0f]", "", text)
    # Everything that is not a letter, a digit or a sign with a meaning becomes a space.
    kept = [c if c in "👍👎?" or unicodedata.category(c)[0] in "LMN" else " " for c in text]
    return " ".join("".join(kept).split())


def _only(text: str, clear: frozenset[str], phrases: tuple[str, ...], rest: frozenset[str]) -> bool:
    """Is this made of nothing but these words, with at least one that is clear?"""
    padded, found = f" {text} ", False
    for phrase in phrases:
        if f" {phrase} " in padded:
            padded, found = padded.replace(f" {phrase} ", " "), True
    left = padded.split()
    return (found or any(word in clear for word in left)) and all(
        word in clear or word in rest for word in left
    )


def is_yes(message: str) -> bool:
    return _only(plain(message), YES, YES_PHRASES, POLITE)


def is_no(message: str) -> bool:
    """Less strict than a yes, because after a no nothing happens."""
    text = plain(message)
    return text == "👎" or (not is_yes(message) and _only(text, NO, NO_PHRASES, WITH_NO))


def is_thanks(message: str) -> bool:
    """Only thanks. "Thanks, where is my order?" is a question."""
    return _only(plain(message), THANKS, (), WITH_THANKS)


def begins_with_yes(message: str) -> bool:
    """For "yes, and make it three". Enough to change a cart, never enough to order. "Theek nahi
    hai" begins like a yes and means the opposite."""
    first, second, *_ = [*plain(message).split(), "", ""]
    return first in YES and second not in NOT


def wants_checkout(message: str) -> bool:
    """With no preview open, this shows one. It never orders."""
    phrases = (*YES_PHRASES, "check out")
    return _only(plain(message), frozenset({"checkout"}), phrases, POLITE)


def asks_to_cancel(message: str) -> bool:
    """The user's own word, so that no order is cancelled because a model misread a message."""
    text = plain(message)
    return bool(CANCEL.search(text)) and "?" not in text and not NOT & set(text.split())
