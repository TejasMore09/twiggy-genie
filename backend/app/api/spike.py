"""Temporary endpoint for the streaming spike. Removed once /api/chat exists.

It sends one small event per second. If they reach the browser one per second, nothing
between us and the browser is buffering the stream.
"""

from collections.abc import AsyncIterator
from typing import Annotated

import anyio
from fastapi import APIRouter, Query
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.streaming import LIVE_STREAM

router = APIRouter(prefix="/api/spike", tags=["spike"])

TICK_SECONDS = 1.0


@router.post("/stream", response_class=EventSourceResponse, dependencies=[LIVE_STREAM])
async def stream(
    # The limit is above 120 so we can see whether Vercel cuts long streams at 120 s.
    ticks: Annotated[int, Query(ge=1, le=150)] = 8,
) -> AsyncIterator[ServerSentEvent]:
    for seq in range(1, ticks + 1):
        yield ServerSentEvent(event="tick", data={"seq": seq, "of": ticks})
        if seq < ticks:
            await anyio.sleep(TICK_SECONDS)
