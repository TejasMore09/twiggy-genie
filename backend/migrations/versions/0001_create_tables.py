"""Create all tables, the app's privileges and row-level security.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


# The role the app connects as. On Neon it already exists, created by hand in SQL, because
# roles made in the Neon console can bypass row-level security. On a local or CI database it
# is created here, without a password.
APP_ROLE = "twiggy_app"

# Exactly what the app may do. It can read the menu but not change it, and after an order is
# placed the only thing it can change is the cancellation time.
GRANTS = {
    "users": "SELECT, INSERT",
    "sessions": "SELECT, INSERT, UPDATE (revoked_at)",
    "api_tokens": "SELECT, INSERT, UPDATE (last_used_at, revoked_at)",
    "profiles": "SELECT, INSERT, UPDATE",
    "restaurants": "SELECT",
    "dishes": "SELECT",
    "carts": "SELECT, INSERT, UPDATE (restaurant_id, status)",
    "cart_items": "SELECT, INSERT, UPDATE (quantity), DELETE",
    "order_confirmations": "SELECT, INSERT, UPDATE (consumed_at)",
    "orders": "SELECT, INSERT, UPDATE (cancelled_at)",
    "order_items": "SELECT, INSERT",
    "chat_sessions": "SELECT, INSERT, UPDATE (state, updated_at)",
    "chat_messages": "SELECT, INSERT",
    "llm_calls": "SELECT, INSERT",
    "alembic_version": "SELECT",
}

# Not listed: sessions and api_tokens are read to find out who the user is, and llm_calls is
# summed over all users for the daily budget.
USER_OWNED = [
    "profiles",
    "carts",
    "cart_items",
    "order_confirmations",
    "orders",
    "order_items",
    "chat_sessions",
    "chat_messages",
]


def secure_tables() -> None:
    op.execute(f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                CREATE ROLE {APP_ROLE} LOGIN;
            END IF;
            IF EXISTS (
                SELECT FROM pg_roles
                WHERE rolname = '{APP_ROLE}' AND (rolsuper OR rolbypassrls)
            ) THEN
                RAISE EXCEPTION '{APP_ROLE} can bypass row-level security';
            END IF;
        END $$
    """)
    for table, privileges in GRANTS.items():
        op.execute(f"GRANT {privileges} ON {table} TO {APP_ROLE}")
    for table in USER_OWNED:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        # Without a WITH CHECK clause, the same rule also applies to new and changed rows.
        # If app.user_id was never set, the query fails instead of returning nothing.
        op.execute(f"""
            CREATE POLICY own_rows ON {table} TO {APP_ROLE}
            USING (user_id = current_setting('app.user_id')::uuid)
        """)


