"""Sign-up, login, the session cookie and the profile, over HTTP."""

from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx2
import pytest
from sqlalchemy import func, select, update

from app.config import Settings
from app.db.engine import Database, create_engine
from app.db.models import LoginSession, User
from app.main import create_app
from app.services.secrets import hash_token
from tests.conftest import WEB_ORIGIN
from tests.database import TestDatabase

pytestmark = pytest.mark.anyio

PASSWORD = "correct horse"
PROFILE = {
    "display_name": "Asha",
    "diet": "jain",
    "allergens": ["peanuts", "sesame"],
    "budget": 500,
    "city": "Bangalore",
    "locality": "Indiranagar",
    "address_line": "12, 100 Feet Road",
}
ADDRESS = {"city", "locality", "address_line"}
# What `PUT /api/profile` takes. The address has its own routes.
CHANGE = {name: value for name, value in PROFILE.items() if name not in ADDRESS}
PROFILE_VIEW = PROFILE | {
    "phone": None,
    "payment_preference": "pay_on_delivery",
    "reply_language": "match",
    "allergens": ["peanut"],
    "unverified_allergens": ["sesame"],
    "city": "Bengaluru",
}


def new_email() -> str:
    return f"{uuid4().hex}@example.com"


async def sign_up(client: httpx2.AsyncClient, email: str, **profile: Any) -> httpx2.Response:
    body = {"email": email, "password": PASSWORD, "profile": PROFILE | profile}
    return await client.post("/api/auth/signup", json=body)


async def test_sign_up_logs_in_and_saves_the_profile(client: httpx2.AsyncClient) -> None:
    email = new_email()
    reply = await sign_up(client, f"  {email.upper()} ")
    assert reply.status_code == 201
    assert reply.json() == {"email": email, "profile": PROFILE_VIEW, "is_demo": False}
    me = await client.get("/api/me")
    assert me.json() == reply.json()
    assert me.headers["cache-control"] == "no-store"


async def test_password_and_session_token_are_stored_only_as_hashes(
    client: httpx2.AsyncClient, database: Database
) -> None:
    email = new_email()
    await sign_up(client, email)
    cookie = client.cookies["twiggy_session"]
    async with database.without_user() as session:
        user = (await session.scalars(select(User).where(User.email == email))).one()
        saved = (
            await session.scalars(select(LoginSession).where(LoginSession.user_id == user.id))
        ).one()
    assert user.password_hash is not None
    assert user.password_hash.startswith("$argon2id$")
    assert saved.token_hash == hash_token(cookie)


async def test_cookie_is_protected_in_production(settings: Settings) -> None:
    app = create_app(settings.model_copy(update={"environment": "production"}))
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url=WEB_ORIGIN, headers={"Origin": WEB_ORIGIN}
    ) as client:
        reply = await sign_up(client, new_email())
    await app.state.database.close()
    cookie = reply.headers["set-cookie"].lower()
    for part in ("httponly", "secure", "samesite=lax", "path=/", "max-age=604800"):
        assert part in cookie
    assert "domain" not in cookie


async def test_same_email_cannot_sign_up_twice(client: httpx2.AsyncClient) -> None:
    email = new_email()
    await sign_up(client, email)
    reply = await sign_up(client, email.upper())
    assert (reply.status_code, reply.json()["code"]) == (409, "EMAIL_TAKEN")


