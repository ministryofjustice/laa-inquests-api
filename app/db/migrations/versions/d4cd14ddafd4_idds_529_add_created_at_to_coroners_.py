"""idds_529_add_created_at_to_coroners_letter_and_claim_evidence

Revision ID: d4cd14ddafd4
Revises: idds_1285_fix_datetime_tz
Create Date: 2026-12-10 15:46:15.851953

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "d4cd14ddafd4"
down_revision: str | None = "idds_1285_fix_datetime_tz"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Existing rows are left with a NULL created_at so the orphaned file sweep skips them.
TABLES = ("coroners_letter", "claim_evidence")


def upgrade() -> None:
    for table in TABLES:
        op.add_column(
            table, sa.Column("created_at", sa.DateTime(timezone=True), nullable=True)
        )
        op.create_index(
            op.f(f"ix_{table}_created_at"), table, ["created_at"], unique=False
        )


def downgrade() -> None:
    for table in TABLES:
        op.drop_index(op.f(f"ix_{table}_created_at"), table_name=table)
        op.drop_column(table, "created_at")
