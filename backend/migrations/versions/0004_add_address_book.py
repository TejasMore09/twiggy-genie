"""Add the address book, a phone number, a payment preference and account deletion.

The version that runs while this one starts knows nothing of the new columns, so they have a
default or may be empty.

Revision ID: 0004
Revises: 0003
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

APP_ROLE = "twiggy_app"

# Rows that others point at come last.
DELETED_IN_ORDER = (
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


def create_addresses() -> None:
    op.create_table(
        "addresses",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("address_line", sa.Text(), nullable=False),
        sa.Column("locality", sa.Text(), nullable=False),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("lat", sa.Float(), nullable=False),
        sa.Column("lng", sa.Float(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "city IN ('Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune')",
            name=op.f("ck_addresses_city_known"),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name=op.f("fk_addresses_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_addresses")),
        sa.UniqueConstraint("id", "user_id", name=op.f("uq_addresses_id_user_id")),
    )
    op.create_index(op.f("ix_addresses_user_id"), "addresses", ["user_id"])
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON addresses TO {APP_ROLE}")
    op.execute("ALTER TABLE addresses ENABLE ROW LEVEL SECURITY")
    op.execute(f"""
        CREATE POLICY own_rows ON addresses TO {APP_ROLE}
        USING (user_id = current_setting('app.user_id')::uuid)
    """)


def extend_profiles() -> None:
    op.add_column("profiles", sa.Column("phone", sa.Text(), nullable=True))
    op.add_column(
        "profiles",
        sa.Column(
            "payment_preference", sa.Text(), server_default="pay_on_delivery", nullable=False
        ),
    )
    op.add_column("profiles", sa.Column("address_id", sa.Uuid(), nullable=True))
    op.create_check_constraint(
        op.f("ck_profiles_phone_indian_mobile"), "profiles", r"phone ~ '^\+91[6-9][0-9]{9}$'"
    )
    op.create_check_constraint(
        op.f("ck_profiles_payment_preference_known"),
        "profiles",
        "payment_preference IN ('pay_on_delivery', 'upi_demo')",
    )
    # With the user in the key, a profile can only point at an address of the same user.
    op.create_foreign_key(
        op.f("fk_profiles_address_id_addresses"),
        "profiles",
        "addresses",
        ["address_id", "user_id"],
        ["id", "user_id"],
    )


def fill_addresses() -> None:
    op.execute("""
        INSERT INTO addresses (id, user_id, label, address_line, locality, city, lat, lng)
        SELECT gen_random_uuid(), user_id, 'Home', address_line, locality, city, lat, lng
        FROM profiles
    """)
    op.execute("""
        UPDATE profiles SET address_id = addresses.id
        FROM addresses WHERE addresses.user_id = profiles.user_id
    """)


def create_delete_my_account() -> None:
    """The app may not delete orders. It may only call this function, which runs as the owner
    and deletes the rows of one user: the one that the transaction was opened for."""
    # What a model call cost stays, without the user, because it counts towards a daily limit.
    op.alter_column("llm_calls", "user_id", nullable=True)
    deletes = "\n".join(
        f"            DELETE FROM public.{table} WHERE user_id = me;" for table in DELETED_IN_ORDER
    )
    op.execute(f"""
        CREATE FUNCTION delete_my_account() RETURNS void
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
    # Postgres lets everyone call a new function unless told otherwise.
    op.execute("REVOKE ALL ON FUNCTION delete_my_account() FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION delete_my_account() TO {APP_ROLE}")


def upgrade() -> None:
    create_addresses()
    extend_profiles()
    fill_addresses()
    create_delete_my_account()
