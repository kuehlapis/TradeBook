"""market history: each stock's last good Yahoo history, for when Yahoo is down

Revision ID: a4c9e7b2d618
Revises: e8a1c5f27d94
Create Date: 2026-12-21 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "a4c9e7b2d618"
down_revision: str | Sequence[str] | None = "e8a1c5f27d94"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "market_history",
        sa.Column("symbol", sa.String, primary_key=True),
        sa.Column("value", JSONB, nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("market_history")
