"""watchlist hidden: a stock someone holds but took off their watchlist

Revision ID: f2b6d8a13c57
Revises: d71f0a9c4e25
Create Date: 2026-12-20 23:30:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "f2b6d8a13c57"
down_revision: str | Sequence[str] | None = "d71f0a9c4e25"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("watchlist", sa.Column("hidden", sa.Boolean, nullable=False, server_default=sa.false()))


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DELETE FROM watchlist WHERE hidden")  # otherwise they would come back as starred
    op.drop_column("watchlist", "hidden")
