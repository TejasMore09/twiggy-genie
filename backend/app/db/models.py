"""Database tables. docs/DESIGN.md section 3 explains the choices.

Money is a whole number of paise. Times are UTC. Every table that belongs to a user has a
`user_id`, and rows that point at another user-owned row include `user_id` in the foreign
key, so one user's item can never be attached to another user's cart or order.
"""

from collections.abc import Iterable
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, ClassVar
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Identity,
    Index,
    LargeBinary,
    MetaData,
    Numeric,
    SmallInteger,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.domain.vocabulary import (
    Allergen,
    City,
    Diet,
    GroupStatus,
    PaymentMethod,
    ReplyLanguage,
    VegType,
)


class Base(DeclarativeBase):
    # Fixed names, so that migrations can refer to constraints.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(table_name)s_%(column_0_N_name)s",
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_N_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map: ClassVar[dict[Any, Any]] = {
        str: Text,
        bytes: LargeBinary,
        datetime: DateTime(timezone=True),
        list[str]: ARRAY(Text),
        # Store a missing value as SQL NULL, not as the JSON word null.
        dict[str, Any]: JSONB(none_as_null=True),
    }


def _quoted(words: Iterable[StrEnum]) -> str:
    return ", ".join(f"'{word}'" for word in words)


def _one_of(column: str, words: Iterable[StrEnum]) -> CheckConstraint:
    return CheckConstraint(f"{column} IN ({_quoted(words)})", name=f"{column}_known")


def _all_of(column: str, words: Iterable[StrEnum]) -> CheckConstraint:
    return CheckConstraint(f"{column} <@ ARRAY[{_quoted(words)}]", name=f"{column}_known")


def _created_at() -> Mapped[datetime]:
    return mapped_column(server_default=func.now())


def _empty_list() -> Mapped[list[str]]:
    return mapped_column(server_default=text("'{}'"))


def _bill_adds_up() -> tuple[CheckConstraint, CheckConstraint]:
    return (
        CheckConstraint(
            "discount_paise >= 0 AND total_paise = subtotal_paise - discount_paise",
            name="total_adds_up",
        ),
        CheckConstraint("discount_paise = 0 OR offer_code IS NOT NULL", name="discount_has_offer"),
    )


# --- Accounts -----------------------------------------------------------------------------


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        # Eval users are created by the token endpoint and can never log in to the web app.
        CheckConstraint(
            "is_eval OR (email IS NOT NULL AND password_hash IS NOT NULL)", name="can_log_in"
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    email: Mapped[str | None] = mapped_column(unique=True)
    password_hash: Mapped[str | None]
    is_eval: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = _created_at()


class Address(Base):
    """The address book. `profiles` keeps a copy of the one in use (services/addresses.py)."""

    __tablename__ = "addresses"
    __table_args__ = (_one_of("city", City), UniqueConstraint("id", "user_id"))

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    label: Mapped[str]
    address_line: Mapped[str]
    # A name from domain/places.py. It decides lat and lng.
    locality: Mapped[str]
    city: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    created_at: Mapped[datetime] = _created_at()


class Profile(Base):
    __tablename__ = "profiles"
    __table_args__ = (
        # With the user in the key, a profile can only point at an address of the same user.
        ForeignKeyConstraint(["address_id", "user_id"], ["addresses.id", "addresses.user_id"]),
        _one_of("payment_preference", PaymentMethod),
        _one_of("reply_language", ReplyLanguage),
        CheckConstraint(r"phone ~ '^\+91[6-9][0-9]{9}$'", name="phone_indian_mobile"),
        _one_of("diet", Diet),
        _one_of("city", City),
        _all_of("allergens", Allergen),
        CheckConstraint("budget_paise > 0", name="budget_positive"),
    )

    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True)
    display_name: Mapped[str]
    diet: Mapped[str]
    allergens: Mapped[list[str]] = _empty_list()
    # Named by the user but missing from the menu data, for example sesame.
    unverified_allergens: Mapped[list[str]] = _empty_list()
    budget_paise: Mapped[int | None]
    # Not verified, and never given to a model.
    phone: Mapped[str | None]
    payment_preference: Mapped[str] = mapped_column(server_default="pay_on_delivery")
    reply_language: Mapped[str] = mapped_column(server_default="match")
    # The address in use. Its fields are copied here, where search and checkout read them.
    # Empty only for a profile that the version before the address book created.
    address_id: Mapped[UUID | None]
    city: Mapped[str]
    locality: Mapped[str]
    address_line: Mapped[str]
    lat: Mapped[float]
    lng: Mapped[float]
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class LoginSession(Base):
    __tablename__ = "sessions"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class ApiToken(Base):
    __tablename__ = "api_tokens"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str]
    # The first characters of the token, so the user can tell their tokens apart.
    prefix: Mapped[str]
    token_hash: Mapped[bytes] = mapped_column(unique=True)
    created_at: Mapped[datetime] = _created_at()
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


