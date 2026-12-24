"""The home page of the web app, in one answer."""

from fastapi import APIRouter

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep
from app.services import home
from app.services.home import HomeView

router = APIRouter(prefix="/api/home", tags=["home"], dependencies=[PRIVATE])


@router.get("")
async def get_home(user_id: AnyUser, database: DatabaseDep) -> HomeView:
    return await home.get_home(database, user_id)
