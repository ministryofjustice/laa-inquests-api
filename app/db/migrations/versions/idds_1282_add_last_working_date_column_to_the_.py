"""Add last_working_date column to the claims table

Revision ID: 57896f1f254f
Revises: idds_1256_evidence_office_id
Create Date: 2026-11-30 14:25:49.930747

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "57896f1f254f"
down_revision: str | None = "idds_1256_evidence_office_id"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("claim", sa.Column("last_working_date", sa.Date(), nullable=True))


def downgrade() -> None:
    op.drop_column("claim", "last_working_date")

