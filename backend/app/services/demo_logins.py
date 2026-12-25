"""Three accounts that anybody can log in to. The README names them.

Their password is public on purpose, and they hold no real data. Nobody can change their profile
or delete them (services/demo.py).
"""

from pydantic import SecretStr

from app.db.engine import Database
from app.domain.vocabulary import Allergen, City, Diet
from app.services.accounts import SignUpInput, sign_up
from app.services.demo import DEMO_DOMAIN
from app.services.errors import EmailTakenError
from app.services.profiles import ProfileInput

DEMO_PASSWORD = "order-with-genie"  # noqa: S105

PROFILES = {
    "veg": ProfileInput(
        display_name="Veg tester",
        diet=Diet.VEG,
        allergens=[Allergen.PEANUT],
        budget=500,
        city=City.BENGALURU,
        locality="Indiranagar",
        address_line="1 Demo Street",
    ),
    "jain": ProfileInput(
        display_name="Jain tester",
        diet=Diet.JAIN,
        allergens=[Allergen.TREE_NUT],
        budget=400,
        city=City.MUMBAI,
        locality="Andheri",
        address_line="2 Demo Street",
    ),
    # Without a budget, so only the check above 2,000 rupees asks a second time.
    "nonveg": ProfileInput(
        display_name="Non-veg tester",
        diet=Diet.NONVEG,
        allergens=[Allergen.SHELLFISH],
        city=City.CHENNAI,
        locality="Adyar",
        address_line="3 Demo Street",
    ),
}


async def create_demo_logins(database: Database) -> int:
    """Add the ones that are missing, and leave the others as they are. Returns how many."""
    added = 0
    for name, profile in PROFILES.items():
        data = SignUpInput(
            email=f"{name}{DEMO_DOMAIN}", password=SecretStr(DEMO_PASSWORD), profile=profile
        )
        try:
            await sign_up(database, data)
            added += 1
        except EmailTakenError:
            pass
    return added
