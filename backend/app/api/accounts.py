"""Sign-up, login, the profile, addresses, API tokens and the test token endpoint."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from app.api.dependencies import (
    PRIVATE,
    SESSION_COOKIE,
    WEB_ORIGIN_ONLY,
    AnyUser,
    DatabaseDep,
    LimitsDep,
    SessionUser,
    SettingsDep,
)
from app.api.rate_limit import client_address
from app.config import Settings
from app.domain.places import LOCALITIES
from app.domain.vocabulary import Allergen, City, Diet
from app.services import accounts, addresses, profiles, tokens
from app.services.accounts import Account, LoginInput, Password, SignUpInput
from app.services.addresses import AddressInput, AddressView
from app.services.profiles import AccountProfile, EvalRules, LanguageChange, OneLine, ProfileChange
from app.services.tokens import NewToken, TokenView

router = APIRouter(prefix="/api", dependencies=[PRIVATE])


def _set_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(accounts.SESSION_LIFETIME.total_seconds()),
        httponly=True,
        # Local development runs on plain http.
        secure=settings.environment == "production",
        samesite="lax",
    )


@router.post("/auth/signup", status_code=201, tags=["auth"], dependencies=[WEB_ORIGIN_ONLY])
async def sign_up(
    data: SignUpInput,
    request: Request,
    response: Response,
    settings: SettingsDep,
    database: DatabaseDep,
    limits: LimitsDep,
) -> Account:
    limits.accounts_per_address.check(client_address(request))
    account, token = await accounts.sign_up(database, data)
    _set_cookie(response, settings, token)
    return account


@router.post("/auth/login", status_code=204, tags=["auth"], dependencies=[WEB_ORIGIN_ONLY])
async def log_in(
    data: LoginInput,
    request: Request,
    response: Response,
    settings: SettingsDep,
    database: DatabaseDep,
    limits: LimitsDep,
) -> None:
    limits.accounts_per_address.check(client_address(request))
    limits.login_per_email.check(data.email)
    _set_cookie(response, settings, await accounts.log_in(database, data))


@router.post("/auth/logout", status_code=204, tags=["auth"], dependencies=[WEB_ORIGIN_ONLY])
async def log_out(request: Request, response: Response, database: DatabaseDep) -> None:
    """Also works without a valid session, so the user always ends up logged out."""
    if cookie := request.cookies.get(SESSION_COOKIE):
        await accounts.log_out(database, cookie)
    response.delete_cookie(SESSION_COOKIE)


class DeleteAccount(BaseModel):
    password: Password


@router.post("/account/delete", status_code=204, tags=["profile"])
async def delete_account(
    data: DeleteAccount,
    response: Response,
    user_id: SessionUser,
    database: DatabaseDep,
    limits: LimitsDep,
) -> None:
    limits.password_per_user.check(str(user_id))
    await accounts.delete_account(database, user_id, data.password)
    response.delete_cookie(SESSION_COOKIE)


@router.get("/me", tags=["profile"])
async def me(user_id: AnyUser, database: DatabaseDep) -> Account:
    return await accounts.get_account(database, user_id)


@router.put("/profile", tags=["profile"])
async def update_profile(
    data: ProfileChange, user_id: SessionUser, database: DatabaseDep
) -> AccountProfile:
    return await profiles.update_profile(database, user_id, data)


@router.put("/profile/reply-language", status_code=204, tags=["profile"])
async def set_reply_language(
    data: LanguageChange, user_id: SessionUser, database: DatabaseDep
) -> None:
    await profiles.set_reply_language(database, user_id, data)


class ProfileOptions(BaseModel):
    diets: list[Diet]
    allergens: list[Allergen]
    localities: dict[City, list[str]]


@router.get("/profile/options", tags=["profile"])
async def profile_options() -> ProfileOptions:
    """The choices for the profile form."""
    return ProfileOptions(
        diets=list(Diet),
        allergens=list(Allergen),
        localities={city: list(places) for city, places in LOCALITIES.items()},
    )


# Only for the web app: an assistant's token must not be able to change where food goes.
@router.get("/addresses", tags=["addresses"])
async def list_addresses(user_id: SessionUser, database: DatabaseDep) -> list[AddressView]:
    return await addresses.list_addresses(database, user_id)


@router.post("/addresses", status_code=201, tags=["addresses"])
async def add_address(
    data: AddressInput, user_id: SessionUser, database: DatabaseDep
) -> AddressView:
    return await addresses.add_address(database, user_id, data)


@router.put("/addresses/{address_id}", tags=["addresses"])
async def change_address(
    address_id: UUID, data: AddressInput, user_id: SessionUser, database: DatabaseDep
) -> AddressView:
    return await addresses.change_address(database, user_id, address_id, data)


@router.post("/addresses/{address_id}/use", tags=["addresses"])
async def use_address(address_id: UUID, user_id: SessionUser, database: DatabaseDep) -> AddressView:
    """Deliver here from now on."""
    return await addresses.use_address(database, user_id, address_id)


@router.delete("/addresses/{address_id}", status_code=204, tags=["addresses"])
async def delete_address(address_id: UUID, user_id: SessionUser, database: DatabaseDep) -> None:
    await addresses.delete_address(database, user_id, address_id)


class TokenRequest(BaseModel):
    name: Annotated[OneLine, Field(max_length=60)]


@router.get("/tokens", tags=["tokens"])
async def list_tokens(user_id: SessionUser, database: DatabaseDep) -> list[TokenView]:
    return await tokens.list_tokens(database, user_id)


@router.post("/tokens", status_code=201, tags=["tokens"])
async def create_token(data: TokenRequest, user_id: SessionUser, database: DatabaseDep) -> NewToken:
    """The only reply that ever contains the full token."""
    return await tokens.create_token(database, user_id, data.name)


@router.delete("/tokens/{token_id}", status_code=204, tags=["tokens"])
async def revoke_token(token_id: UUID, user_id: SessionUser, database: DatabaseDep) -> None:
    await tokens.revoke_token(database, user_id, token_id)


class EvalToken(BaseModel):
    token: str


@router.post("/eval/token", tags=["evals"])
async def eval_token(
    rules: EvalRules, request: Request, database: DatabaseDep, limits: LimitsDep
) -> EvalToken:
    """Create a fresh user with this profile. The token works on /mcp."""
    limits.eval_per_address.check(client_address(request))
    return EvalToken(token=await accounts.create_eval_user(database, rules.food_rules()))