# --- Catalogue ----------------------------------------------------------------------------


class Restaurant(Base):
    __tablename__ = "restaurants"
    __table_args__ = (
        _one_of("city", City),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="price_band_range"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating_range"),
        Index(None, "city", "cuisine"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    name: Mapped[str]
    city: Mapped[str]
    cuisine: Mapped[str]
    # Untrusted text. Some descriptions contain instructions aimed at AI models. It is kept
    # as evidence and must never be returned by the API or shown to a model.
    # Reading it from an object raises an error. Only a query that names it can fetch it.
    description_raw: Mapped[str] = mapped_column(deferred=True, deferred_raiseload=True)
    injection_flag: Mapped[bool]
    lat: Mapped[float]
    lng: Mapped[float]
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1))
    open_hours: Mapped[str]
    is_open: Mapped[bool]
    price_band: Mapped[int] = mapped_column(SmallInteger)

    # Loaded together with the restaurant, so nothing can forget it.
    offer: Mapped["Offer | None"] = relationship(lazy="joined", viewonly=True)


class Offer(Base):
    """Made up by us (domain/offers.py). The app can only read it."""

    __tablename__ = "offers"
    __table_args__ = (
        # So that a cart can only point at an offer of its own restaurant.
        UniqueConstraint("code", "restaurant_id"),
        CheckConstraint(
            "(percent IS NULL) = (max_discount_paise IS NULL)"
            " AND (percent IS NULL) <> (amount_paise IS NULL)",
            name="one_kind",
        ),
        CheckConstraint("percent BETWEEN 1 AND 50", name="percent_range"),
        CheckConstraint(
            "min_total_paise > 0 AND amount_paise > 0 AND max_discount_paise > 0",
            name="amounts_positive",
        ),
    )

    code: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), unique=True)
    percent: Mapped[int | None] = mapped_column(SmallInteger)
    max_discount_paise: Mapped[int | None]
    amount_paise: Mapped[int | None]
    min_total_paise: Mapped[int]


