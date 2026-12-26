"""In which language Genie answers. Decided by code, so it does not change with the model."""

from typing import Literal

from app.agent.cards import CHIP_MESSAGES
from app.domain.hindi import is_hindi
from app.domain.vocabulary import ReplyLanguage

type Spoken = Literal[ReplyLanguage.ENGLISH, ReplyLanguage.HINGLISH]
# "Yes", "make it two" and "masala dosa" are the same in both languages.
SHORT = 3


def language_for(wanted: ReplyLanguage, message: str, before: Spoken) -> Spoken:
    """`before` is the language of the last answer. A button sends no message."""
    if wanted is not ReplyLanguage.MATCH:
        return wanted
    if is_hindi(message):
        return ReplyLanguage.HINGLISH
    if len(message.split()) <= SHORT or message in CHIP_MESSAGES:
        return before
    return ReplyLanguage.ENGLISH
