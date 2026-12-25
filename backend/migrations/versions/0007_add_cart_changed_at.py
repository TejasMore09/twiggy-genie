"""Remember when a cart was last changed, so that one left in a demo account can be emptied.

The database fills it for the version that runs while this one starts.

Revision ID: 0007
Revises: 0006
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

APP_ROLE = "twiggy_app"


def upgrade() -> None:
    op.add_column(
        "carts",
        sa.Column(
            "changed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
    )
    op.execute(f"GRANT UPDATE (changed_at) ON carts TO {APP_ROLE}")