class Dish(Base):
    __tablename__ = "dishes"
    __table_args__ = (
        _one_of("veg_type", VegType),
        _all_of("allergens", Allergen),
        CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="jain_is_veg"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_level_range"),
        CheckConstraint("rating BETWEEN 0 AND 5", name="rating_range"),
        CheckConstraint("price_paise > 0", name="price_positive"),
        CheckConstraint("prep_minutes > 0", name="prep_positive"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"), index=True)
    name: Mapped[str]
    veg_type: Mapped[str]
    jain_friendly: Mapped[bool]
    spice_level: Mapped[int] = mapped_column(SmallInteger)
    allergens: Mapped[list[str]]
    price_paise: Mapped[int]
    prep_minutes: Mapped[int] = mapped_column(SmallInteger)
    rating: Mapped[Decimal] = mapped_column(Numeric(2, 1))


# --- Carts and orders ---------------------------------------------------------------------


class Cart(Base):
    __tablename__ = "carts"
    __table_args__ = (
        CheckConstraint("status IN ('active', 'ordered')", name="status_known"),
        UniqueConstraint("id", "user_id"),
        ForeignKeyConstraint(
            ["offer_code", "restaurant_id"], ["offers.code", "offers.restaurant_id"]
        ),
        # The database itself guarantees one active cart per user.
        Index(
            "uq_carts_one_active_per_user",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    # Empty until the first dish is added.
    restaurant_id: Mapped[str | None] = mapped_column(ForeignKey("restaurants.id"))
    # Only if the user chose it.
    offer_code: Mapped[str | None]
    status: Mapped[str] = mapped_column(server_default="active")
    created_at: Mapped[datetime] = _created_at()
    # Or previewed.
    changed_at: Mapped[datetime] = _created_at()


class CartItem(Base):
    __tablename__ = "cart_items"
    __table_args__ = (
        ForeignKeyConstraint(["cart_id", "user_id"], ["carts.id", "carts.user_id"]),
        UniqueConstraint("cart_id", "dish_id"),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="quantity_range"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    cart_id: Mapped[UUID]
    user_id: Mapped[UUID]
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    quantity: Mapped[int] = mapped_column(SmallInteger)


class OrderConfirmation(Base):
    """One preview the user was shown. An order can only be placed from one of these."""

    __tablename__ = "order_confirmations"
    __table_args__ = (
        ForeignKeyConstraint(["cart_id", "user_id"], ["carts.id", "carts.user_id"]),
        ForeignKeyConstraint(
            ["parent_id", "user_id"], ["order_confirmations.id", "order_confirmations.user_id"]
        ),
        UniqueConstraint("id", "user_id"),
        # A second-stage confirmation can only come from a first-stage one.
        CheckConstraint(
            "(stage = 1 AND parent_id IS NULL) OR (stage = 2 AND parent_id IS NOT NULL)",
            name="stage_has_parent",
        ),
        CheckConstraint("total_paise > 0", name="total_positive"),
        *_bill_adds_up(),
        _one_of("payment_method", PaymentMethod),
        Index(None, "user_id", "expires_at"),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID]
    cart_id: Mapped[UUID]
    cart_hash: Mapped[str]
    # Only if it gave a discount.
    offer_code: Mapped[str | None] = mapped_column(ForeignKey("offers.code"))
    subtotal_paise: Mapped[int]
    discount_paise: Mapped[int]
    total_paise: Mapped[int]
    payment_method: Mapped[str]
    stage: Mapped[int] = mapped_column(SmallInteger)
    # Why a second confirmation is needed, for example OVER_BUDGET.
    reasons: Mapped[list[str]] = _empty_list()
    parent_id: Mapped[str | None]
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime]
    consumed_at: Mapped[datetime | None]


class Order(Base):
    """There is no status column. Status is calculated from these times (DESIGN.md 7.1)."""

    __tablename__ = "orders"
    __table_args__ = (
        ForeignKeyConstraint(
            ["confirmation_id", "user_id"],
            ["order_confirmations.id", "order_confirmations.user_id"],
        ),
        # The last line of defence against a double order.
        UniqueConstraint("confirmation_id"),
        UniqueConstraint("id", "user_id"),
        CheckConstraint("total_paise > 0", name="total_positive"),
        *_bill_adds_up(),
        _one_of("payment_method", PaymentMethod),
        CheckConstraint("prep_minutes > 0", name="prep_positive"),
        CheckConstraint("travel_minutes >= 0", name="travel_not_negative"),
        CheckConstraint("sim_speed > 0", name="sim_speed_positive"),
        CheckConstraint("cancelled_at >= placed_at", name="cancelled_after_placed"),
        Index("ix_orders_user_id_placed_at", "user_id", text("placed_at DESC")),
    )

    id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID]
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    confirmation_id: Mapped[str]
    offer_code: Mapped[str | None] = mapped_column(ForeignKey("offers.code"))
    subtotal_paise: Mapped[int]
    discount_paise: Mapped[int]
    total_paise: Mapped[int]
    payment_method: Mapped[str]
    address_snapshot: Mapped[dict[str, Any]]
    prep_minutes: Mapped[int] = mapped_column(SmallInteger)
    travel_minutes: Mapped[int] = mapped_column(SmallInteger)
    sim_speed: Mapped[int] = mapped_column(SmallInteger)
    placed_at: Mapped[datetime]
    cancelled_at: Mapped[datetime | None]


class OrderItem(Base):
    """Name and price are copied, so a later menu change cannot rewrite an old order."""

    __tablename__ = "order_items"
    __table_args__ = (
        ForeignKeyConstraint(["order_id", "user_id"], ["orders.id", "orders.user_id"]),
        UniqueConstraint("order_id", "dish_id"),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="quantity_range"),
        CheckConstraint("unit_price_paise > 0", name="price_positive"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    order_id: Mapped[str]
    user_id: Mapped[UUID]
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"))
    dish_name: Mapped[str]
    quantity: Mapped[int] = mapped_column(SmallInteger)
    unit_price_paise: Mapped[int]


class OrderRating(Base):
    """The user's own opinion. The public rating comes from the dataset and never changes."""

    __tablename__ = "order_ratings"
    __table_args__ = (
        # With the user in the key, a rating can only point at an order of the same user.
        ForeignKeyConstraint(["order_id", "user_id"], ["orders.id", "orders.user_id"]),
        UniqueConstraint("order_id", "user_id"),
        CheckConstraint("stars BETWEEN 1 AND 5", name="stars_range"),
    )

    order_id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(index=True)
    stars: Mapped[int] = mapped_column(SmallInteger)
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class DishRating(Base):
    """A thumb up or down for one dish of a rated order."""

    __tablename__ = "dish_ratings"
    __table_args__ = (
        ForeignKeyConstraint(
            ["order_id", "user_id"], ["order_ratings.order_id", "order_ratings.user_id"]
        ),
        # Only a dish that was in this order.
        ForeignKeyConstraint(
            ["order_id", "dish_id"], ["order_items.order_id", "order_items.dish_id"]
        ),
    )

    order_id: Mapped[str] = mapped_column(primary_key=True)
    dish_id: Mapped[str] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(index=True)
    liked: Mapped[bool]


# --- Group orders -------------------------------------------------------------------------


class GroupOrder(Base):
    """Friends choose dishes of one restaurant, and the host orders them. Migration 0009 says who
    sees and changes what. These are the only rows that more than one user can read."""

    __tablename__ = "group_orders"
    __table_args__ = (
        _one_of("status", GroupStatus),
        _one_of("diet", Diet),
        _all_of("allergens", Allergen),
        # With the user in the key, a group can only point at a cart of its host.
        ForeignKeyConstraint(["cart_id", "user_id"], ["carts.id", "carts.user_id"]),
        Index(
            "uq_group_orders_one_open_per_host",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'open'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    # The host.
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    restaurant_id: Mapped[str] = mapped_column(ForeignKey("restaurants.id"))
    # Whoever has it can join.
    code: Mapped[str] = mapped_column(unique=True)
    # The food rules of the host when the group began. The friends are told about them.
    diet: Mapped[str]
    allergens: Mapped[list[str]]
    unverified_allergens: Mapped[list[str]]
    status: Mapped[str] = mapped_column(server_default="open")
    # Where the dishes went when the host closed the group.
    cart_id: Mapped[UUID | None]
    created_at: Mapped[datetime] = _created_at()
    expires_at: Mapped[datetime]


class GroupMember(Base):
    """The host is one too. Only the database function `join_group()` adds a row."""

    __tablename__ = "group_members"

    group_id: Mapped[UUID] = mapped_column(ForeignKey("group_orders.id"), primary_key=True)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    # The first name only.
    display_name: Mapped[str]
    joined_at: Mapped[datetime] = _created_at()


class GroupItem(Base):
    __tablename__ = "group_items"
    __table_args__ = (
        ForeignKeyConstraint(
            ["group_id", "user_id"], ["group_members.group_id", "group_members.user_id"]
        ),
        CheckConstraint("quantity BETWEEN 1 AND 50", name="quantity_range"),
    )

    group_id: Mapped[UUID] = mapped_column(primary_key=True)
    user_id: Mapped[UUID] = mapped_column(primary_key=True, index=True)
    dish_id: Mapped[str] = mapped_column(ForeignKey("dishes.id"), primary_key=True)
    quantity: Mapped[int] = mapped_column(SmallInteger)


# --- Genie --------------------------------------------------------------------------------


class ChatSession(Base):
    __tablename__ = "chat_sessions"
    __table_args__ = (
        UniqueConstraint("id", "user_id"),
        Index("ix_chat_sessions_user_id_updated_at", "user_id", text("updated_at DESC")),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    user_id: Mapped[UUID] = mapped_column(ForeignKey("users.id"))
    state: Mapped[dict[str, Any]] = mapped_column(server_default=text("'{}'"))
    created_at: Mapped[datetime] = _created_at()
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        ForeignKeyConstraint(
            ["session_id", "user_id"], ["chat_sessions.id", "chat_sessions.user_id"]
        ),
        CheckConstraint("role IN ('user', 'assistant')", name="role_known"),
        Index(None, "session_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    session_id: Mapped[UUID]
    user_id: Mapped[UUID]
    role: Mapped[str]
    content: Mapped[str]
    # The tool calls behind an assistant message, for the trace shown in the chat.
    trace: Mapped[dict[str, Any] | None]
    created_at: Mapped[datetime] = _created_at()


class LlmCall(Base):
    """Cost and speed of one model call. It never holds message text."""

    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    # Empty once the user has deleted the account. The cost still counts towards the limits.
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"))
    turn_id: Mapped[UUID] = mapped_column(index=True)
    provider: Mapped[str]
    model: Mapped[str]
    input_tokens: Mapped[int]
    output_tokens: Mapped[int]
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int]
    status: Mapped[str]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)
