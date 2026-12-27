"""The eight tools as an assistant sees them: schemas, hints, arguments, errors and results."""

import ast
import json
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx2
import pytest
from mcp import Client
from mcp.types import CallToolResult, Tool

from app.config import Settings
from app.db.engine import Database
from app.identity import acting_as
from app.mcp_server.server import create_mcp_server
from app.services import cart
from tests.test_catalog import user
from tests.test_checkout import DOSA
from tests.test_mcp_http import BearerAuth

pytestmark = pytest.mark.anyio

SNAPSHOT = Path(__file__).parent / "snapshots" / "mcp_tools.json"
# read-only, destructive, idempotent
HINTS = {
    "search_restaurants": (True, None, True),
    "get_menu": (True, None, True),
    "add_to_cart": (False, False, False),
    "view_cart": (True, None, True),
    "preview_order": (False, False, False),
    "place_order": (False, True, True),
    "track_order": (True, None, True),
    "cancel_order": (False, True, True),
}


@pytest.fixture
async def assistant(settings: Settings, database: Database) -> AsyncIterator[Client]:
    with acting_as(await user(database, diet="veg")):
        async with Client(create_mcp_server(settings, database)) as client:
            yield client


async def listed(client: Client) -> list[Tool]:
    return (await client.list_tools()).tools


def ok(result: Any) -> dict[str, Any]:
    assert isinstance(result, CallToolResult) and not result.is_error, result.content
    content: dict[str, Any] | None = result.structured_content
    assert content is not None
    return content


def error(result: Any) -> dict[str, str]:
    assert isinstance(result, CallToolResult) and result.is_error
    [content] = result.content
    assert content.type == "text"
    fields: dict[str, str] = json.loads(content.text)
    assert set(fields) == {"code", "message", "hint"}
    # An assistant always hears what to do next.
    assert all(fields.values()), fields
    return fields


async def test_schemas_are_as_agreed(assistant: Client) -> None:
    """Clients depend on these. After a change you meant to make, run once with
    UPDATE_SNAPSHOTS=1 and check the difference in git."""
    tools = [tool.model_dump(mode="json", exclude_none=True) for tool in await listed(assistant)]
    if os.environ.get("UPDATE_SNAPSHOTS"):
        text = json.dumps(tools, indent=2, ensure_ascii=False) + "\n"
        SNAPSHOT.write_text(text, encoding="utf-8", newline="\n")
    assert tools == json.loads(SNAPSHOT.read_text(encoding="utf-8"))


async def test_names_and_hints(assistant: Client) -> None:
    tools = await listed(assistant)
    assert [tool.name for tool in tools] == list(HINTS)
    for tool in tools:
        hints = tool.annotations
        assert hints is not None
        seen = (hints.read_only_hint, hints.destructive_hint, hints.idempotent_hint)
        assert seen == HINTS[tool.name]
        assert hints.open_world_hint is False
        assert tool.output_schema is not None and tool.description


@pytest.mark.parametrize("name", HINTS)
async def test_an_unknown_argument_is_an_error(assistant: Client, name: str) -> None:
    [tool] = [tool for tool in await listed(assistant) if tool.name == name]
    assert tool.input_schema["additionalProperties"] is False
    # Everything else is right, so only the misspelled name can be the reason.
    arguments = {field: "R001" for field in tool.input_schema.get("required", [])}
    fields = error(await assistant.call_tool(name, arguments | {"max_totl": 5}))
    assert fields["code"] == "INVALID_ARGUMENT"
    assert fields["message"] == "max_totl: Extra inputs are not permitted"


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("search_restaurants", {"min_spice": 4, "max_spice": 1}, "min_spice must not be above"),
        ("search_restaurants", {"city": "Paris"}, "city"),
        ("search_restaurants", {"limit": 11}, "limit"),
        ("get_menu", {}, "restaurant_id"),
        ("add_to_cart", {"dish_id": DOSA, "mode": "double"}, "mode"),
        ("preview_order", {"max_total": 0}, "max_total"),
        ("track_order", {"order_id": 5}, "order_id"),
    ],
)
async def test_a_wrong_argument_is_named(
    assistant: Client, tool: str, arguments: dict[str, Any], message: str
) -> None:
    fields = error(await assistant.call_tool(tool, arguments))
    assert fields["code"] == "INVALID_ARGUMENT"
    assert message in fields["message"]


