"""admin and invites

Revision ID: 5d2c7e91a4b6
Revises: 038fbe885773
Create Date: 2026-12-20 15:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "5d2c7e91a4b6"
down_revision: str | Sequence[str] | None = "038fbe885773"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("users", sa.Column("is_admin", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("must_change_password", sa.Boolean, nullable=False, server_default=sa.false()))
    op.add_column("users", sa.Column("session_version", sa.Integer, nullable=False, server_default="0"))
    op.create_table(
        "invites",
        sa.Column("code_hash", sa.String, primary_key=True),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("used_at", sa.DateTime(timezone=True)),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("invites")
    op.drop_column("users", "session_version")
    op.drop_column("users", "must_change_password")
    op.drop_column("users", "is_admin")
