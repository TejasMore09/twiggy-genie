"""Remember in which language a user wants Genie's answers.

Revision ID: 0008
Revises: 0007
"""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # The app may already change every column of a profile, so it needs no new right.
    op.add_column(
        "profiles",
        sa.Column("reply_language", sa.Text(), server_default="match", nullable=False),
    )
    op.create_check_constraint(
        op.f("ck_profiles_reply_language_known"),
        "profiles",
        "reply_language IN ('match', 'hinglish', 'english')",
    )