@pytest.mark.parametrize(
    ("tool", "arguments", "code"),
    [
        ("get_menu", {"restaurant_id": "R999"}, "RESTAURANT_NOT_FOUND"),
        ("add_to_cart", {"dish_id": "D9999"}, "DISH_NOT_FOUND"),
        ("add_to_cart", {"dish_id": DOSA, "quantity": 51}, "INVALID_QUANTITY"),
        ("preview_order", {}, "CART_EMPTY"),
        ("place_order", {"confirmation_id": "yes"}, "CONFIRMATION_INVALID"),
        ("track_order", {}, "ORDER_NOT_FOUND"),
        ("cancel_order", {"order_id": "ord_1"}, "ORDER_NOT_FOUND"),
    ],
)
async def test_business_errors(
    assistant: Client, tool: str, arguments: dict[str, Any], code: str
) -> None:
    assert error(await assistant.call_tool(tool, arguments))["code"] == code


async def test_an_unknown_tool_is_an_error_with_a_hint(assistant: Client) -> None:
    fields = error(await assistant.call_tool("order_food", {}))
    assert fields["code"] == "INVALID_ARGUMENT" and "order_food" in fields["message"]


async def test_a_fault_of_ours_says_nothing_about_it_and_is_logged(
    assistant: Client, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("the secret inside")

    monkeypatch.setattr(cart, "view_cart", broken)
    fields = error(await assistant.call_tool("view_cart", {}))
    assert (fields["code"], "secret" in str(fields)) == ("INTERNAL", False)
    assert "the secret inside" in caplog.text


@pytest.mark.parametrize("name", ["cart", "catalog", "checkout", "orders"])
def test_every_error_behind_the_tools_has_a_hint(name: str) -> None:
    """Also those that are too rare to be provoked here. A rating is not a tool."""
    path = Path(__file__).parents[1] / "app" / "services" / f"{name}.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    without = [
        ast.unparse(node)
        for function in ast.walk(tree)
        if isinstance(function, ast.AsyncFunctionDef | ast.FunctionDef)
        and function.name != "rate_order"
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and ast.unparse(node.func).endswith("Error")
        and ast.unparse(node.func) not in ("ValueError", "RuntimeError")
        and len(node.args) + len(node.keywords) < 2
    ]
    assert without == []


async def test_every_argument_reaches_the_service(assistant: Client) -> None:
    async def call(name: str, **arguments: Any) -> dict[str, Any]:
        return ok(await assistant.call_tool(name, arguments))

    place = (await call("add_to_cart", dish_id=DOSA))["restaurant"]["id"]
    whole = (await call("get_menu", restaurant_id=place))["dishes"]
    allowed = (await call("get_menu", restaurant_id=place, orderable_only=True))["dishes"]
    assert allowed == [dish for dish in whole if dish["orderable"]] != whole
    dosas = (await call("get_menu", restaurant_id=place, query="dosa"))["dishes"]
    assert dosas == [dish for dish in whole if "Dosa" in dish["name"]] != whole

    too_low = await assistant.call_tool("preview_order", {"max_total": 271})
    assert error(too_low)["code"] == "MAX_TOTAL_EXCEEDED"
    ids = []
    for _ in range(2):
        await call("add_to_cart", dish_id=DOSA, mode="set", quantity=1)
        shown = await call("preview_order", max_total=272)
        placed = await call("place_order", confirmation_id=shown["confirmation_id"])
        ids.append(placed["order"]["id"])
    assert (await call("track_order", order_id=ids[0]))["id"] == ids[0]
    assert (await call("track_order"))["id"] == ids[1]


