"""users

Revision ID: ccf8b1f16296
Revises: a78eaf1dfddb
Create Date: 2026-11-27 00:15:55.938125

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "ccf8b1f16296"
down_revision: str | Sequence[str] | None = "a78eaf1dfddb"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "users",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("google_sub", sa.String, nullable=False, unique=True),  # Google's stable user id; emails can change
        sa.Column("email", sa.String, nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    # NOT NULL fails if dev rows exist without an owner: run `docker compose down -v` to reset local data.
    op.add_column("trade_events", sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False))
    op.create_index("ix_trade_events_user_id", "trade_events", ["user_id"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_trade_events_user_id", "trade_events")
    op.drop_column("trade_events", "user_id")
    op.drop_table("users")
