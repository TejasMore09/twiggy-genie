"""Shared setup for every server-sent event endpoint."""

from fastapi import Depends, Response


def _forbid_transforms(response: Response) -> None:
    # Without this, a proxy that gzips (Next.js does) holds events back until its
    # compression buffer fills, and the whole reply arrives at once.
    # "no-store" because every stream is about one user. FastAPI adds its own "no-cache", and
    # all of them apply.
    response.headers["Cache-Control"] = "no-store, no-transform"


LIVE_STREAM = Depends(_forbid_transforms)
