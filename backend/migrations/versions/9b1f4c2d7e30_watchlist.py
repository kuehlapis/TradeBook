"""watchlist

Revision ID: 9b1f4c2d7e30
Revises: 5d2c7e91a4b6
Create Date: 2026-12-20 18:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9b1f4c2d7e30"
down_revision: str | Sequence[str] | None = "5d2c7e91a4b6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "watchlist",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("symbol", sa.String, primary_key=True),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("watchlist")
