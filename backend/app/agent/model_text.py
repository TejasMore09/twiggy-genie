"""Checks what a model wrote before the user sees it. Only the node `chat` shows such a text.

There a model can only look things up, so every sentence in which it says that it changed, saved
or ordered something is wrong. A text that is not made of words is not shown either. The model
gets one more chance. After that, the user reads a sentence of our own.
"""

import re

from app.agent import texts
from app.agent.llm.wire import InvalidReplyError, Reply
from app.domain.roman import romanize

_DONE = (
    r"(?:placed|ordered|confirmed|cancell?ed|added|removed|rated|updated|changed|saved|set|"
    r"switched|swapped|replaced|noted|recorded|stored|deleted|cleared|applied|adjusted|modified|"
    r"marked|registered|corrected|edited|booked|submitted|made (?:the|that|this|your) \w+|"
    r"taken (?:out|off|care))"
)
_BETWEEN = r"(?: (?:just|now|already|also|successfully|gone ahead and|\w+ly))*"
_SAVED = r"(?:diet\w*|preferences?|profile|allerg\w+|address|settings?|budget|account)"
# It says so of itself.
_I_DID = re.compile(
    # "I have updated your diet", "I've now set it", "we removed the naan".
    rf"\b(?:i|we)(?:['\u2019]ve| have)?{_BETWEEN} {_DONE}\b"
    r"|\bi(?:['\u2019]ve| have) (?:just |now |already )?put\b"
    # The promise "I'll update your diet".
    r"|\bi(?:['\u2019]ll| will| am going to|['\u2019]m going to)(?: \w+)? "
    r"(?:update|change|save|set|store|record|edit)\b"
    # "Done!", "Updated your preference."
    r"|(?:^|[.!?]\s+)(?:all )?(?:done|updated|saved|changed|removed|added)\b"
    # "Maine order kar diya hai".
    r"|\b(?:add|place|cancel|confirm|book|order|remove|update|change|save|set|note|switch|delete)"
    r"\s+kar\s+(?:di|diya|diye|liya|li|chuk\w*)"
    r"|\b(?:daal|laga|hata|nikaal|nikal|badal|jod)\s+(?:di|diya|diye|gay\w*)\b",
    re.IGNORECASE,
)
# It says that it happened.
_IT_HAPPENED = re.compile(
    # "Your diet has been updated", "the changes were saved".
    rf"\b(?:has|have|was|were|is|are)(?: now)?(?: successfully)? been{_BETWEEN} {_DONE}\b"
    rf"|\b(?:was|were|is|are|got){_BETWEEN} (?:updated|changed|saved|added|removed|cancell?ed)\b"
    # "Your diet is now vegetarian".
    rf"|\b{_SAVED}\b[^.!?\n]{{0,40}}\b(?:is|are) now\b"
    # "Add ho gaya".
    r"|\b(?:add|place|cancel|confirm|book|order|remove|update|change|save|set|switch|delete)"
    r"\s+ho\s+(?:gay|chuk)\w*",
    re.IGNORECASE,
)
# What a model must not say about an order, true or not, because only the database knows.
_ORDER = r"\b(?:your|the|that|this|last|latest|aapka|apka|tumhara)\s+(?:[\w-]+\s+){0,2}order\b"
_HAPPENED = (
    r"(?:placed|confirmed|cancell?ed|accepted|prepar(?:ed|ing)|cook(?:ed|ing)|deliver(?:ed|y|ing)|"
    r"dispatched|on (?:its|the|your) way|arriv(?:e|es|ing|ed)|success\w*|ho gay[ai]|ho chuk[ai]|"
    r"raaste|raste|taiyar|tayyar)"
)
ORDER_CLAIM = re.compile(
    rf"{_ORDER}[^.!?\n]*\b{_HAPPENED}\b"
    r"|\b(?:has|have|been|was|is) (?:now |already |successfully )*(?:placed|confirmed)\b"
    r"|\b(?:is|are|it['\u2019]?s|now) on (?:its|the) way\b",
    re.IGNORECASE,
)
_MIN_CHARACTERS, _MIN_WORDS = 8, 2
_WORD = re.compile(r"[^\W\d_]{2,}")
# What belongs to the machinery of a model and not to a sentence.
_STRAY = re.compile(
    r"<\|?\w*\|?>|\|>|```|\ufffd|(?<!\w)_\w*|\{\s*['\"]|\w+\(\)|\b(?:tool_code|tool_call|functions\.)"
)
_FEWEST_LETTERS = 0.5
_FEWEST_WITH_VOWEL = 0.6


def is_garbled(text: str) -> bool:
    """ "_c" is no answer. A short one like "Yes, it is." is."""
    said = romanize(text).strip()
    found = _WORD.findall(said)
    if len(said) < _MIN_CHARACTERS or len(found) < _MIN_WORDS or _STRAY.search(said):
        return True
    solid = [character for character in said if not character.isspace()]
    letters = sum(character.isalnum() for character in solid)
    spoken = sum(bool(re.search(r"[aeiouy]", word, re.IGNORECASE)) for word in found)
    return letters < _FEWEST_LETTERS * len(solid) or spoken < _FEWEST_WITH_VOWEL * len(found)


def describes_an_order(text: str) -> bool:
    return bool(ORDER_CLAIM.search(romanize(text)))


def claims_an_action(text: str) -> bool:
    """ "Your order has been placed" is not meant: `chat` answers that with the real status."""
    said = romanize(text)
    happened = _IT_HAPPENED.search(said) and not describes_an_order(said)
    return bool(_I_DID.search(said) or happened)


def _truth(claim: str) -> str:
    if re.search(rf"\b{_SAVED}\b", claim, re.IGNORECASE):
        return texts.CANNOT_SAVE
    is_about_an_order = re.search(
        r"\b(?:order(?:s|ed)?|placed|confirmed|booked|cart)\b", romanize(claim), re.IGNORECASE
    )
    return texts.NOTHING_ORDERED if is_about_an_order else texts.NOTHING_CHANGED


class TextCheck:
    """For the answers of one turn. `instead` is what the user reads if the model fails twice."""

    def __init__(self) -> None:
        self.instead: str | None = None

    def __call__(self, reply: Reply) -> None:
        if reply.tool_calls and not reply.text.strip():
            return
        if claims_an_action(reply.text):
            problem = "You did not change, save or order anything, so do not say so."
            instead = _truth(reply.text)
        elif not reply.tool_calls and is_garbled(reply.text):
            problem = "That is not a readable answer. Write one or two complete sentences."
            instead = texts.LOST_FOR_WORDS
        else:
            self.instead = None
            return
        is_second = self.instead is not None
        self.instead = instead
        if not is_second:
            raise InvalidReplyError(problem)
