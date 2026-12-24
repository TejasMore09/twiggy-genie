"""Add the offers of restaurants, and let a cart, a preview and an order name one.

The new columns may be empty, so the version that runs while this one starts can still write.
The seed fills the table. Deleting an account needs no change: no offer belongs to a user.

Revision ID: 0005
Revises: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

APP_ROLE = "twiggy_app"


def create_offers() -> None:
    op.create_table(
        "offers",
        sa.Column("code", sa.Text(), nullable=False),
        sa.Column("restaurant_id", sa.Text(), nullable=False),
        sa.Column("percent", sa.SmallInteger(), nullable=True),
        sa.Column("max_discount_paise", sa.Integer(), nullable=True),
        sa.Column("amount_paise", sa.Integer(), nullable=True),
        sa.Column("min_total_paise", sa.Integer(), nullable=False),
        sa.CheckConstraint(
            "(percent IS NULL) = (max_discount_paise IS NULL)"
            " AND (percent IS NULL) <> (amount_paise IS NULL)",
            name=op.f("ck_offers_one_kind"),
        ),
        sa.CheckConstraint("percent BETWEEN 1 AND 50", name=op.f("ck_offers_percent_range")),
        sa.CheckConstraint(
            "min_total_paise > 0 AND amount_paise > 0 AND max_discount_paise > 0",
            name=op.f("ck_offers_amounts_positive"),
        ),
        sa.ForeignKeyConstraint(
            ["restaurant_id"], ["restaurants.id"], name=op.f("fk_offers_restaurant_id_restaurants")
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_offers")),
        sa.UniqueConstraint("restaurant_id", name=op.f("uq_offers_restaurant_id")),
        # So that a cart can only point at an offer of its own restaurant.
        sa.UniqueConstraint("code", "restaurant_id", name=op.f("uq_offers_code_restaurant_id")),
    )
    op.execute(f"GRANT SELECT ON offers TO {APP_ROLE}")


def extend_carts() -> None:
    op.add_column("carts", sa.Column("offer_code", sa.Text(), nullable=True))
    op.create_foreign_key(
        op.f("fk_carts_offer_code_offers"),
        "carts",
        "offers",
        ["offer_code", "restaurant_id"],
        ["code", "restaurant_id"],
    )
    op.execute(f"GRANT UPDATE (offer_code) ON carts TO {APP_ROLE}")


def extend_orders() -> None:
    for table in ("order_confirmations", "orders"):
        op.add_column(table, sa.Column("offer_code", sa.Text(), nullable=True))
        op.create_foreign_key(
            op.f(f"fk_{table}_offer_code_offers"), table, "offers", ["offer_code"], ["code"]
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_discount_has_offer"),
            table,
            "discount_paise = 0 OR offer_code IS NOT NULL",
        )


def upgrade() -> None:
    create_offers()
    extend_carts()
    extend_orders()
