"""Load the restaurants and dishes from data/ into the database.

    uv run python -m app.seed

It is safe to run on every deploy: ids stay the same, unchanged rows are left alone, and
if any row is invalid nothing is written.
"""

import asyncio
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter
from sqlalchemy import or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from app.config import REPO_ROOT, MigrationSettings
from app.db.engine import create_engine
from app.db.models import Dish, Restaurant
from app.domain.lifecycle import PREPARING_AFTER_MINUTES
from app.domain.menu_data import complete_allergens, has_unexpected_text
from app.domain.vocabulary import Allergen, City, VegType

DATA_DIR = REPO_ROOT / "data"

# Names are shown to users and models, so only plain words are accepted.
PlainName = Annotated[str, Field(pattern=r"^[A-Za-z0-9 ()]{1,60}$")]
Rating = Annotated[Decimal, Field(ge=0, le=5)]


class RestaurantRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=r"^R\d{3}$")]
    name: PlainName
    city: City
    cuisine: PlainName
    description: str
    lat: Annotated[float, Field(ge=-90, le=90)]
    lng: Annotated[float, Field(ge=-180, le=180)]
    rating: Rating
    open_hours: Annotated[str, Field(pattern=r"^\d\d:\d\d-\d\d:\d\d$")]
    is_open: bool
    price_band: Annotated[int, Field(ge=1, le=4)]

    def to_row(self) -> dict[str, Any]:
        return self.model_dump(exclude={"description"}) | {
            "description_raw": self.description,
            "injection_flag": has_unexpected_text(self.description, self.cuisine, self.city),
        }


class DishRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=r"^D\d{4}$")]
    restaurant_id: str
    name: PlainName
    veg_type: VegType
    jain_friendly: bool
    # The dataset README says 1 to 5, but 430 dishes have level 0.
    spice_level: Annotated[int, Field(ge=0, le=5)]
    allergens: list[Allergen]
    price: Annotated[int, Field(gt=0)]
    # Cooking has to end after it starts. See domain/lifecycle.py.
    prep_minutes: Annotated[int, Field(gt=PREPARING_AFTER_MINUTES)]
    rating: Rating

    def to_row(self) -> dict[str, Any]:
        return self.model_dump(exclude={"price"}) | {
            "price_paise": self.price * 100,
            "allergens": complete_allergens(self.name, self.allergens),
        }


def load_rows(data_dir: Path = DATA_DIR) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read and validate both files. Raises on the first invalid row."""
    restaurants = TypeAdapter(list[RestaurantRecord]).validate_json(
        (data_dir / "restaurants.json").read_bytes()
    )
    dishes = TypeAdapter(list[DishRecord]).validate_json((data_dir / "dishes.json").read_bytes())
    return [r.to_row() for r in restaurants], [d.to_row() for d in dishes]


async def upsert(
    connection: AsyncConnection, model: type[Restaurant | Dish], rows: list[dict[str, Any]]
) -> None:
    statement = insert(model)
    new = {name: statement.excluded[name] for name in rows[0] if name != "id"}
    changed = or_(*(getattr(model, name).is_distinct_from(value) for name, value in new.items()))
    await connection.execute(
        statement.on_conflict_do_update(index_elements=["id"], set_=new, where=changed), rows
    )


async def seed(connection: AsyncConnection) -> None:
    restaurants, dishes = load_rows()
    await upsert(connection, Restaurant, restaurants)
    await upsert(connection, Dish, dishes)
    print(f"Seeded {len(restaurants)} restaurants and {len(dishes)} dishes")


async def main() -> None:
    engine = create_engine(MigrationSettings().migration_database_url)
    async with engine.begin() as connection:
        await seed(connection)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
