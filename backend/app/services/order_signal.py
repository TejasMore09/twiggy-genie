"""Tells an open tracking page that its order was cancelled.

Everything else about an order follows from the time, so only a cancellation has to be told. This
is in memory, which is enough because there is one server instance.
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

_watching: dict[str, set[asyncio.Event]] = {}


@contextmanager
def watch(order_id: str) -> Iterator[asyncio.Event]:
    """The event is set each time the order is cancelled."""
    changed = asyncio.Event()
    _watching.setdefault(order_id, set()).add(changed)
    try:
        yield changed
    finally:
        _watching[order_id].discard(changed)
        if not _watching[order_id]:
            del _watching[order_id]


def tell(order_id: str) -> None:
    for changed in _watching.get(order_id, ()):
        changed.set()
