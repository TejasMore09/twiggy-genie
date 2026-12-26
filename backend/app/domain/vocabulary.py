"""The fixed words Twiggy uses. The database constraints and the API schemas both use these."""

from enum import StrEnum


class City(StrEnum):
    BENGALURU = "Bengaluru"
    CHENNAI = "Chennai"
    DELHI = "Delhi"
    HYDERABAD = "Hyderabad"
    MUMBAI = "Mumbai"
    PUNE = "Pune"


class Diet(StrEnum):
    """What a user eats."""

    VEG = "veg"
    EGGETARIAN = "eggetarian"
    JAIN = "jain"
    NONVEG = "nonveg"


class VegType(StrEnum):
    """What a dish is."""

    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class Allergen(StrEnum):
    """Allergens we can check. Anything else a user names is stored as unverified."""

    DAIRY = "dairy"
    EGG = "egg"
    FISH = "fish"
    GLUTEN = "gluten"
    PEANUT = "peanut"
    SHELLFISH = "shellfish"
    SOY = "soy"
    TREE_NUT = "tree_nut"


class ReplyLanguage(StrEnum):
    """What Genie answers in. Hinglish is Hindi in English letters."""

    MATCH = "match"  # Whatever the message is written in.
    HINGLISH = "hinglish"
    ENGLISH = "english"


class PaymentMethod(StrEnum):
    """Only a label on the order. Nothing is ever charged."""

    PAY_ON_DELIVERY = "pay_on_delivery"
    UPI_DEMO = "upi_demo"


class GroupStatus(StrEnum):
    """Of a group order. Only while it is open, friends can join and choose."""

    OPEN = "open"
    CLOSED = "closed"
    ORDERED = "ordered"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
