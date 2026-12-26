"""Group orders. Only for people who are logged in to the web app: a key for an assistant opens
nothing here."""

from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.sse import EventSourceResponse, ServerSentEvent

from app.api.dependencies import PRIVATE, DatabaseDep, LimitsDep, SessionUser
from app.api.streaming import LIVE_STREAM
from app.services import groups
from app.services.errors import NotFoundError
from app.services.groups import (
    ClosedGroup,
    CloseInput,
    GroupInput,
    GroupItemInput,
    GroupMenu,
    GroupRules,
    GroupSummary,
    GroupView,
    JoinInput,
)

router = APIRouter(prefix="/api/groups", tags=["groups"])


@router.get("", dependencies=[PRIVATE])
async def list_groups(user_id: SessionUser, database: DatabaseDep) -> list[GroupSummary]:
    """The user's group orders that are still going on, started or joined."""
    return await groups.list_groups(database, user_id)


@router.post("", dependencies=[PRIVATE])
async def start_group(data: GroupInput, user_id: SessionUser, database: DatabaseDep) -> GroupView:
    return await groups.start_group(database, user_id, data)


# Before the routes with an id, or "rules" would be read as one.
@router.get("/rules", dependencies=[PRIVATE])
async def get_group_rules(user_id: SessionUser, database: DatabaseDep) -> GroupRules:
    """What friends would be told about the user's food if a group began now."""
    return await groups.rules_of(database, user_id)


@router.post("/join", dependencies=[PRIVATE])
async def join_group(data: JoinInput, user_id: SessionUser, database: DatabaseDep) -> GroupView:
    return await groups.join_group(database, user_id, data)


@router.get("/{group_id}", dependencies=[PRIVATE])
async def get_group(group_id: UUID, user_id: SessionUser, database: DatabaseDep) -> GroupView:
    return await groups.get_group(database, user_id, group_id)


@router.get("/{group_id}/menu", dependencies=[PRIVATE])
async def get_group_menu(group_id: UUID, user_id: SessionUser, database: DatabaseDep) -> GroupMenu:
    return await groups.get_group_menu(database, user_id, group_id)


async def _follow(
    group_id: UUID, user_id: SessionUser, database: DatabaseDep, limits: LimitsDep
) -> AsyncIterator[GroupView]:
    """Runs before the reply begins, so an unknown group is an ordinary 404."""
    limits.tracking_per_user.check(str(user_id))
    changes = groups.follow_group(database, user_id, group_id)
    return _with_first(await anext(changes), changes)


async def _with_first(
    first: GroupView, changes: AsyncIterator[GroupView]
) -> AsyncIterator[GroupView]:
    yield first
    try:
        async for view in changes:
            yield view
    except NotFoundError:
        # The host has deleted the account, and the group with it.
        return


@router.get("/{group_id}/events", response_class=EventSourceResponse, dependencies=[LIVE_STREAM])
async def group_events(
    changes: Annotated[AsyncIterator[GroupView], Depends(_follow)],
) -> AsyncIterator[ServerSentEvent]:
    """The group now and after each change, until it is ordered, cancelled or expired."""
    async for group in changes:
        yield ServerSentEvent(event="group.updated", data={"group": group})


@router.put("/{group_id}/items", dependencies=[PRIVATE])
async def set_group_item(
    group_id: UUID, data: GroupItemInput, user_id: SessionUser, database: DatabaseDep
) -> GroupView:
    return await groups.set_group_item(database, user_id, group_id, data)


@router.post("/{group_id}/close", dependencies=[PRIVATE])
async def close_group(
    group_id: UUID, data: CloseInput, user_id: SessionUser, database: DatabaseDep
) -> ClosedGroup:
    """Puts the dishes into the host's cart, with today's rules and prices. It orders nothing."""
    return await groups.close_group(database, user_id, group_id, data)


@router.post("/{group_id}/cancel", dependencies=[PRIVATE])
async def cancel_group(group_id: UUID, user_id: SessionUser, database: DatabaseDep) -> GroupView:
    return await groups.cancel_group(database, user_id, group_id)
