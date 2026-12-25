"""The accounts that the README offers to everybody."""

import httpx2
import pytest

from app.config import REPO_ROOT
from app.db.engine import Database
from app.services.demo_logins import DEMO_PASSWORD, PROFILES, create_demo_logins

pytestmark = pytest.mark.anyio


async def test_they_work_and_a_restart_changes_nothing(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await create_demo_logins(database)
    for name, profile in PROFILES.items():
        login = {"email": f"{name}@twiggy.example", "password": DEMO_PASSWORD}
        assert (await client.post("/api/auth/login", json=login)).status_code == 204
        saved = (await client.get("/api/me")).json()["profile"]
        assert (saved["diet"], saved["allergens"]) == (profile.diet, profile.allergens)

    # What a visitor changed stays, because someone may be in the middle of an order.
    change = {"display_name": "Changed", "diet": "veg"}
    assert (await client.put("/api/profile", json=change)).is_success
    assert await create_demo_logins(database) == 0
    assert (await client.get("/api/me")).json()["profile"]["display_name"] == "Changed"


async def test_nobody_can_delete_them(client: httpx2.AsyncClient, database: Database) -> None:
    await create_demo_logins(database)
    login = {"email": "veg@twiggy.example", "password": DEMO_PASSWORD}
    await client.post("/api/auth/login", json=login)
    reply = await client.post("/api/account/delete", json={"password": DEMO_PASSWORD})
    assert (reply.status_code, reply.json()["code"]) == (403, "FORBIDDEN")
    assert (await client.get("/api/me")).is_success


def test_the_readme_names_them() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert DEMO_PASSWORD in readme
    assert all(f"`{name}@twiggy.example`" in readme for name in PROFILES)
