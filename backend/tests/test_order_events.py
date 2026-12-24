"""Live tracking: the stream of one order, from placing it to the end."""

import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx2
import pytest
from fastapi import routing
from mcp import Client
from sqlalchemy import event

from app.config import Settings
from app.db.engine import Database
from app.identity import acting_as
from app.main import SHUTDOWN_SECONDS
from app.mcp_server.server import create_mcp_server
from app.services import order_signal, orders
from app.services.clock import utc_now
from app.services.orders import OrderView, cancel_order, follow_order
from app.services.tokens import create_token
from evals.genie import read_events
from tests.test_catalog import user
from tests.test_chat import Site, site
from tests.test_orders import order_dosa

__all__ = ["site"]
pytestmark = pytest.mark.anyio

# The dosa takes 18 delivery minutes, so the whole order takes about a second.
FAST = 1000


async def statuses(database: Database, user_id: UUID, order: OrderView) -> list[str]:
    async with asyncio.timeout(10):
        return [view.status async for view in follow_order(database, user_id, order.id)]


async def test_every_step_arrives_at_its_time(database: Database) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id, sim_speed=FAST)
    queries = 0

    def count(*_: Any) -> None:
        nonlocal queries
        queries += 1

    engine = database._engine.sync_engine
    event.listen(engine, "begin", count)
    seen = []
    async with asyncio.timeout(10):
        async for view in follow_order(database, user_id, order.id):
            due = next(step.at for step in view.timeline if step.status == view.status)
            late = (asyncio.get_running_loop().time(), due)
            seen.append((view.status, view.can_cancel, late))
    event.remove(engine, "begin", count)
    assert [(status, can_cancel) for status, can_cancel, _ in seen] == [
        ("PLACED", True),
        ("ACCEPTED", True),
        ("PREPARING", False),
        ("OUT_FOR_DELIVERY", False),
        ("DELIVERED", False),
    ]
    # The times between the steps are those of the timeline.
    (first, start), (last, end) = seen[1][2], seen[-1][2]
    assert last - first == pytest.approx((end - start).total_seconds(), abs=0.3)
    # An open page must not keep the database awake.
    assert queries == 1


async def test_a_timer_that_wakes_up_too_early_says_nothing(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id, sim_speed=2 * FAST)
    # At half speed, every timer ends before the step that it waits for.
    start = utc_now()
    monkeypatch.setattr(orders, "utc_now", lambda: start + (utc_now() - start) / 2)
    seen = await statuses(database, user_id, order)
    assert seen[-1] == "DELIVERED"
    assert len(seen) == len(set(seen))


async def test_an_order_that_is_over_ends_at_once(database: Database) -> None:
    user_id = await user(database)
    cancelled = await order_dosa(database, user_id)
    await cancel_order(database, user_id, cancelled.id)
    assert await statuses(database, user_id, cancelled) == ["CANCELLED"]
    delivered = await order_dosa(database, user_id, sim_speed=30_000)
    await asyncio.sleep(0.1)
    assert await statuses(database, user_id, delivered) == ["DELIVERED"]


async def test_a_cancellation_is_told_at_once_and_only_to_its_order(
    settings: Settings, database: Database
) -> None:
    """Cancelled by an outside assistant, while two pages show the order."""
    user_id = await user(database)
    order, other = [await order_dosa(database, user_id, sim_speed=1) for _ in range(2)]
    async with (
        asyncio.timeout(10),
        aclosing(follow_order(database, user_id, order.id)) as one,
        aclosing(follow_order(database, user_id, order.id)) as two,
        aclosing(follow_order(database, user_id, other.id)) as unrelated,
    ):
        for page in (one, two, unrelated):
            assert (await anext(page)).status == "PLACED"
        waiting = asyncio.ensure_future(anext(unrelated))
        with acting_as(user_id):
            async with Client(create_mcp_server(settings, database)) as client:
                await client.call_tool("cancel_order", {"order_id": order.id})
        for page in (one, two):
            assert [view.status async for view in page] == ["CANCELLED"]
        await asyncio.sleep(0.1)
        assert not waiting.done()
        waiting.cancel()
        await asyncio.gather(waiting, return_exceptions=True)
    assert order_signal._watching == {}


async def test_a_cancellation_while_the_order_is_read_is_not_lost(
    database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id, sim_speed=1)
    load = orders._load

    async def slow_load(*arguments: Any) -> Any:
        found = await load(*arguments)
        monkeypatch.setattr(orders, "_load", load)
        await cancel_order(database, user_id, order.id)
        return found

    monkeypatch.setattr(orders, "_load", slow_load)
    assert await statuses(database, user_id, order) == ["CANCELLED"]


# --- Over HTTP ----------------------------------------------------------------------------


@asynccontextmanager
async def tracking(
    site: Site, database: Database, user_id: UUID, order_id: str
) -> AsyncIterator[httpx2.Response]:
    token = (await create_token(database, user_id, "Test")).token
    headers = {"Authorization": f"Bearer {token}"}
    async with (
        httpx2.AsyncClient(base_url=site.url, headers=headers, timeout=10) as http,
        http.stream("GET", f"/api/orders/{order_id}/events") as reply,
    ):
        yield reply


async def test_the_stream_of_the_web_app(
    site: Site, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routing, "_PING_INTERVAL", 0.05)
    user_id = await user(database)
    order = await order_dosa(database, user_id, sim_speed=1)
    async with asyncio.timeout(10), tracking(site, database, user_id, order.id) as reply:
        assert reply.headers["content-type"].startswith("text/event-stream")
        assert {"no-store", "no-transform"} <= set(reply.headers["cache-control"].split(", "))
        lines = reply.aiter_lines()
        # The first event comes before anything has changed, and then pings.
        assert await anext(lines) == "event: order.updated"
        first = json.loads((await anext(lines)).removeprefix("data: "))["order"]
        assert first["id"] == order.id
        # The same object as everywhere else.
        assert first.keys() == order.model_dump().keys()
        while await anext(lines) != ": ping":
            pass
        await cancel_order(database, user_id, order.id)
        rest = [line async for line in lines if line.startswith("data: ")]
        assert [json.loads(line[6:])["order"]["status"] for line in rest] == ["CANCELLED"]


async def test_a_page_that_is_closed_is_forgotten(site: Site, database: Database) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id, sim_speed=1)
    async with tracking(site, database, user_id, order.id) as reply:
        await anext(aiter(read_events(reply)))
        assert list(order_signal._watching) == [order.id]
    for _ in range(100):
        if not order_signal._watching:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("The server still waits for a page that is gone")


async def test_the_number_of_connections_is_limited(site: Site, database: Database) -> None:
    user_id = await user(database)
    order = await order_dosa(database, user_id)
    await cancel_order(database, user_id, order.id)
    token = (await create_token(database, user_id, "Test")).token
    path = f"/api/orders/{order.id}/events"
    async with httpx2.AsyncClient(
        base_url=site.url, headers={"Authorization": f"Bearer {token}"}
    ) as http:
        replies = [(await http.get(path)).status_code for _ in range(61)]
    assert replies == [200] * 60 + [429]


def test_a_restart_does_not_wait_for_open_pages() -> None:
    """uvicorn waits for every open connection unless it has a limit, and Render stops the
    process after 30 seconds. Running answers of Genie would then be lost."""
    script = (Path(__file__).parents[1] / "start.sh").read_text(encoding="utf-8")
    found = re.search(r"--timeout-graceful-shutdown (\d+)", script)
    assert found and int(found[1]) + SHUTDOWN_SECONDS < 30
