"""A user's diet, allergens, budget and address."""

from typing import Annotated
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Profile
from app.domain.guardrails import EatingRules
from app.domain.places import CITY_CENTRE, find_place
from app.domain.profile_words import parse_allergens, parse_city, parse_diet
from app.domain.vocabulary import Allergen, City, Diet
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


class FoodRules(BaseModel):
    diet: DietWord
    allergens: Annotated[list[AllergenWord], Field(max_length=20)] = []
    city: CityWord
    budget: Rupees | None = None


class ProfileInput(FoodRules):
    display_name: Annotated[OneLine, Field(max_length=60)]
    address_line: Annotated[OneLine, Field(max_length=200)]
    locality: str = CITY_CENTRE

    @model_validator(mode="after")
    def check_locality(self) -> "ProfileInput":
        find_place(self.city, self.locality)
        return self


class ProfileView(BaseModel):
    display_name: str
    diet: Diet
    allergens: list[str]
    # Allergens the menu data does not track. Dishes cannot be checked for these.
    unverified_allergens: list[str]
    budget: int | None
    city: City
    locality: str
    address_line: str


def apply_input(profile: Profile, data: ProfileInput) -> None:
    place = find_place(data.city, data.locality)
    profile.display_name = data.display_name
    profile.diet = data.diet
    known, unverified = parse_allergens(data.allergens)
    profile.allergens, profile.unverified_allergens = list(known), unverified
    profile.budget_paise = data.budget * 100 if data.budget else None
    profile.city = data.city
    profile.locality = data.locality
    profile.address_line = data.address_line
    profile.lat, profile.lng = place.lat, place.lng


def to_view(profile: Profile) -> ProfileView:
    return ProfileView(
        display_name=profile.display_name,
        diet=Diet(profile.diet),
        allergens=profile.allergens,
        unverified_allergens=profile.unverified_allergens,
        budget=profile.budget_paise // 100 if profile.budget_paise else None,
        city=City(profile.city),
        locality=profile.locality,
        address_line=profile.address_line,
    )


def eating_rules(profile: Profile) -> EatingRules:
    return EatingRules(
        Diet(profile.diet),
        frozenset(Allergen(word) for word in profile.allergens),
        frozenset(profile.unverified_allergens),
    )


async def load_profile(session: AsyncSession, user_id: UUID) -> Profile:
    profile = await session.get(Profile, user_id)
    if profile is None:
        raise NotFoundError("Profile not found.")
    return profile


async def get_profile(database: Database, user_id: UUID) -> ProfileView:
    async with database.for_user(user_id) as session:
        return to_view(await load_profile(session, user_id))


async def update_profile(database: Database, user_id: UUID, data: ProfileInput) -> ProfileView:
    async with database.for_user(user_id) as session:
        profile = await load_profile(session, user_id)
        apply_input(profile, data)
        await session.flush()
        return to_view(profile)
