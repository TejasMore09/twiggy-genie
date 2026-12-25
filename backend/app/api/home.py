"""The home page of the web app, in one answer."""

from fastapi import APIRouter

from app.api.dependencies import PRIVATE, AnyUser, DatabaseDep, WeatherDep
from app.services import home
from app.services.home import HomeView

router = APIRouter(prefix="/api/home", tags=["home"], dependencies=[PRIVATE])


@router.get("")
async def get_home(user_id: AnyUser, database: DatabaseDep, weather: WeatherDep) -> HomeView:
    return await home.get_home(database, user_id, weather)
