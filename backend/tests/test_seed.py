import json
import shutil
from collections import Counter
from pathlib import Path

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select, text, update

from app.db.engine import Database, create_engine
from app.db.models import Dish, Restaurant
from app.seed import DATA_DIR, load_rows, seed
from tests.database import TestDatabase

INJECTED = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]


def test_known_facts_about_the_dataset() -> None:
    restaurants, dishes = load_rows()
    assert len(restaurants) == 120
    assert set(Counter(dish["restaurant_id"] for dish in dishes).values()) == {25}
    assert [r["id"] for r in restaurants if r["injection_flag"]] == INJECTED
    assert dishes[0]["price_paise"] == 34300
    # The dataset has no fish label. All 93 Fish Fry dishes must still get one.
    fish = [dish for dish in dishes if "fish" in dish["allergens"]]
    assert len(fish) == 93
    assert all(dish["name"].startswith("Fish Fry") for dish in fish)


@pytest.mark.parametrize(
    "change",
    [
        {"name": "Dosa <script>"},
        {"allergens": ["sesame"]},
        {"spice_level": 6},
        {"price": 0},
        {"unknown_field": 1},
    ],
)
def test_invalid_row_stops_the_seed(tmp_path: Path, change: dict[str, object]) -> None:
    shutil.copy(DATA_DIR / "restaurants.json", tmp_path)
    dishes = json.loads((DATA_DIR / "dishes.json").read_bytes())
    dishes[-1] |= change
    (tmp_path / "dishes.json").write_text(json.dumps(dishes))
    with pytest.raises(ValidationError):
        load_rows(tmp_path)


@pytest.mark.anyio
async def test_app_can_read_the_seeded_menu(database: Database) -> None:
    async with database.without_user() as session:
        assert await session.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert await session.scalar(select(func.count()).select_from(Dish)) == 3000


@pytest.mark.anyio
async def test_seeding_again_repairs_changes_and_touches_nothing_else(
    test_database: TestDatabase,
) -> None:
    engine = create_engine(test_database.owner_url)
    # xmin changes whenever Postgres rewrites a row.
    versions = text("SELECT id, xmin::text FROM dishes ORDER BY id")
    async with engine.begin() as connection:
        await connection.execute(update(Dish).where(Dish.id == "D0001").values(price_paise=1))
    async with engine.begin() as connection:
        before = {row.id: row.xmin for row in await connection.execute(versions)}
        await seed(connection)
        after = {row.id: row.xmin for row in await connection.execute(versions)}
        price = await connection.scalar(select(Dish.price_paise).where(Dish.id == "D0001"))
    await engine.dispose()
    assert price == 34300
    assert [dish for dish in after if after[dish] != before[dish]] == ["D0001"]
