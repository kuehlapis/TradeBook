"""trade events

Revision ID: a78eaf1dfddb
Revises:
Create Date: 2026-11-27 00:02:29.549923

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

# revision identifiers, used by Alembic.
revision: str = "a78eaf1dfddb"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "trade_events",
        sa.Column("seq", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("event_id", sa.String, nullable=False, unique=True),
        sa.Column("kind", sa.String, nullable=False),
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", JSONB, nullable=False),
    )
    # Append-only: the database itself refuses edits and deletes, whatever the app code does.
    op.execute("""
        CREATE FUNCTION reject_change() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'trade_events is append-only: add a correcting event instead';
        END $$ LANGUAGE plpgsql;
    """)
    op.execute("""
        CREATE TRIGGER trade_events_append_only
        BEFORE UPDATE OR DELETE ON trade_events
        FOR EACH ROW EXECUTE FUNCTION reject_change();
    """)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("trade_events")
    op.execute("DROP FUNCTION reject_change()")
