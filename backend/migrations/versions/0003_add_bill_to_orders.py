"""Split the total into subtotal and discount, and record the payment method.

No confirmation or order exists yet, so the new columns need no default.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("order_confirmations", "orders"):
        op.add_column(table, sa.Column("subtotal_paise", sa.Integer(), nullable=False))
        op.add_column(table, sa.Column("discount_paise", sa.Integer(), nullable=False))
        op.add_column(table, sa.Column("payment_method", sa.Text(), nullable=False))
        op.create_check_constraint(
            op.f(f"ck_{table}_total_adds_up"),
            table,
            "discount_paise >= 0 AND total_paise = subtotal_paise - discount_paise",
        )
        op.create_check_constraint(
            op.f(f"ck_{table}_payment_method_known"),
            table,
            "payment_method IN ('pay_on_delivery', 'upi_demo')",
        )