async def test_a_fault_in_our_code_tells_the_caller_nothing(
    assistant: Client, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any) -> None:
        raise RuntimeError("password=hunter2")

    monkeypatch.setattr(cart, "view_cart", broken)
    result = await assistant.call_tool("view_cart")
    assert result.is_error
    assert "hunter2" not in str(result)

    # A result of the wrong shape is our fault too, not a wrong argument.
    async def wrong_shape(*_: Any) -> dict[str, str]:
        return {"secret": "hunter2"}

    monkeypatch.setattr(cart, "view_cart", wrong_shape)
    result = await assistant.call_tool("view_cart")
    assert result.is_error
    assert "INVALID_ARGUMENT" not in str(result) and "hunter2" not in str(result)


async def test_read_tools_change_nothing(assistant: Client, database: Database) -> None:
    before = ok(await assistant.call_tool("add_to_cart", {"dish_id": DOSA}))
    for tool, arguments in [
        ("search_restaurants", {"query": "dosa"}),
        ("get_menu", {"restaurant_id": before["restaurant"]["id"]}),
        ("view_cart", {}),
    ]:
        ok(await assistant.call_tool(tool, arguments))
    assert ok(await assistant.call_tool("view_cart")) == before


async def test_a_list_sent_as_text_still_works(assistant: Client) -> None:
    """Some assistants send a list as a JSON string. Allergens must not get lost then."""
    result = await assistant.call_tool(
        "search_restaurants", {"exclude_allergens": '["dairy", "gluten"]', "limit": 10}
    )
    found = ok(result)
    assert set(found["constraints_applied"]["allergens"]) >= {"dairy", "gluten"}
    dishes = [dish for row in found["restaurants"] for dish in row["matching_dishes"]]
    assert dishes
    assert not [dish for dish in dishes if {"dairy", "gluten"} & set(dish["allergens"])]


async def test_the_whole_order_over_http(live_url: str) -> None:
    """Every id comes from an earlier answer, the way an assistant has to work."""
    async with httpx2.AsyncClient(base_url=live_url) as http:
        rules = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}
        token = (await http.post("/api/eval/token", json=rules)).json()["token"]
        async with Client(f"{live_url}/mcp", auth=BearerAuth(token)) as client:

            async def call(name: str, **arguments: Any) -> dict[str, Any]:
                return ok(await client.call_tool(name, arguments))

            found = await call("search_restaurants", query="masala dosa", sort="price")
            restaurant = found["restaurants"][0]
            menu = await call("get_menu", restaurant_id=restaurant["id"], orderable_only=True)
            assert restaurant["matching_dishes"][0] in menu["dishes"]
            dish, other = menu["dishes"][:2]

            await call("add_to_cart", dish_id=dish["id"])
            await call("add_to_cart", dish_id=dish["id"], mode="set", quantity=2)
            await call("add_to_cart", dish_id=other["id"], replace_dish_id=dish["id"])
            basket = await call("view_cart")
            [line] = basket["items"]
            assert (line["dish_id"], line["quantity"]) == (other["id"], 2)

            # Without a budget and at a low price, one yes is enough.
            shown = await call("preview_order", max_total=2 * other["price"])
            assert shown["cart"]["total"] == 2 * other["price"]
            placed = await call("place_order", confirmation_id=shown["confirmation_id"])
            assert (placed["status"], placed["order"]["total"]) == ("placed", 2 * other["price"])
            tracked = await call("track_order")
            assert tracked["id"] == placed["order"]["id"]
            cancelled = await call("cancel_order", order_id=tracked["id"])
            assert cancelled["status"] == "CANCELLED"

            # The web app sees the same order.
            headers = {"Authorization": f"Bearer {token}"}
            same = await http.get(f"/api/orders/{tracked['id']}", headers=headers)
            assert same.json() == cancelled
