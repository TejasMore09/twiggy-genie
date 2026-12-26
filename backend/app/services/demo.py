"""What is different for the demo accounts of the README, because many people share them.

Their profile, address and existence are fixed, and a cart that somebody left behind is emptied
(services/cart.py). services/demo_logins.py creates them.
"""

from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import User
from app.services.errors import DemoAccountError

# No real address can end in ".example".
DEMO_DOMAIN = "@twiggy.example"
CART_KEPT_FOR = timedelta(minutes=30)


def is_demo_email(email: str | None) -> bool:
    return email is not None and email.endswith(DEMO_DOMAIN)


async def is_demo(session: AsyncSession, user_id: UUID) -> bool:
    return is_demo_email(await session.scalar(select(User.email).where(User.id == user_id)))


async def refuse_for_demo(session: AsyncSession, user_id: UUID) -> None:
    if await is_demo(session, user_id):
        raise DemoAccountError
