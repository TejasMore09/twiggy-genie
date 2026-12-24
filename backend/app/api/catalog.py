"""Restaurant search and menus."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep
from app.services import catalog
from app.services.catalog import BrowseInput, MenuResult, QueryText, SearchResult

# The results depend on the user's diet, allergens and address, so they are private too.
router = APIRouter(prefix="/api/restaurants", tags=["restaurants"], dependencies=[PRIVATE])


@router.get("")
async def search_restaurants(
    data: Annotated[BrowseInput, Query()], user_id: AnyUser, database: DatabaseDep
) -> SearchResult:
    return await catalog.search_restaurants(database, user_id, data)


@router.get("/{restaurant_id}/menu")
async def get_menu(
    restaurant_id: str,
    user_id: AnyUser,
    database: DatabaseDep,
    query: QueryText | None = None,
    orderable_only: bool = False,
) -> MenuResult:
    return await catalog.get_menu(database, user_id, restaurant_id, query, orderable_only)
