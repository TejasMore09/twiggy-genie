"""Add the user's own ratings: stars for an order, and a thumb for its dishes.

Both tables belong to one user, so `delete_my_account()` has to delete their rows too.

Revision ID: 0006
Revises: 0005
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None

APP_ROLE = "twiggy_app"

# The list of 0004 with the new tables in front. Rows that others point at come last.
DELETED_IN_ORDER = (
    "dish_ratings",
    "order_ratings",
    "order_items",
    "orders",
    "order_confirmations",
    "cart_items",
    "carts",
    "chat_messages",
    "chat_sessions",
    "sessions",
    "api_tokens",
    "profiles",
    "addresses",
)


def create_order_ratings() -> None:
    op.create_table(
        "order_ratings",
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("stars", sa.SmallInteger(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("stars BETWEEN 1 AND 5", name=op.f("ck_order_ratings_stars_range")),
        # With the user in the key, a rating can only point at an order of the same user.
        sa.ForeignKeyConstraint(
            ["order_id", "user_id"],
            ["orders.id", "orders.user_id"],
            name=op.f("fk_order_ratings_order_id_orders"),
        ),
        sa.PrimaryKeyConstraint("order_id", name=op.f("pk_order_ratings")),
        sa.UniqueConstraint("order_id", "user_id", name=op.f("uq_order_ratings_order_id_user_id")),
    )
    op.create_index(op.f("ix_order_ratings_user_id"), "order_ratings", ["user_id"])


def create_dish_ratings() -> None:
    op.create_table(
        "dish_ratings",
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("dish_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("liked", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["order_id", "user_id"],
            ["order_ratings.order_id", "order_ratings.user_id"],
            name=op.f("fk_dish_ratings_order_id_order_ratings"),
        ),
        # Only a dish that was in this order.
        sa.ForeignKeyConstraint(
            ["order_id", "dish_id"],
            ["order_items.order_id", "order_items.dish_id"],
            name=op.f("fk_dish_ratings_order_id_order_items"),
        ),
        sa.PrimaryKeyConstraint("order_id", "dish_id", name=op.f("pk_dish_ratings")),
    )
    op.create_index(op.f("ix_dish_ratings_user_id"), "dish_ratings", ["user_id"])


def protect(table: str) -> None:
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {table} TO {APP_ROLE}")
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY own_rows ON {table} TO {APP_ROLE}
        USING (user_id = current_setting('app.user_id')::uuid)
    """)


def replace_delete_my_account() -> None:
    """The same function as in 0004, for two more tables. REPLACE keeps who may call it."""
    deletes = "\n".join(
        f"            DELETE FROM public.{table} WHERE user_id = me;" for table in DELETED_IN_ORDER
    )
    op.execute(f"""
        CREATE OR REPLACE FUNCTION delete_my_account() RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            me uuid := current_setting('app.user_id')::uuid;
        BEGIN
            -- Wait for an order or a chat reply that is being saved, and stop new ones.
            PERFORM FROM public.carts WHERE user_id = me FOR UPDATE;
            PERFORM FROM public.chat_sessions WHERE user_id = me FOR UPDATE;
            PERFORM FROM public.users WHERE id = me FOR UPDATE;
{deletes}
            UPDATE public.llm_calls SET user_id = NULL WHERE user_id = me;
            DELETE FROM public.users WHERE id = me;
        END $$
    """)


def upgrade() -> None:
    create_order_ratings()
    create_dish_ratings()
    protect("order_ratings")
    protect("dish_ratings")
    replace_delete_my_account()
