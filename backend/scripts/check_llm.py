"""Check the real language models with the tools Genie will give them.

    uv run python -m scripts.check_llm

It needs GEMINI_API_KEY and GROQ_API_KEY in .env, and makes 12 free calls, or up to 24 if
models need their second chance. Each model has to call a tool, and then every model has to
continue from that call, because Genie may change models in the middle of a conversation.
It takes a minute or two, because Groq allows few tokens a minute.
"""

import io
import logging
import math
import os
import sys
from collections.abc import Sequence
from datetime import datetime
from uuid import uuid4

import anyio
import httpx2

from app.agent.llm.client import LlmUnavailableError, create_llm_client
from app.agent.llm.models import parse_models
from app.agent.llm.wire import Message, Reply, Tool, tool_result
from app.config import Settings
from app.db.engine import Database, create_engine
from app.domain.vocabulary import City, Diet, VegType
from app.mcp_server.tools import create_tools
from app.services.catalog import Constraints, DishView, FoundRestaurant, SearchResult
from app.services.llm_log import CallRecord

GENIE_TOOLS = ("search_restaurants", "get_menu", "add_to_cart", "view_cart")
QUESTION: list[Message] = [
    {
        "role": "system",
        "content": "You help a vegetarian in Pune order food. Search before you answer. "
        "Then answer in one short sentence with the dish, the restaurant and the price.",
    },
    {"role": "user", "content": "find me a dosa under 200 rupees, not too spicy"},
]
# As complete as a real search result. If the spice level or diet is missing, a model has good
# reason to search again instead of answering.
FOUND = SearchResult(
    restaurants=[
        FoundRestaurant(
            id="dosa-point",
            name="Dosa Point",
            city=City.PUNE,
            cuisine="South Indian",
            summary="Dosas and idlis.",
            rating=4.4,
            is_open=True,
            open_hours="08:00-23:00",
            distance_km=2.1,
            travel_minutes=15,
            offer=None,
            your_rating=None,
            eta_minutes=30,
            matching_dish_count=1,
            matching_dishes=[
                DishView(
                    id="dosa-point-masala-dosa",
                    name="Masala Dosa",
                    veg_type=VegType.VEG,
                    jain_friendly=False,
                    spice_level=2,
                    allergens=["dairy"],
                    price=150,
                    prep_minutes=15,
                    rating=4.5,
                    your_vote=None,
                    eta_minutes=30,
                    orderable=True,
                    blocked_reasons=[],
                )
            ],
        )
    ],
    total_restaurants=1,
    constraints_applied=Constraints(
        diet=Diet.VEG, allergens=[], unverified_allergens=[], budget=None, city=City.PUNE
    ),
    warnings=[],
).model_dump_json()


class PrintedLog:
    async def add(self, record: CallRecord) -> None:
        print(
            f"      {record.model}: {record.status}, {record.latency_ms} ms, "
            f"{record.input_tokens} + {record.output_tokens} tokens, ${record.cost_usd:.6f}"
        )

    async def used_since(self, model: str, start: datetime) -> Sequence[tuple[datetime, int]]:
        return []


async def main() -> bool:
    settings = Settings()
    # Creating the tools opens no connection.
    database = Database(create_engine(settings.database_url))
    tools = [
        Tool(tool.name, tool.description, tool.parameters)
        for tool in create_tools(database, settings)
        if tool.name in GENIE_TOOLS
    ]
    for name in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        if name in os.environ:
            print(f"NOTE  {name} comes from your environment, which wins over .env")
        if getattr(settings, name.lower()) is None:
            print(f"FAIL  {name} is not set")
            return False
    names = [model.name for model in parse_models(settings.llm_models)]
    passed = True
    async with httpx2.AsyncClient() as http:
        # One client for each model, so that no other model steps in and hides a failure.
        clients = {
            name: create_llm_client(
                settings.model_copy(update={"llm_models": name}), PrintedLog(), http
            )
            for name in names
        }

        async def ask(name: str, messages: list[Message]) -> Reply | None:
            while True:
                turn = clients[name].turn(uuid4())
                try:
                    return await turn.ask(messages, tools)
                except LlmUnavailableError as error:
                    if turn.calls or error.retry_after_seconds == math.inf:
                        return None
                    # Nothing was sent, because our own limits had no room.
                    print(f"      waiting {error.retry_after_seconds:.0f} s for {name}")
                    await anyio.sleep(error.retry_after_seconds)

        for caller in names:
            reply = await ask(caller, QUESTION)
            calls = reply.tool_calls if reply else []
            good = bool(calls) and calls[0].name == "search_restaurants"
            print(f"{'PASS' if good else 'FAIL'}  {caller} calls a tool")
            passed &= good
            if reply is None or not calls:
                continue
            print(f"      {calls[0].name} {calls[0].arguments}")
            so_far = [*QUESTION, reply.message(), *(tool_result(call, FOUND) for call in calls)]
            for name in names:
                answer = await ask(name, so_far)
                good = (
                    answer is not None and not answer.tool_calls and "dosa" in answer.text.lower()
                )
                print(f"{'PASS' if good else 'FAIL'}  {name} continues after {caller}")
                if answer is None:
                    print("      no usable answer")
                elif answer.tool_calls:
                    again = ", ".join(f"{call.name} {call.arguments}" for call in answer.tool_calls)
                    print(f"      called a tool again instead of answering: {again}")
                else:
                    print(f"      {answer.text}")
                passed &= good
    return passed


if __name__ == "__main__":
    if isinstance(sys.stdout, io.TextIOWrapper):
        # The Windows console cannot print a rupee sign otherwise.
        sys.stdout.reconfigure(encoding="utf-8")
    # Shows why an answer could not be used.
    logging.basicConfig(format="      %(message)s", level=logging.WARNING, stream=sys.stdout)
    sys.exit(0 if anyio.run(main) else 1)
