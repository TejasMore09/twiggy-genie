"""The address book, over HTTP and as search and checkout see it."""

from typing import Any
from uuid import UUID, uuid4

import anyio
import httpx2
import pytest
from sqlalchemy import select

from app.db.engine import Database
from app.db.models import Address, Profile, User
from app.services import addresses
from app.services.addresses import MAX_ADDRESSES, AddressInput
from app.services.checkout import place_order, preview_order
from app.services.errors import CartChangedError, InvalidArgumentError
from tests.test_accounts import new_email, sign_up
from tests.test_cart import change
from tests.test_catalog import user
from tests.test_checkout import DOSA
from tests.test_tokens import create_token

pytestmark = pytest.mark.anyio

OFFICE = {
    "label": "Office",
    "address_line": "4th floor, 80 Feet Road",
    "locality": "Koramangala",
    "city": "Bengaluru",
}
COPIED = ("address_line", "locality", "city", "lat", "lng")


async def add(client: httpx2.AsyncClient, **fields: Any) -> dict[str, Any]:
    reply = await client.post("/api/addresses", json=OFFICE | fields)
    assert reply.status_code == 201, reply.text
    added: dict[str, Any] = reply.json()
    return added


async def book(client: httpx2.AsyncClient) -> list[tuple[str, bool]]:
    reply = await client.get("/api/addresses")
    return [(address["label"], address["is_default"]) for address in reply.json()]


async def check_the_copy(client: httpx2.AsyncClient, database: Database) -> str:
    """The profile holds exactly the address in use. Returns its line."""
    email = (await client.get("/api/me")).json()["email"]
    async with database.without_user() as session:
        user_id = (await session.scalars(select(User.id).where(User.email == email))).one()
    async with database.for_user(user_id) as session:
        profile = await session.get_one(Profile, user_id)
        address = await session.get_one(Address, profile.address_id)
        for field in COPIED:
            assert getattr(profile, field) == getattr(address, field), field
        return profile.address_line


async def test_sign_up_starts_the_address_book(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await sign_up(client, new_email())
    [home] = (await client.get("/api/addresses")).json()
    del home["id"]
    assert home == {
        "label": "Home",
        "address_line": "12, 100 Feet Road",
        "locality": "Indiranagar",
        "city": "Bengaluru",
        "is_default": True,
    }
    await check_the_copy(client, database)


async def test_food_goes_only_to_the_address_the_user_chose(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await sign_up(client, new_email())
    office = await add(client)
    assert await book(client) == [("Home", True), ("Office", False)]
    assert await check_the_copy(client, database) == "12, 100 Feet Road"

    used = (await client.post(f"/api/addresses/{office['id']}/use")).json()
    assert used == office | {"is_default": True}
    assert await book(client) == [("Home", False), ("Office", True)]
    assert await check_the_copy(client, database) == OFFICE["address_line"]


async def test_a_change_reaches_the_profile_only_if_the_address_is_in_use(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await sign_up(client, new_email())
    home = (await client.get("/api/addresses")).json()[0]
    office = await add(client)
    other = OFFICE | {"address_line": "Somewhere else"}
    assert (await client.put(f"/api/addresses/{office['id']}", json=other)).is_success
    assert await check_the_copy(client, database) == "12, 100 Feet Road"

    moved = {"label": "Flat", "address_line": "9 Hill Road", "locality": "Bandra", "city": "Mumbai"}
    reply = await client.put(f"/api/addresses/{home['id']}", json=moved)
    assert reply.json() == moved | {"id": home["id"], "is_default": True}
    assert await check_the_copy(client, database) == "9 Hill Road"
    assert (await client.get("/api/me")).json()["profile"]["city"] == "Mumbai"


async def test_the_address_in_use_cannot_be_deleted(client: httpx2.AsyncClient) -> None:
    """So the last one cannot be deleted either."""
    await sign_up(client, new_email())
    home = (await client.get("/api/addresses")).json()[0]
    office = await add(client)
    for _ in range(2):
        reply = await client.delete(f"/api/addresses/{home['id']}")
        assert (reply.status_code, reply.json()["code"]) == (409, "ADDRESS_IN_USE")
        await client.delete(f"/api/addresses/{office['id']}")
        assert await book(client) == [("Home", True)]


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"label": " "}, "label: Must not be empty"),
        ({"label": "x" * 31}, "label"),
        ({"address_line": "\n"}, "address_line: Must not be empty"),
        ({"locality": "Bandra"}, "Unknown locality in Bengaluru"),
        ({"city": "Kolkata"}, "Use one of: Bengaluru"),
    ],
)
async def test_a_bad_address_is_explained(
    client: httpx2.AsyncClient, fields: dict[str, Any], message: str
) -> None:
    await sign_up(client, new_email())
    reply = await client.post("/api/addresses", json=OFFICE | fields)
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")
    assert message in reply.json()["message"]


async def test_the_limit_holds_for_two_requests_at_the_same_moment(database: Database) -> None:
    user_id = await user(database)
    office = AddressInput.model_validate(OFFICE)
    results: list[str] = []

    async def add_one() -> None:
        try:
            await addresses.add_address(database, user_id, office)
            results.append("added")
        except InvalidArgumentError:
            results.append("refused")

    # One address is there from the start, so one more fits after these.
    for _ in range(MAX_ADDRESSES - 2):
        await add_one()
    results.clear()
    async with anyio.create_task_group() as tasks:
        async with database.for_user(user_id) as session:
            # The first request has added the last one, but is not finished yet.
            await addresses._open_book(session, user_id)
            session.add(addresses.first_address(user_id, office))
            await session.flush()
            tasks.start_soon(add_one)
            await anyio.sleep(0.3)
            assert results == [], "the second request must wait"
    assert results == ["refused"]
    assert len(await addresses.list_addresses(database, user_id)) == MAX_ADDRESSES


async def test_a_user_of_the_version_before_gets_an_address_book(database: Database) -> None:
    """While a new version starts, the old one can still create a profile without one."""
    user_id = await user(database)
    for _ in range(2):
        [address] = await addresses.list_addresses(database, user_id)
        assert (address.label, address.address_line, address.is_default) == (
            "Home",
            "MG Road",
            True,
        )


async def test_an_order_is_not_sent_to_an_address_the_user_did_not_see(database: Database) -> None:
    user_id = await user(database)
    await change(database, user_id, DOSA)
    preview = await preview_order(database, user_id)
    office = await addresses.add_address(database, user_id, AddressInput.model_validate(OFFICE))
    await addresses.use_address(database, user_id, office.id)
    with pytest.raises(CartChangedError):
        await place_order(database, user_id, preview.confirmation_id, sim_speed=1)
    again = await preview_order(database, user_id)
    assert again.delivery_address.address_line == OFFICE["address_line"]


async def test_an_assistant_cannot_see_or_change_the_addresses(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    office = f"/api/addresses/{(await add(client))['id']}"
    headers = {"Authorization": f"Bearer {(await create_token(client))['token']}"}
    client.cookies.clear()
    for method, path in (
        ("GET", "/api/addresses"),
        ("POST", "/api/addresses"),
        ("PUT", office),
        ("DELETE", office),
        ("POST", f"{office}/use"),
    ):
        reply = await client.request(method, path, json=OFFICE, headers=headers)
        assert reply.status_code == 401, (method, path)


async def test_an_unknown_address_is_not_found(database: Database) -> None:
    user_id: UUID = await user(database)
    with pytest.raises(Exception, match="Address not found"):
        await addresses.use_address(database, user_id, uuid4())
