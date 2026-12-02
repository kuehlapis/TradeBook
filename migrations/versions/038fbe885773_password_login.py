"""password login

Revision ID: 038fbe885773
Revises: ccf8b1f16296
Create Date: 2026-11-27 00:36:16.861352

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "038fbe885773"
down_revision: str | Sequence[str] | None = "ccf8b1f16296"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    # Google sign-in is replaced by email + password. Assumes no users yet (none could sign in with Google).
    op.drop_column("users", "google_sub")
    op.add_column("users", sa.Column("password_hash", sa.String, nullable=False))
    op.create_unique_constraint("uq_users_email", "users", ["email"])


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint("uq_users_email", "users")
    op.drop_column("users", "password_hash")
    op.add_column("users", sa.Column("google_sub", sa.String, nullable=False, unique=True))
