"""API tokens, and the token endpoint that automated tests use."""

import json
from datetime import timedelta
from typing import Any

import httpx2
import pytest
from sqlalchemy import func, update

from app.db.engine import create_engine
from app.db.models import ApiToken
from app.seed import DATA_DIR
from app.services.secrets import hash_token
from tests.database import TestDatabase
from tests.test_accounts import CHANGE, new_email, sign_up

pytestmark = pytest.mark.anyio


async def create_token(client: httpx2.AsyncClient) -> dict[str, Any]:
    reply = await client.post("/api/tokens", json={"name": "Claude"})
    assert reply.status_code == 201
    token: dict[str, Any] = reply.json()
    return token


async def me_with(client: httpx2.AsyncClient, token: str) -> httpx2.Response:
    client.cookies.clear()
    return await client.get("/api/me", headers={"Authorization": f"Bearer {token}"})


async def test_token_is_shown_once_and_identifies_its_user(client: httpx2.AsyncClient) -> None:
    email = new_email()
    await sign_up(client, email)
    created = await create_token(client)
    assert created["token"].startswith(created["prefix"])
    listed = (await client.get("/api/tokens")).json()
    assert [token["id"] for token in listed] == [created["id"]]
    assert "token" not in listed[0]
    assert (await me_with(client, created["token"])).json()["email"] == email


async def test_revoked_token_stops_working(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    created = await create_token(client)
    assert (await client.delete(f"/api/tokens/{created['id']}")).status_code == 204
    assert (await client.get("/api/tokens")).json() == []
    assert (await me_with(client, created["token"])).status_code == 401


async def test_expired_token_stops_working(
    client: httpx2.AsyncClient, test_database: TestDatabase
) -> None:
    await sign_up(client, new_email())
    token = (await create_token(client))["token"]
    owner = create_engine(test_database.owner_url)
    async with owner.begin() as connection:
        await connection.execute(
            update(ApiToken)
            .where(ApiToken.token_hash == hash_token(token))
            .values(expires_at=func.now() - timedelta(seconds=1))
        )
    await owner.dispose()
    assert (await me_with(client, token)).status_code == 401


async def test_number_of_tokens_is_limited(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    for _ in range(10):
        await create_token(client)
    reply = await client.post("/api/tokens", json={"name": "one more"})
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")


async def test_token_cannot_change_the_profile_or_make_tokens(client: httpx2.AsyncClient) -> None:
    """An assistant holds the token, so it must not be able to loosen the user's food rules."""
    await sign_up(client, new_email())
    token = (await create_token(client))["token"]
    client.cookies.clear()
    headers = {"Authorization": f"Bearer {token}"}
    assert (await client.put("/api/profile", json=CHANGE, headers=headers)).status_code == 401
    for method in ("GET", "POST"):
        reply = await client.request(method, "/api/tokens", json={"name": "x"}, headers=headers)
        assert reply.status_code == 401


async def eval_user(client: httpx2.AsyncClient, profile: dict[str, Any]) -> dict[str, Any]:
    # Automated tests are not browsers and send no Origin.
    client.headers.pop("origin", None)
    reply = await client.post("/api/eval/token", json=profile)
    assert reply.status_code == 200, reply.text
    assert set(reply.json()) == {"token"}
    saved: dict[str, Any] = (await me_with(client, reply.json()["token"])).json()["profile"]
    return saved


async def test_eval_token_follows_the_contract(client: httpx2.AsyncClient) -> None:
    profile = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}
    saved = await eval_user(client, profile)
    assert {key: saved[key] for key in profile} == profile
    assert saved["address_line"] == "City centre, Bengaluru"


async def test_eval_token_accepts_common_spellings(client: httpx2.AsyncClient) -> None:
    profile = {"diet": "non-veg", "allergens": ["nuts", "milk", "sesame"], "city": "bangalore"}
    saved = await eval_user(client, profile)
    assert saved["diet"] == "nonveg"
    assert saved["allergens"] == ["dairy", "peanut", "tree_nut"]
    assert saved["unverified_allergens"] == ["sesame"]
    assert saved["budget"] is None


async def test_eval_token_accepts_every_sample_profile(client: httpx2.AsyncClient) -> None:
    for number, intent in enumerate(json.loads((DATA_DIR / "intents.json").read_bytes())):
        # There are more of them than one address may create at once.
        client.headers["CF-Connecting-IP"] = f"203.0.113.{number // 20}"
        saved = await eval_user(client, intent["profile"])
        assert saved["allergens"] == sorted(intent["profile"]["allergens"])


async def test_eval_token_explains_a_bad_profile(client: httpx2.AsyncClient) -> None:
    reply = await client.post("/api/eval/token", json={"diet": "vegan", "city": "Kolkata"})
    assert reply.status_code == 422
    assert "nonveg" in reply.json()["message"]
    assert "Pune" in reply.json()["message"]


async def test_eval_token_is_limited_per_address(client: httpx2.AsyncClient) -> None:
    async def codes(address: str, count: int) -> list[int]:
        headers = {"CF-Connecting-IP": address}
        # An invalid body would not count, so use one that is valid but cheap.
        body = {"diet": "veg", "city": "Pune"}
        return [
            (await client.post("/api/eval/token", json=body, headers=headers)).status_code
            for _ in range(count)
        ]

    # Ten a minute, and up to thirty of them at once.
    assert await codes("203.0.113.1", 31) == [200] * 30 + [429]
    assert await codes("203.0.113.2", 1) == [200]
