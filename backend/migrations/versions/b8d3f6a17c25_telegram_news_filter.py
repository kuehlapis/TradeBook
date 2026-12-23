"""telegram news filter: what each user left out of the bot's news

Revision ID: b8d3f6a17c25
Revises: a4c9e7b2d618
Create Date: 2026-12-24 12:00:00

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "b8d3f6a17c25"
down_revision: str | Sequence[str] | None = "a4c9e7b2d618"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("telegram", sa.Column("news_hidden", postgresql.JSONB, nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("telegram", "news_hidden")
