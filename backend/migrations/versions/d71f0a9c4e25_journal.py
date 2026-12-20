"""journal

Revision ID: d71f0a9c4e25
Revises: c3a8e5f01b62
Create Date: 2026-12-20 22:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d71f0a9c4e25"
down_revision: str | Sequence[str] | None = "c3a8e5f01b62"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "journal",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("symbol", sa.String, nullable=False),
        sa.Column("trade_id", sa.String, nullable=True),
        sa.Column("note", sa.Text, nullable=False),
        sa.Column("image", sa.LargeBinary, nullable=False),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("journal")
