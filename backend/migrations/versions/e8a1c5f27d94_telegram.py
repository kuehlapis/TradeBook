"""telegram: which chat may see whose portfolio

Revision ID: e8a1c5f27d94
Revises: b4e7c19d2a60
Create Date: 2026-12-21 02:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e8a1c5f27d94"
down_revision: str | Sequence[str] | None = "b4e7c19d2a60"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "telegram",
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), primary_key=True),
        sa.Column("chat_id", sa.BigInteger, unique=True),
        sa.Column("session_version", sa.Integer, nullable=False),
        sa.Column("code_hash", sa.String, unique=True),
        sa.Column("code_expires", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("telegram")