def upgrade() -> None:
    op.create_table(
        "restaurants",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("cuisine", sa.Text(), nullable=False),
        sa.Column("description_raw", sa.Text(), nullable=False),
        sa.Column("injection_flag", sa.Boolean(), nullable=False),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lng", sa.Double(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.Column("open_hours", sa.Text(), nullable=False),
        sa.Column("is_open", sa.Boolean(), nullable=False),
        sa.Column("price_band", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name=op.f("ck_restaurants_city_known"),
        ),
        sa.CheckConstraint(
            "price_band BETWEEN 1 AND 4", name=op.f("ck_restaurants_price_band_range")
        ),
        sa.CheckConstraint("rating BETWEEN 0 AND 5", name=op.f("ck_restaurants_rating_range")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_restaurants")),
    )
    op.create_index(
        op.f("ix_restaurants_city_cuisine"), "restaurants", ["city", "cuisine"], unique=False
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("email", sa.Text(), nullable=True),
        sa.Column("password_hash", sa.Text(), nullable=True),
        sa.Column("is_eval", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("email = lower(email)", name=op.f("ck_users_email_lowercase")),
        sa.CheckConstraint(
            "is_eval OR (email IS NOT NULL AND password_hash IS NOT NULL)",
            name=op.f("ck_users_can_log_in"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_table(
        "api_tokens",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("prefix", sa.Text(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_api_tokens_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_tokens")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_api_tokens_token_hash")),
    )
    op.create_index(op.f("ix_api_tokens_user_id"), "api_tokens", ["user_id"], unique=False)
    op.create_table(
        "carts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), server_default="active", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("status IN ('active', 'ordered')", name=op.f("ck_carts_status_known")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name=op.f("fk_carts_restaurant_id_restaurants")
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_carts_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_carts")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_carts_id_user_id")),
    )
    op.create_index(
        "uq_carts_one_active_per_user",
        "carts",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_table(
        "chat_sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column(
            "state",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_chat_sessions_user_id_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_sessions")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_chat_sessions_id_user_id")),
    )
    op.create_index(
        "ix_chat_sessions_user_id_updated_at",
        "chat_sessions",
        ["user_id", sa.literal_column("updated_at DESC")],
        unique=False,
    )
    op.create_table(
        "dishes",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("restaurant_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("veg_type", sa.Text(), nullable=False),
        sa.Column("jain_friendly", sa.Boolean(), nullable=False),
        sa.Column("spice_level", sa.SmallInteger(), nullable=False),
        sa.Column("allergens", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("price_paise", sa.Integer(), nullable=False),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("rating", sa.Numeric(precision=2, scale=1), nullable=False),
        sa.CheckConstraint(
            "NOT jain_friendly OR veg_type = 'veg'", name=op.f("ck_dishes_jain_is_veg")
        ),
        sa.CheckConstraint(
            "allergens <@ ARRAY['dairy', 'egg', 'fish', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']",
            name=op.f("ck_dishes_allergens_known"),
        ),
        sa.CheckConstraint(
            "veg_type IN ('veg', 'egg', 'nonveg')", name=op.f("ck_dishes_veg_type_known")
        ),
        sa.CheckConstraint("prep_minutes > 0", name=op.f("ck_dishes_prep_positive")),
        sa.CheckConstraint("price_paise > 0", name=op.f("ck_dishes_price_positive")),
        sa.CheckConstraint("rating BETWEEN 0 AND 5", name=op.f("ck_dishes_rating_range")),
        sa.CheckConstraint("spice_level BETWEEN 0 AND 5", name=op.f("ck_dishes_spice_level_range")),
        sa.ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name=op.f("fk_dishes_restaurant_id_restaurants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dishes")),
    )
    op.create_index(op.f("ix_dishes_restaurant_id"), "dishes", ["restaurant_id"], unique=False)
    op.create_table(
        "llm_calls",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("turn_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_llm_calls_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_llm_calls")),
    )
    op.create_index(op.f("ix_llm_calls_created_at"), "llm_calls", ["created_at"], unique=False)
    op.create_index(op.f("ix_llm_calls_turn_id"), "llm_calls", ["turn_id"], unique=False)
    op.create_table(
        "profiles",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("diet", sa.Text(), nullable=False),
        sa.Column(
            "allergens", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column(
            "unverified_allergens",
            postgresql.ARRAY(sa.Text()),
            server_default=sa.text("'{}'"),
            nullable=False,
        ),
        sa.Column("budget_paise", sa.Integer(), nullable=True),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("address_line", sa.Text(), nullable=False),
        sa.Column("lat", sa.Double(), nullable=False),
        sa.Column("lng", sa.Double(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "allergens <@ ARRAY['dairy', 'egg', 'fish', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']",
            name=op.f("ck_profiles_allergens_known"),
        ),
        sa.CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name=op.f("ck_profiles_city_known"),
        ),
        sa.CheckConstraint(
            "diet IN ('veg', 'eggetarian', 'jain', 'nonveg')", name=op.f("ck_profiles_diet_known")
        ),
        sa.CheckConstraint("budget_paise > 0", name=op.f("ck_profiles_budget_positive")),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_profiles_user_id_users")),
        sa.PrimaryKeyConstraint("user_id", name=op.f("pk_profiles")),
    )
    op.create_table(
        "sessions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("token_hash", sa.LargeBinary(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_sessions_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"], unique=False)
    op.create_table(
        "cart_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.Text(), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 50", name=op.f("ck_cart_items_quantity_range")),
        sa.ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name=op.f("fk_cart_items_cart_id_user_id_carts"),
        ),
        sa.ForeignKeyConstraint(
            ["dish_id"], ["dishes.id"], name=op.f("fk_cart_items_dish_id_dishes")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_cart_items")),
        sa.UniqueConstraint("cart_id", "dish_id", name=op.f("uq_cart_items_cart_id_dish_id")),
    )
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("session_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column(
            "trace", postgresql.JSONB(none_as_null=True, astext_type=sa.Text()), nullable=True
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "role IN ('user', 'assistant')", name=op.f("ck_chat_messages_role_known")
        ),
        sa.ForeignKeyConstraint(
            ["session_id", "user_id"],
            ["chat_sessions.id", "chat_sessions.user_id"],
            name=op.f("fk_chat_messages_session_id_user_id_chat_sessions"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chat_messages")),
    )
    op.create_index(
        op.f("ix_chat_messages_session_id_id"), "chat_messages", ["session_id", "id"], unique=False
    )
    op.create_table(
        "order_confirmations",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=False),
        sa.Column("cart_hash", sa.Text(), nullable=False),
        sa.Column("total_paise", sa.Integer(), nullable=False),
        sa.Column("stage", sa.SmallInteger(), nullable=False),
        sa.Column(
            "reasons", postgresql.ARRAY(sa.Text()), server_default=sa.text("'{}'"), nullable=False
        ),
        sa.Column("parent_id", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "(stage = 1 AND parent_id IS NULL) OR (stage = 2 AND parent_id IS NOT NULL)",
            name=op.f("ck_order_confirmations_stage_has_parent"),
        ),
        sa.CheckConstraint("total_paise > 0", name=op.f("ck_order_confirmations_total_positive")),
        sa.ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name=op.f("fk_order_confirmations_cart_id_user_id_carts"),
        ),
        sa.ForeignKeyConstraint(
            ["parent_id", "user_id"],
            ["order_confirmations.id", "order_confirmations.user_id"],
            name=op.f("fk_order_confirmations_parent_id_user_id_order_confirmations"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_confirmations")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_order_confirmations_id_user_id")),
    )
    op.create_index(
        op.f("ix_order_confirmations_user_id_expires_at"),
        "order_confirmations",
        ["user_id", "expires_at"],
        unique=False,
    )
    op.create_table(
        "orders",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.Text(), nullable=False),
        sa.Column("confirmation_id", sa.Text(), nullable=False),
        sa.Column("total_paise", sa.Integer(), nullable=False),
        sa.Column(
            "address_snapshot",
            postgresql.JSONB(none_as_null=True, astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("prep_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("travel_minutes", sa.SmallInteger(), nullable=False),
        sa.Column("sim_speed", sa.SmallInteger(), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "cancelled_at >= placed_at", name=op.f("ck_orders_cancelled_after_placed")
        ),
        sa.CheckConstraint("prep_minutes > 0", name=op.f("ck_orders_prep_positive")),
        sa.CheckConstraint("sim_speed > 0", name=op.f("ck_orders_sim_speed_positive")),
        sa.CheckConstraint("total_paise > 0", name=op.f("ck_orders_total_positive")),
        sa.CheckConstraint("travel_minutes >= 0", name=op.f("ck_orders_travel_not_negative")),
        sa.ForeignKeyConstraint(
            ["confirmation_id", "user_id"],
            ["order_confirmations.id", "order_confirmations.user_id"],
            name=op.f("fk_orders_confirmation_id_user_id_order_confirmations"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name=op.f("fk_orders_restaurant_id_restaurants")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_orders")),
        sa.UniqueConstraint("confirmation_id", name=op.f("uq_orders_confirmation_id")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_orders_id_user_id")),
    )
    op.create_index(
        "ix_orders_user_id_placed_at",
        "orders",
        ["user_id", sa.literal_column("placed_at DESC")],
        unique=False,
    )
    op.create_table(
        "order_items",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.Text(), nullable=False),
        sa.Column("dish_name", sa.Text(), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.Column("unit_price_paise", sa.Integer(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 50", name=op.f("ck_order_items_quantity_range")),
        sa.CheckConstraint("unit_price_paise > 0", name=op.f("ck_order_items_price_positive")),
        sa.ForeignKeyConstraint(
            ["dish_id"], ["dishes.id"], name=op.f("fk_order_items_dish_id_dishes")
        ),
        sa.ForeignKeyConstraint(
            ["order_id", "user_id"],
            ["orders.id", "orders.user_id"],
            name=op.f("fk_order_items_order_id_user_id_orders"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_order_items")),
        sa.UniqueConstraint("order_id", "dish_id", name=op.f("uq_order_items_order_id_dish_id")),
    )
    secure_tables()
