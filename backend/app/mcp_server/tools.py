"""The eight MCP tools. Each one only passes its arguments on to a service."""

from collections.abc import Callable
from typing import Annotated, Any

from mcp.server.mcpserver.tools import Tool
from mcp.server.mcpserver.utilities.func_metadata import ArgModelBase, UntitledJsonSchema
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field, create_model

from app.config import Settings
from app.db.engine import Database
from app.domain.vocabulary import PaymentMethod
from app.identity import require_user_id
from app.services import cart, catalog, checkout, orders
from app.services.cart import CartChange, CartView
from app.services.catalog import MenuResult, QueryText, SearchInput, SearchResult
from app.services.checkout import PlaceResult, PreviewView
from app.services.orders import OrderView
from app.services.profiles import Rupees

READ = ToolAnnotations(read_only_hint=True, idempotent_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
# Orders or cancels something. Repeating the same call changes nothing more.
DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False
)


class _Whole(ArgModelBase):
    """The function gets all arguments as one object called `data`."""

    def model_dump_one_level(self) -> dict[str, Any]:
        return {"data": self}


def make_tool(
    function: Callable[..., Any],
    annotations: ToolAnnotations,
    description: str,
    arguments: type[BaseModel] | None = None,
) -> Tool:
    """The SDK ignores arguments it does not know. A misspelled `max_total` would then order
    without the limit the user asked for, so here an unknown argument is an error.

    `arguments` is for a function that takes one object `data`: its fields become the
    arguments, so search and cart use the same definition as the REST API.
    """
    tool = Tool.from_function(function, description=description, annotations=annotations)
    base: Any = (arguments, _Whole) if arguments else (tool.fn_metadata.arg_model,)
    tool.fn_metadata.arg_model = create_model(
        f"{tool.name}_arguments", __base__=base, __cls_kwargs__={"extra": "forbid"}
    )
    tool.parameters = tool.fn_metadata.arg_model.model_json_schema(
        schema_generator=UntitledJsonSchema
    )
    tool.parameters.pop("title", None)
    return tool


def create_tools(database: Database, settings: Settings) -> list[Tool]:
    async def search_restaurants(data: SearchInput) -> SearchResult:
        return await catalog.search_restaurants(database, require_user_id(), data)

    async def get_menu(
        restaurant_id: Annotated[str, Field(description="An id from search_restaurants.")],
        query: QueryText | None = None,
        orderable_only: Annotated[
            bool, Field(description="Leave out dishes the user cannot order.")
        ] = False,
    ) -> MenuResult:
        user_id = require_user_id()
        return await catalog.get_menu(database, user_id, restaurant_id, query, orderable_only)

    async def add_to_cart(data: CartChange) -> CartView:
        return await cart.change_cart(database, require_user_id(), data)

    async def view_cart() -> CartView:
        return await cart.view_cart(database, require_user_id())

    async def preview_order(
        max_total: Annotated[
            Rupees | None,
            Field(description="The most the user said they want to pay for the whole order."),
        ] = None,
        offer_code: Annotated[
            str | None,
            Field(
                max_length=40,
                description="From available_offers in the cart. Only if the user wants the "
                "offer. 'none' takes an offer off again.",
            ),
        ] = None,
        payment_method: Annotated[
            PaymentMethod | None,
            Field(description="Only a label. Leave out for the way the user prefers."),
        ] = None,
    ) -> PreviewView:
        user_id = require_user_id()
        return await checkout.preview_order(
            database, user_id, max_total, payment_method, offer_code
        )

    async def place_order(
        confirmation_id: Annotated[
            str, Field(description="From preview_order. It works for 10 minutes.")
        ],
    ) -> PlaceResult:
        user_id = require_user_id()
        return await checkout.place_order(database, user_id, confirmation_id, settings.sim_speed)

    async def track_order(
        order_id: Annotated[
            str | None, Field(description="Leave out for the user's latest order.")
        ] = None,
    ) -> OrderView:
        return await orders.track_order(database, require_user_id(), order_id)

    async def cancel_order(
        order_id: Annotated[str, Field(description="From place_order or track_order.")],
    ) -> OrderView:
        return await orders.cancel_order(database, require_user_id(), order_id)

    return [
        make_tool(
            search_restaurants,
            READ,
            "Find dishes and restaurants in the user's city. The user's saved diet and allergens "
            "are always applied. Tell the user about the warnings. If nothing is found, tell them "
            "the no_match_reason, and never suggest a dish that is not in a result. If "
            "total_restaurants is higher than the number shown, the list was cut off: search "
            "again with one of the available_cuisines before you say that something is missing.",
            SearchInput,
        ),
        make_tool(
            get_menu,
            READ,
            "The menu of one restaurant. A dish with orderable false cannot be ordered by this "
            "user; blocked_reasons says why.",
        ),
        make_tool(
            add_to_cart,
            WRITE,
            "Add a dish to the cart, change its quantity, remove it or swap it. Returns the whole "
            "cart. A cart holds dishes from one restaurant.",
            CartChange,
        ),
        make_tool(view_cart, READ, "The cart with its total, delivery time and warnings."),
        make_tool(
            preview_order,
            WRITE,
            "Check the cart and get a confirmation id for place_order. This does not order "
            "anything. Show the user the dishes, the total, the delivery time and the address, "
            "and wait for their yes. If the cart lists available_offers, tell the user about them: "
            "an offer is only used if the user chooses it.",
        ),
        make_tool(
            place_order,
            DESTRUCTIVE,
            "Place the order that the user just approved. Call this only after the user said yes "
            "to the preview. If the status is reconfirmation_required, nothing was ordered: ask "
            "the user again and follow the message.",
        ),
        make_tool(
            track_order,
            READ,
            "The status of an order, the minutes left and whether it can still be cancelled.",
        ),
        make_tool(
            cancel_order,
            DESTRUCTIVE,
            "Cancel an order. Call this only when the user asked for it. It works until the "
            "kitchen starts to prepare the food.",
        ),
    ]
