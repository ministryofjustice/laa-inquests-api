"""Add last_working_date column to the claims table

Revision ID: idds_1282_last_working_date
Revises: idds_1256_evidence_office_id
Create Date: 2026-11-30 14:25:49.930747

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "idds_1282_last_working_date"
down_revision: str | None = "idds_1256_evidence_office_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("claim", sa.Column("last_working_date", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("claim", "last_working_date")

