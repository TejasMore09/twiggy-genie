"""Add group orders: friends choose dishes, and the host orders them.

This is the first place where one user sees rows of another, so the database decides who:

- Only members see a group, its members and its items.
- Nobody can write a member. The one way in is `join_group()`, which needs the code.
- Everybody changes only their own items, and only the host changes the group.

A friend gets no right to anything else of the host. The cart, the address and the orders keep
their policy "own rows only".

Revision ID: 0009
Revises: 0008
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

APP_ROLE = "twiggy_app"
ME = "current_setting('app.user_id')::uuid"
ALLERGENS = "'dairy', 'egg', 'fish', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut'"
MAX_MEMBERS = 10

# The list of 0006, without the tables of a group. Rows that others point at come last.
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


def create_group_orders() -> None:
    op.create_table(
        "group_orders",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("restaurant_id", sa.Text(), nullable=False),
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("diet", sa.Text(), nullable=False),
        sa.Column("allergens", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("unverified_allergens", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("status", sa.Text(), server_default="open", nullable=False),
        sa.Column("cart_id", sa.Uuid(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('open', 'closed', 'ordered', 'cancelled', 'expired')",
            name=op.f("ck_group_orders_status_known"),
        ),
        sa.CheckConstraint(
            "diet IN ('veg', 'eggetarian', 'jain', 'nonveg')",
            name=op.f("ck_group_orders_diet_known"),
        ),
        sa.CheckConstraint(
            f"allergens <@ ARRAY[{ALLERGENS}]", name=op.f("ck_group_orders_allergens_known")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_group_orders_user_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"],
            ["restaurants.id"],
            name=op.f("fk_group_orders_restaurant_id_restaurants"),
        ),
        # With the user in the key, a group can only point at a cart of its host.
        sa.ForeignKeyConstraint(
            ["cart_id", "user_id"],
            ["carts.id", "carts.user_id"],
            name=op.f("fk_group_orders_cart_id_user_id_carts"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_group_orders")),
        sa.UniqueConstraint("code", name=op.f("uq_group_orders_code")),
    )
    op.create_index(
        "uq_group_orders_one_open_per_host",
        "group_orders",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'open'"),
    )


def create_group_members() -> None:
    op.create_table(
        "group_members",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["group_id"], ["group_orders.id"], name=op.f("fk_group_members_group_id_group_orders")
        ),
        sa.ForeignKeyConstraint(
            ["user_id"], ["users.id"], name=op.f("fk_group_members_user_id_users")
        ),
        sa.PrimaryKeyConstraint("group_id", "user_id", name=op.f("pk_group_members")),
    )
    op.create_index(op.f("ix_group_members_user_id"), "group_members", ["user_id"])


def create_group_items() -> None:
    op.create_table(
        "group_items",
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("dish_id", sa.Text(), nullable=False),
        sa.Column("quantity", sa.SmallInteger(), nullable=False),
        sa.CheckConstraint("quantity BETWEEN 1 AND 50", name=op.f("ck_group_items_quantity_range")),
        # Only a member can have items.
        sa.ForeignKeyConstraint(
            ["group_id", "user_id"],
            ["group_members.group_id", "group_members.user_id"],
            name=op.f("fk_group_items_group_id_user_id_group_members"),
        ),
        sa.ForeignKeyConstraint(
            ["dish_id"], ["dishes.id"], name=op.f("fk_group_items_dish_id_dishes")
        ),
        sa.PrimaryKeyConstraint("group_id", "user_id", "dish_id", name=op.f("pk_group_items")),
    )
    op.create_index(op.f("ix_group_items_user_id"), "group_items", ["user_id"])


def create_functions() -> None:
    # A policy on `group_members` that reads `group_members` would never end. This function reads
    # it as the owner, and only says whether the current user is in it.
    op.execute(f"""
        CREATE FUNCTION is_group_member(wanted uuid) RETURNS boolean
        LANGUAGE sql STABLE SECURITY DEFINER SET search_path = '' AS $$
            SELECT EXISTS (
                SELECT FROM public.group_members WHERE group_id = wanted AND user_id = {ME}
            )
        $$
    """)
    # A wrong, an expired and a closed code all give no row. Who is in already gets back in, also
    # later, because they can see the group anyway.
    op.execute(f"""
        CREATE FUNCTION join_group(wanted text, OUT joined uuid, OUT is_full boolean)
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            me uuid := {ME};
            chosen public.group_orders;
        BEGIN
            is_full := false;
            -- The lock makes two friends who join at the same moment wait for each other.
            SELECT * INTO chosen FROM public.group_orders WHERE code = wanted FOR UPDATE;
            IF NOT FOUND THEN
                RETURN;
            END IF;
            IF EXISTS (
                SELECT FROM public.group_members WHERE group_id = chosen.id AND user_id = me
            ) THEN
                joined := chosen.id;
                RETURN;
            END IF;
            IF chosen.status <> 'open' OR chosen.expires_at <= now() THEN
                RETURN;
            END IF;
            IF (SELECT count(*) FROM public.group_members WHERE group_id = chosen.id)
                >= {MAX_MEMBERS} THEN
                is_full := true;
                RETURN;
            END IF;
            -- The others see the first name, and nothing else of the profile.
            INSERT INTO public.group_members (group_id, user_id, display_name)
            SELECT chosen.id, me, split_part(display_name, ' ', 1)
            FROM public.profiles WHERE user_id = me;
            joined := chosen.id;
        END $$
    """)
    for function in ("is_group_member(uuid)", "join_group(text)"):
        op.execute(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC")
        op.execute(f"GRANT EXECUTE ON FUNCTION {function} TO {APP_ROLE}")


def protect() -> None:
    for table in ("group_orders", "group_members", "group_items"):
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(f"GRANT SELECT, INSERT, UPDATE (status, cart_id) ON group_orders TO {APP_ROLE}")
    op.execute(f"GRANT SELECT ON group_members TO {APP_ROLE}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE (quantity), DELETE ON group_items TO {APP_ROLE}")

    op.execute(f"""
        CREATE POLICY members_read ON group_orders FOR SELECT TO {APP_ROLE}
        USING (user_id = {ME} OR is_group_member(id))
    """)
    op.execute(f"""
        CREATE POLICY host_starts ON group_orders FOR INSERT TO {APP_ROLE}
        WITH CHECK (user_id = {ME})
    """)
    op.execute(f"""
        CREATE POLICY host_changes ON group_orders FOR UPDATE TO {APP_ROLE}
        USING (user_id = {ME})
    """)
    for table in ("group_members", "group_items"):
        op.execute(f"""
            CREATE POLICY members_read ON {table} FOR SELECT TO {APP_ROLE}
            USING (is_group_member(group_id))
        """)
    op.execute(f"""
        CREATE POLICY own_items_in ON group_items FOR INSERT TO {APP_ROLE}
        WITH CHECK (user_id = {ME})
    """)
    op.execute(f"""
        CREATE POLICY own_items_change ON group_items FOR UPDATE TO {APP_ROLE}
        USING (user_id = {ME})
    """)
    op.execute(f"""
        CREATE POLICY own_items_out ON group_items FOR DELETE TO {APP_ROLE}
        USING (user_id = {ME})
    """)


def replace_delete_my_account() -> None:
    """As in 0006. A group ends with the account of its host, with what the friends chose. A
    friend who leaves takes their own dishes along."""
    deletes = "\n".join(
        f"            DELETE FROM public.{table} WHERE user_id = me;" for table in DELETED_IN_ORDER
    )
    op.execute(f"""
        CREATE OR REPLACE FUNCTION delete_my_account() RETURNS void
        LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
        DECLARE
            me uuid := {ME};
            mine uuid[];
        BEGIN
            -- Wait for an order or a chat reply that is being saved, and stop new ones.
            PERFORM FROM public.carts WHERE user_id = me FOR UPDATE;
            PERFORM FROM public.chat_sessions WHERE user_id = me FOR UPDATE;
            PERFORM FROM public.users WHERE id = me FOR UPDATE;
            -- And for a friend who is joining.
            PERFORM FROM public.group_orders WHERE user_id = me FOR UPDATE;
            mine := ARRAY(SELECT id FROM public.group_orders WHERE user_id = me);
            DELETE FROM public.group_items WHERE user_id = me OR group_id = ANY (mine);
            DELETE FROM public.group_members WHERE user_id = me OR group_id = ANY (mine);
            DELETE FROM public.group_orders WHERE user_id = me;
{deletes}
            UPDATE public.llm_calls SET user_id = NULL WHERE user_id = me;
            DELETE FROM public.users WHERE id = me;
        END $$
    """)


def upgrade() -> None:
    create_group_orders()
    create_group_members()
    create_group_items()
    create_functions()
    protect()
    replace_delete_my_account()
