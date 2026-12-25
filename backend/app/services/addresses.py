"""The address book.

One address is always in use, and `profiles` keeps a copy of it, because search, the cart and
checkout read it there. Only `put_in_use` writes that copy, so the two cannot differ.
"""

from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import Address, Profile
from app.domain.places import find_place
from app.domain.vocabulary import City
from app.services.demo import refuse_for_demo
from app.services.errors import AddressInUseError, InvalidArgumentError, NotFoundError
from app.services.profiles import OneLine, PlaceInput, load_profile

MAX_ADDRESSES = 10
FIRST_LABEL = "Home"


class AddressInput(PlaceInput):
    label: Annotated[OneLine, Field(max_length=30)]


class AddressView(BaseModel):
    id: UUID
    label: str
    address_line: str
    locality: str
    city: City
    # The one in use: food is delivered here.
    is_default: bool


def _write(address: Address, data: PlaceInput) -> None:
    place = find_place(data.city, data.locality)
    address.address_line = data.address_line
    address.locality, address.city = data.locality, data.city
    address.lat, address.lng = place.lat, place.lng


def first_address(user_id: UUID, data: PlaceInput) -> Address:
    address = Address(id=uuid4(), user_id=user_id, label=FIRST_LABEL)
    _write(address, data)
    return address


def put_in_use(profile: Profile, address: Address) -> None:
    profile.address_id = address.id
    profile.address_line = address.address_line
    profile.locality, profile.city = address.locality, address.city
    profile.lat, profile.lng = address.lat, address.lng


async def _open_book(session: AsyncSession, user_id: UUID) -> Profile:
    """The user's profile, locked, so that two changes at the same moment follow each other."""
    profile = await load_profile(session, user_id, lock=True)
    if profile.address_id is None:
        # The version before the address book created this user.
        address = first_address(user_id, PlaceInput.model_validate(profile, from_attributes=True))
        session.add(address)
        await session.flush()
        put_in_use(profile, address)
        await session.flush()
    return profile


async def _open_to_change(session: AsyncSession, user_id: UUID) -> Profile:
    await refuse_for_demo(session, user_id)
    return await _open_book(session, user_id)


async def _find(session: AsyncSession, user_id: UUID, address_id: UUID) -> Address:
    address = await session.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    )
    if address is None:
        raise NotFoundError("Address not found.")
    return address


def _view(address: Address, profile: Profile) -> AddressView:
    return AddressView(
        id=address.id,
        label=address.label,
        address_line=address.address_line,
        locality=address.locality,
        city=City(address.city),
        is_default=address.id == profile.address_id,
    )


async def list_addresses(database: Database, user_id: UUID) -> list[AddressView]:
    async with database.for_user(user_id) as session:
        profile = await _open_book(session, user_id)
        rows = await session.scalars(
            select(Address)
            .where(Address.user_id == user_id)
            .order_by(Address.created_at, Address.id)
        )
        return [_view(row, profile) for row in rows]


async def add_address(database: Database, user_id: UUID, data: AddressInput) -> AddressView:
    """Adding an address does not change where food goes."""
    async with database.for_user(user_id) as session:
        profile = await _open_to_change(session, user_id)
        count = await session.scalar(select(func.count()).where(Address.user_id == user_id))
        if count is not None and count >= MAX_ADDRESSES:
            raise InvalidArgumentError(
                f"You already have {MAX_ADDRESSES} addresses.", "Delete one first."
            )
        address = Address(id=uuid4(), user_id=user_id, label=data.label)
        _write(address, data)
        session.add(address)
        await session.flush()
        return _view(address, profile)


async def change_address(
    database: Database, user_id: UUID, address_id: UUID, data: AddressInput
) -> AddressView:
    async with database.for_user(user_id) as session:
        profile = await _open_to_change(session, user_id)
        address = await _find(session, user_id, address_id)
        address.label = data.label
        _write(address, data)
        if address.id == profile.address_id:
            put_in_use(profile, address)
        await session.flush()
        return _view(address, profile)


async def use_address(database: Database, user_id: UUID, address_id: UUID) -> AddressView:
    async with database.for_user(user_id) as session:
        profile = await _open_to_change(session, user_id)
        address = await _find(session, user_id, address_id)
        put_in_use(profile, address)
        await session.flush()
        return _view(address, profile)


async def delete_address(database: Database, user_id: UUID, address_id: UUID) -> None:
    """The address in use stays, so one always remains and food never goes somewhere else
    without the user choosing it."""
    async with database.for_user(user_id) as session:
        profile = await _open_to_change(session, user_id)
        address = await _find(session, user_id, address_id)
        if address.id == profile.address_id:
            raise AddressInUseError(
                "Food is delivered to this address, so it cannot be deleted.",
                "Choose another address first.",
            )
        await session.delete(address)
