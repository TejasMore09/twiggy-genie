"""The accounts that the README offers to everybody."""

from collections.abc import Callable
from datetime import timedelta
from uuid import UUID

import anyio
import httpx2
import pytest
from sqlalchemy import select

from app.config import REPO_ROOT, Settings
from app.db.engine import Database
from app.db.models import User
from app.main import create_app
from app.services import cart
from app.services.cart import CartChange, change_cart, set_offer, view_cart
from app.services.checkout import preview_order
from app.services.clock import utc_now
from app.services.demo_logins import DEMO_PASSWORD, PROFILES, create_demo_logins
from app.services.errors import CartEmptyError
from tests.factories import create_user
from tests.test_accounts import new_email, sign_up

pytestmark = pytest.mark.anyio

DOSA = "D2114"  # 272 rupees, from R085, which has an offer for 449 rupees or more
OTHER_PLACE = "D0001"  # from R001
ADDRESS = {"label": "Office", "address_line": "1 A", "locality": "Adyar", "city": "Chennai"}


async def log_in(client: httpx2.AsyncClient, name: str) -> httpx2.Response:
    login = {"email": f"{name}@twiggy.example", "password": DEMO_PASSWORD}
    return await client.post("/api/auth/login", json=login)


async def test_they_work_and_a_restart_changes_nothing(
    client: httpx2.AsyncClient, database: Database
) -> None:
    await create_demo_logins(database)
    assert await create_demo_logins(database) == 0
    for name, profile in PROFILES.items():
        assert (await log_in(client, name)).status_code == 204
        saved = (await client.get("/api/me")).json()["profile"]
        assert (saved["diet"], saved["allergens"]) == (profile.diet, profile.allergens)
        assert (saved["budget"], saved["city"]) == (profile.budget, profile.city)


async def changes(client: httpx2.AsyncClient) -> dict[tuple[str, str], httpx2.Response]:
    """Tries everything that changes an account, by method and path."""
    [first] = (await client.get("/api/addresses")).json()
    one = f"/api/addresses/{first['id']}"
    bodies = {
        ("PUT", "/api/profile"): {"display_name": "Changed", "diet": "nonveg", "budget": 9000},
        ("PUT", "/api/profile/reply-language"): {"reply_language": "hinglish"},
        ("POST", "/api/addresses"): ADDRESS,
        ("PUT", one): ADDRESS,
        ("POST", f"{one}/use"): None,
        ("DELETE", one): None,
        ("POST", "/api/account/delete"): {"password": DEMO_PASSWORD},
    }
    return {
        (method, path.replace(first["id"], "{address_id}")): await client.request(
            method, path, json=body
        )
        for (method, path), body in bodies.items()
    }


@pytest.mark.parametrize("name", PROFILES)
async def test_nobody_can_change_or_delete_them(
    name: str, client: httpx2.AsyncClient, database: Database
) -> None:
    await create_demo_logins(database)
    await log_in(client, name)
    before = [(await client.get(path)).json() for path in ("/api/me", "/api/addresses")]
    for route, reply in (await changes(client)).items():
        assert (reply.status_code, reply.json()["code"]) == (403, "DEMO_ACCOUNT"), route
        assert "shared demo account" in reply.json()["message"]
        assert "Sign up for your own account" in reply.json()["hint"]
    after = [(await client.get(path)).json() for path in ("/api/me", "/api/addresses")]
    assert after == before


async def test_every_route_that_changes_an_account_is_tried(
    client: httpx2.AsyncClient, settings: Settings
) -> None:
    """And in an account of one's own none of them says that it is a demo."""
    await sign_up(client, new_email())
    tried = await changes(client)
    assert "DEMO_ACCOUNT" not in [
        reply.json()["code"] for reply in tried.values() if not reply.is_success
    ]
    parts = ("/api/profile", "/api/addresses", "/api/account")
    known = {
        (method.upper(), path)
        for path, methods in create_app(settings).openapi()["paths"].items()
        for method in methods
        if path.startswith(parts) and method != "get"
    }
    assert set(tried) == known


# --- A cart that somebody left behind ----------------------------------------------------

type Later = Callable[[int], None]


@pytest.fixture
def later(monkeypatch: pytest.MonkeyPatch) -> Later:
    """Moves the clock to so many minutes after now."""
    return lambda minutes: monkeypatch.setattr(
        cart, "utc_now", lambda: utc_now() + timedelta(minutes=minutes)
    )


async def demo_user(database: Database) -> UUID:
    """With two dosas and an offer in the cart, whatever an earlier test left there."""
    await create_demo_logins(database)
    async with database.without_user() as session:
        query = select(User.id).where(User.email == "veg@twiggy.example")
        user_id = (await session.scalars(query)).one()
    await fill(database, user_id)
    return user_id


async def fill(database: Database, user_id: UUID) -> None:
    dosas = CartChange(dish_id=DOSA, quantity=2, replace_cart=True)
    await change_cart(database, user_id, dosas)
    assert (await set_offer(database, user_id, "TWIGGY085")).discount > 0


async def dishes(database: Database, user_id: UUID) -> dict[str, int]:
    return {line.dish_id: line.quantity for line in (await view_cart(database, user_id)).items}


async def test_it_is_emptied_after_30_minutes(database: Database, later: Later) -> None:
    user_id = await demo_user(database)
    later(29)
    assert await dishes(database, user_id) == {DOSA: 2}
    later(31)
    view = await view_cart(database, user_id)
    assert (view.items, view.restaurant, view.offer, view.total) == ([], None, None, 0)
    # It is gone, and not only hidden for now.
    later(0)
    assert await dishes(database, user_id) == {}


async def test_the_next_visitor_can_start_anywhere(database: Database, later: Later) -> None:
    user_id = await demo_user(database)
    later(31)
    # Without emptying it first, this would ask to give up a cart of another restaurant.
    view = await change_cart(database, user_id, CartChange(dish_id=OTHER_PLACE))
    assert [(line.dish_id, line.quantity) for line in view.items] == [(OTHER_PLACE, 1)]
    later(60)
    assert await dishes(database, user_id) == {OTHER_PLACE: 1}


async def test_nobody_orders_what_someone_else_left(database: Database, later: Later) -> None:
    user_id = await demo_user(database)
    later(31)
    with pytest.raises(CartEmptyError):
        await preview_order(database, user_id)


async def test_a_preview_counts_as_use_and_a_look_does_not(
    database: Database, later: Later
) -> None:
    user_id = await demo_user(database)
    later(20)
    await preview_order(database, user_id)
    later(45)
    assert await dishes(database, user_id) == {DOSA: 2}
    later(51)
    assert await dishes(database, user_id) == {}


async def test_two_visitors_at_the_same_moment(database: Database, later: Later) -> None:
    """Whoever comes second must not empty the cart that the first one has just begun."""
    for _ in range(10):
        user_id = await demo_user(database)
        later(31)
        async with anyio.create_task_group() as group:
            group.start_soon(view_cart, database, user_id)
            group.start_soon(change_cart, database, user_id, CartChange(dish_id=OTHER_PLACE))
            group.start_soon(view_cart, database, user_id)
        assert await dishes(database, user_id) == {OTHER_PLACE: 1}
        later(0)


async def test_the_cart_of_everyone_else_stays(database: Database, later: Later) -> None:
    user_id = await create_user(database)
    await fill(database, user_id)
    later(60 * 24 * 30)
    assert await dishes(database, user_id) == {DOSA: 2}


def test_the_readme_names_them() -> None:
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert DEMO_PASSWORD in readme
    assert all(f"`{name}@twiggy.example`" in readme for name in PROFILES)