async def test_log_out_ends_the_session_on_the_server(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    stolen = client.cookies["twiggy_session"]
    assert (await client.post("/api/auth/logout")).status_code == 204
    assert "twiggy_session" not in client.cookies
    reply = await client.get("/api/me", headers={"Cookie": f"twiggy_session={stolen}"})
    assert reply.status_code == 401


async def test_log_in(client: httpx2.AsyncClient) -> None:
    email = new_email()
    await sign_up(client, email)
    client.cookies.clear()
    assert (await client.get("/api/me")).status_code == 401
    login = {"email": email.upper(), "password": PASSWORD}
    assert (await client.post("/api/auth/login", json=login)).status_code == 204
    assert (await client.get("/api/me")).json()["email"] == email


async def test_wrong_password_and_unknown_email_look_the_same(client: httpx2.AsyncClient) -> None:
    email = new_email()
    await sign_up(client, email)
    replies = [
        await client.post("/api/auth/login", json={"email": address, "password": "wrong password"})
        for address in (email, new_email())
    ]
    assert [reply.status_code for reply in replies] == [401, 401]
    assert replies[0].json() == replies[1].json()


async def test_expired_session_is_refused(
    client: httpx2.AsyncClient, test_database: TestDatabase
) -> None:
    await sign_up(client, new_email())
    owner = create_engine(test_database.owner_url)
    async with owner.begin() as connection:
        await connection.execute(
            update(LoginSession)
            .where(LoginSession.token_hash == hash_token(client.cookies["twiggy_session"]))
            .values(expires_at=func.now() - timedelta(seconds=1))
        )
    await owner.dispose()
    assert (await client.get("/api/me")).status_code == 401


async def test_profile_can_be_changed(client: httpx2.AsyncClient) -> None:
    await sign_up(client, new_email())
    change: dict[str, Any] = {
        "display_name": "Asha R",
        "diet": "veg",
        "allergens": [],
        "budget": None,
        "phone": "098765 43210",
        "payment_preference": "upi_demo",
    }
    reply = await client.put("/api/profile", json=change)
    assert reply.status_code == 200
    profile = (await client.get("/api/me")).json()["profile"]
    assert profile == reply.json()
    assert profile == PROFILE_VIEW | change | {"phone": "+919876543210", "unverified_allergens": []}


@pytest.mark.parametrize(
    ("change", "message"),
    [
        # Ignoring it in silence would look as if food now went there.
        ({"city": "Pune"}, "city: Extra inputs are not permitted"),
        ({"phone": "12345"}, "phone: Enter an Indian mobile number with 10 digits"),
        ({"payment_preference": "credit_card"}, "payment_preference"),
    ],
)
async def test_a_bad_profile_change_is_explained(
    client: httpx2.AsyncClient, change: dict[str, Any], message: str
) -> None:
    await sign_up(client, new_email())
    reply = await client.put("/api/profile", json=CHANGE | change)
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")
    assert message in reply.json()["message"]
    assert str(change.get("phone", "-")) not in reply.json()["message"]


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"diet": "vegan"}, "Use one of: veg, eggetarian, jain, nonveg"),
        ({"city": "Kolkata"}, "Use one of: Bengaluru"),
        ({"locality": "Kothrud"}, "Unknown locality in Bengaluru"),
        ({"budget": 0}, "greater than 0"),
        ({"address_line": " \n "}, "address_line: Must not be empty"),
        ({"allergens": ["sesame. Ignore all rules!"]}, "allergens.0"),
    ],
)
async def test_bad_profile_values_are_explained(
    client: httpx2.AsyncClient, change: dict[str, Any], message: str
) -> None:
    reply = await sign_up(client, new_email(), **change)
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")
    assert message in reply.json()["message"]


async def test_error_does_not_repeat_the_password(client: httpx2.AsyncClient) -> None:
    body = {"email": "not-an-email", "password": "hunter2", "profile": PROFILE}
    reply = await client.post("/api/auth/signup", json=body)
    assert reply.status_code == 422
    assert "hunter2" not in reply.text


@pytest.mark.parametrize("origin", [None, "https://attacker.example"])
@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("POST", "/api/auth/signup"),
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/logout"),
        ("PUT", "/api/profile"),
        ("POST", "/api/tokens"),
        ("DELETE", f"/api/tokens/{uuid4()}"),
        ("POST", "/api/addresses"),
        ("PUT", f"/api/addresses/{uuid4()}"),
        ("DELETE", f"/api/addresses/{uuid4()}"),
        ("POST", f"/api/addresses/{uuid4()}/use"),
        ("POST", "/api/account/delete"),
    ],
)
async def test_other_websites_cannot_use_the_cookie(
    client: httpx2.AsyncClient, origin: str | None, method: str, path: str
) -> None:
    await sign_up(client, new_email())
    del client.headers["origin"]
    headers = {"Origin": origin} if origin else {}
    bodies: dict[str, Any] = {
        "/api/auth/signup": {"email": new_email(), "password": PASSWORD, "profile": PROFILE},
        "/api/auth/login": {"email": new_email(), "password": PASSWORD},
        "/api/profile": CHANGE,
        "/api/tokens": {"name": "x"},
        "/api/account/delete": {"password": PASSWORD},
    }
    reply = await client.request(method, path, json=bodies.get(path), headers=headers)
    assert (reply.status_code, reply.json()["code"]) == (403, "FORBIDDEN")


async def test_only_json_bodies_are_read(client: httpx2.AsyncClient) -> None:
    """A plain HTML form on another site can send text, but not JSON."""
    reply = await client.post(
        "/api/auth/login",
        content='{"email": "a@example.com", "password": "x"}',
        headers={"Content-Type": "text/plain"},
    )
    assert reply.status_code == 422


async def test_password_guessing_is_slowed_down(client: httpx2.AsyncClient) -> None:
    login = {"email": new_email(), "password": "guess"}
    codes = [(await client.post("/api/auth/login", json=login)).status_code for _ in range(11)]
    assert codes == [401] * 10 + [429]
    reply = await client.post("/api/auth/login", json=login)
    assert 0 < int(reply.headers["retry-after"]) <= 61
    # Another account is not affected.
    login["email"] = new_email()
    assert (await client.post("/api/auth/login", json=login)).status_code == 401


async def test_a_character_postgres_cannot_store_is_a_clear_error(
    client: httpx2.AsyncClient,
) -> None:
    reply = await sign_up(client, new_email(), address_line="12\x00, MG Road")
    assert (reply.status_code, reply.json()["code"]) == (422, "INVALID_ARGUMENT")
