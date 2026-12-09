"""Replace client has_applied_previously with previous_application_answer

Revision ID: idds_1281_prev_app_answer
Revises: idds_1282_last_working_date
Create Date: 2026-12-08 15:10:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "idds_1281_prev_app_answer"
down_revision: str | None = "idds_1282_last_working_date"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


previous_application_answer_enum = sa.Enum(
    "YES", "NO", "DONT_KNOW", name="previousapplicationanswer"
)


def upgrade() -> None:
    previous_application_answer_enum.create(op.get_bind(), checkfirst=True)
    op.add_column(
        "client",
        sa.Column(
            "previous_application_answer",
            previous_application_answer_enum,
            nullable=True,
        ),
    )
    op.execute(
        "UPDATE client SET previous_application_answer = "
        "CAST(CASE WHEN has_applied_previously THEN 'YES' ELSE 'NO' END "
        "AS previousapplicationanswer)"
    )
    op.alter_column("client", "previous_application_answer", nullable=False)
    op.drop_column("client", "has_applied_previously")


def downgrade() -> None:
    op.add_column(
        "client",
        sa.Column("has_applied_previously", sa.Boolean(), nullable=True),
    )
    # DONT_KNOW cannot be represented by the boolean, so it reads as false (as it did before).
    op.execute(
        "UPDATE client SET has_applied_previously = "
        "(previous_application_answer = 'YES')"
    )
    op.alter_column("client", "has_applied_previously", nullable=False)
    op.drop_column("client", "previous_application_answer")
    previous_application_answer_enum.drop(op.get_bind(), checkfirst=True)
