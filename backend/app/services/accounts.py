"""Sign-up, login, and the users that automated tests create."""

from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, SecretStr, StringConstraints
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.engine import Database
from app.db.models import LoginSession, Profile, User
from app.domain.places import CITY_CENTRE
from app.services import tokens
from app.services.errors import EmailTakenError, NotLoggedInError
from app.services.profiles import FoodRules, ProfileInput, ProfileView, apply_input, to_view
from app.services.secrets import hash_password, hash_token, new_token, password_matches

SESSION_LIFETIME = timedelta(days=7)

Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        to_lower=True,
        max_length=254,
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
    ),
]


class LoginInput(BaseModel):
    email: Email
    # The upper limit stops very long passwords from being used to overload the server.
    password: Annotated[SecretStr, Field(max_length=128)]


class SignUpInput(LoginInput):
    password: Annotated[SecretStr, Field(min_length=8, max_length=128)]
    profile: ProfileInput


class Account(BaseModel):
    email: str | None
    profile: ProfileView


async def _create_user(session: AsyncSession, user: User, data: ProfileInput) -> Profile:
    session.add(user)
    await session.flush()
    profile = Profile(user_id=user.id)
    apply_input(profile, data)
    session.add(profile)
    await session.flush()
    return profile


async def _start_session(session: AsyncSession, user_id: UUID) -> str:
    token = new_token()
    session.add(
        LoginSession(
            user_id=user_id,
            token_hash=hash_token(token),
            expires_at=datetime.now(UTC) + SESSION_LIFETIME,
        )
    )
    await session.flush()
    return token


async def sign_up(database: Database, data: SignUpInput) -> tuple[Account, str]:
    """Create the user and log them in. Returns the account and the session token."""
    user = User(
        id=uuid4(),
        email=data.email,
        password_hash=await hash_password(data.password.get_secret_value()),
        is_eval=False,
    )
    try:
        async with database.for_user(user.id) as session:
            profile = await _create_user(session, user, data.profile)
            token = await _start_session(session, user.id)
            return Account(email=user.email, profile=to_view(profile)), token
    except IntegrityError as error:
        # The unique constraint decides, so two sign-ups at the same moment cannot both win.
        if "uq_users_email" in str(error.orig):
            raise EmailTakenError(
                "An account with this email already exists.", "Log in instead."
            ) from error
        raise


async def log_in(database: Database, data: LoginInput) -> str:
    """Returns the session token."""
    async with database.without_user() as session:
        user = await session.scalar(select(User).where(User.email == data.email))
    # No transaction is open here, because checking a password is slow on purpose.
    if (
        not await password_matches(
            data.password.get_secret_value(), user.password_hash if user else None
        )
        or user is None
    ):
        raise NotLoggedInError("Wrong email or password.")
    async with database.for_user(user.id) as session:
        return await _start_session(session, user.id)


async def log_out(database: Database, session_token: str) -> None:
    async with database.without_user() as session:
        await session.execute(
            update(LoginSession)
            .where(
                LoginSession.token_hash == hash_token(session_token),
                LoginSession.revoked_at.is_(None),
            )
            .values(revoked_at=func.now())
        )


async def user_for_session(database: Database, session_token: str) -> UUID | None:
    async with database.without_user() as session:
        return await session.scalar(
            select(LoginSession.user_id).where(
                LoginSession.token_hash == hash_token(session_token),
                LoginSession.revoked_at.is_(None),
                LoginSession.expires_at > func.now(),
            )
        )


async def get_account(database: Database, user_id: UUID) -> Account:
    async with database.for_user(user_id) as session:
        user = await session.get_one(User, user_id)
        profile = await session.get_one(Profile, user_id)
        return Account(email=user.email, profile=to_view(profile))


async def create_eval_user(database: Database, rules: FoodRules) -> str:
    """A fresh user for automated tests. It has no password, so it can never log in."""
    user = User(id=uuid4(), is_eval=True)
    data = ProfileInput(
        **rules.model_dump(),
        display_name="Eval user",
        address_line=f"{CITY_CENTRE}, {rules.city}",
    )
    async with database.for_user(user.id) as session:
        await _create_user(session, user, data)
        issued = await tokens.issue(session, user.id, "eval", tokens.EVAL_LIFETIME)
    return issued.token
