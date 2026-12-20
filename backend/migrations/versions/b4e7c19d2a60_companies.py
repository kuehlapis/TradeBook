"""companies: names to match misspelled searches against

Revision ID: b4e7c19d2a60
Revises: f2b6d8a13c57
Create Date: 2026-12-21 00:30:00

"""

import csv
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "b4e7c19d2a60"
down_revision: str | Sequence[str] | None = "f2b6d8a13c57"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    companies = op.create_table(
        "companies",
        sa.Column("symbol", sa.String, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
    )
    # US shares from Nasdaq's symbol directory and Singapore's from SGX, both as of 21 December 2026.
    with (Path(__file__).parent.parent / "companies.csv").open(encoding="utf-8", newline="") as file:
        op.bulk_insert(companies, list(csv.DictReader(file)))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("companies")  # pg_trgm stays: something else may use it
