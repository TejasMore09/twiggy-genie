"""Tells an open page that something it shows has changed: an order was cancelled, or somebody
added a dish to a group order.

Everything else about an order follows from the time. This is in memory, which is enough because
there is one server instance. It only says "look again": what the page may see is decided by the
database, each time.
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager

_watching: dict[str, set[asyncio.Event]] = {}


@contextmanager
def watch(changing_id: str) -> Iterator[asyncio.Event]:
    """The event is set after each change of this order or group."""
    changed = asyncio.Event()
    _watching.setdefault(changing_id, set()).add(changed)
    try:
        yield changed
    finally:
        _watching[changing_id].discard(changed)
        if not _watching[changing_id]:
            del _watching[changing_id]


def tell(changing_id: str) -> None:
    for changed in _watching.get(changing_id, ()):
        changed.set()
