"""A user's name, food rules, budget, phone and way to pay.

The address is changed in services/addresses.py."""

from typing import Annotated, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    model_validator,
)
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Profile
from app.domain.guardrails import EatingRules
from app.domain.places import CITY_CENTRE, find_place
from app.domain.profile_words import parse_allergens, parse_city, parse_diet, parse_phone
from app.domain.vocabulary import Allergen, City, Diet, PaymentMethod, ReplyLanguage
from app.services.demo import refuse_for_demo
from app.services.errors import NotFoundError

DietWord = Annotated[
    Diet, BeforeValidator(lambda value: parse_diet(value) if isinstance(value, str) else value)
]
CityWord = Annotated[
    City, BeforeValidator(lambda value: parse_city(value) if isinstance(value, str) else value)
]
# Letters, digits, spaces, _ and -. Unknown allergens are repeated in our own messages, so
# they must not be able to carry sentences or markup.
AllergenWord = Annotated[str, Field(max_length=40, pattern=r"^[\w \-]*$")]
# Whole rupees. The upper limit only keeps typing mistakes out of the database.
Rupees = Annotated[int, Field(gt=0, le=1_000_000)]


def _one_line(text: str) -> str:
    """Trim, and turn line breaks into spaces."""
    line = " ".join(text.split())
    if not line:
        raise ValueError("Must not be empty")
    return line


OneLine = Annotated[str, AfterValidator(_one_line)]
DisplayName = Annotated[OneLine, Field(max_length=60)]
Phone = Annotated[str | None, Field(max_length=30), AfterValidator(lambda v: v and parse_phone(v))]


MAX_ALLERGENS = 20
type AllergenWords = Annotated[list[AllergenWord], Field(max_length=MAX_ALLERGENS)]


class Preferences(BaseModel):
    # A field that we do not know is refused. Somebody who sends "allergy" must not get a profile
    # without one.
    model_config = ConfigDict(extra="forbid")

    diet: DietWord
    allergens: AllergenWords = []
    budget: Rupees | None = None


class FoodRules(Preferences):
    city: CityWord


class EvalRules(FoodRules):
    """What the token endpoint for automated tests takes."""

    allergies: Annotated[
        AllergenWords, Field(description="Another name for `allergens`. Both are used.")
    ] = []

    @model_validator(mode="after")
    def check_both_names(self) -> Self:
        if len(self.allergens) + len(self.allergies) > MAX_ALLERGENS:
            raise ValueError(f"Send at most {MAX_ALLERGENS} allergens.")
        return self

    def food_rules(self) -> FoodRules:
        allergens = [*self.allergens, *self.allergies]
        return FoodRules(diet=self.diet, allergens=allergens, budget=self.budget, city=self.city)


class PlaceInput(BaseModel):
    city: CityWord
    locality: str = CITY_CENTRE
    address_line: Annotated[OneLine, Field(max_length=200)]

    @model_validator(mode="after")
    def check_locality(self) -> Self:
        find_place(self.city, self.locality)
        return self


class ProfileInput(FoodRules, PlaceInput):
    """What sign-up asks for."""

    display_name: DisplayName


class ProfileChange(Preferences):
    """Replaces everything except the address. An address sent here is refused, not ignored."""

    display_name: DisplayName
    phone: Phone = None
    payment_preference: PaymentMethod = PaymentMethod.PAY_ON_DELIVERY


class ProfileView(BaseModel):
    """Genie reads this one, so the phone number must stay out of it."""

    display_name: str
    diet: Diet
    allergens: list[str]
    # Allergens the menu data does not track. Dishes cannot be checked for these.
    unverified_allergens: list[str]
    budget: int | None
    city: City
    locality: str
    address_line: str
    reply_language: ReplyLanguage


class AccountProfile(ProfileView):
    """What the user sees on their own account page."""

    phone: str | None
    payment_preference: PaymentMethod


def allergens_of(profile: Profile) -> tuple[list[Allergen], list[str]]:
    """Read again on every use, not only when they are saved. A profile from before 27 December can
    hold "peanut butter" as a word that nobody could check."""
    return parse_allergens([*profile.allergens, *profile.unverified_allergens])


def apply_preferences(profile: Profile, data: Preferences) -> None:
    profile.diet = data.diet
    known, unverified = parse_allergens(data.allergens)
    profile.allergens, profile.unverified_allergens = list(known), unverified
    profile.budget_paise = data.budget * 100 if data.budget else None


def to_view(profile: Profile) -> ProfileView:
    allergens, unverified = allergens_of(profile)
    return ProfileView(
        display_name=profile.display_name,
        diet=Diet(profile.diet),
        allergens=list(allergens),
        unverified_allergens=unverified,
        budget=profile.budget_paise // 100 if profile.budget_paise else None,
        city=City(profile.city),
        locality=profile.locality,
        address_line=profile.address_line,
        reply_language=ReplyLanguage(profile.reply_language),
    )


def to_account_view(profile: Profile) -> AccountProfile:
    return AccountProfile(
        **to_view(profile).model_dump(),
        phone=profile.phone,
        payment_preference=PaymentMethod(profile.payment_preference),
    )


def eating_rules(profile: Profile) -> EatingRules:
    allergens, unverified = allergens_of(profile)
    return EatingRules(Diet(profile.diet), frozenset(allergens), frozenset(unverified))


async def load_profile(session: AsyncSession, user_id: UUID, lock: bool = False) -> Profile:
    profile = await session.get(Profile, user_id, with_for_update=lock)
    if profile is None:
        raise NotFoundError("Profile not found.")
    return profile


async def get_profile(database: Database, user_id: UUID) -> ProfileView:
    async with database.for_user(user_id) as session:
        return to_view(await load_profile(session, user_id))


async def update_profile(database: Database, user_id: UUID, data: ProfileChange) -> AccountProfile:
    async with database.for_user(user_id) as session:
        await refuse_for_demo(session, user_id)
        profile = await load_profile(session, user_id)
        apply_preferences(profile, data)
        profile.display_name = data.display_name
        profile.phone = data.phone
        profile.payment_preference = data.payment_preference
        await session.flush()
        return to_account_view(profile)


class LanguageChange(BaseModel):
    """On its own, because it is chosen next to the message box and not on the account page."""

    reply_language: ReplyLanguage


async def set_reply_language(database: Database, user_id: UUID, data: LanguageChange) -> None:
    async with database.for_user(user_id) as session:
        await refuse_for_demo(session, user_id)
        (await load_profile(session, user_id)).reply_language = data.reply_language
