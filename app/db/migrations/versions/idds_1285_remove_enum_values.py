"""IDDS-1285 remove unused history event enum values

Removes CLAIM_FINAL_BILL_PAID_EMAIL and POA_AUTO_APPROVE_EMAIL_SENT
from the historyeventreference enum as they are no longer used.

Revision ID: idds_1285_remove_enum_values
Revises: idds_1086_replace_proceedings
Create Date: 2026-12-08 10:00:00.000000

"""

from collections.abc import Sequence

from alembic import op
from sqlalchemy import text

# revision identifiers, used by Alembic.
revision: str = "idds_1285_remove_enum_values"
down_revision: str | Sequence[str] | None = "idds_1086_replace_proceedings"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

NEW_VALUES = [
    "APPLICATION_ASSESSMENT_COMPLETED",
    "APPLICATION_GRANTED_EMAIL",
    "APPLICATION_GRANTED_LETTER",
    "APPLICATION_REFUSED",
    "APPLICATION_SUBMISSION_CONFIRMATION",
    "APPLICATION_SUBMITTED",
    "CASE_NOTE_ADDED",
    "CERTIFICATE_CREATED",
    "CLAIM_APPROVED_EMAIL",
    "CLAIM_ASSESSMENT_COMPLETED",
    "CLAIM_REJECTED_EMAIL",
    "CLAIM_SUBMISSION_CONFIRMATION",
    "CLAIM_SUBMITTED",
    "INTERESTED_PARTY_UPDATED",
    "POA_AUTO_APPROVED",
    "POA_AUTO_REJECTED",
]

OLD_VALUES = [
    "APPLICATION_ASSESSMENT_COMPLETED",
    "APPLICATION_GRANTED_EMAIL",
    "APPLICATION_GRANTED_LETTER",
    "APPLICATION_REFUSED",
    "APPLICATION_SUBMISSION_CONFIRMATION",
    "APPLICATION_SUBMITTED",
    "CASE_NOTE_ADDED",
    "CERTIFICATE_CREATED",
    "CLAIM_APPROVED_EMAIL",
    "CLAIM_ASSESSMENT_COMPLETED",
    "CLAIM_FINAL_BILL_PAID_EMAIL",
    "CLAIM_REJECTED_EMAIL",
    "CLAIM_SUBMISSION_CONFIRMATION",
    "CLAIM_SUBMITTED",
    "INTERESTED_PARTY_UPDATED",
    "POA_AUTO_APPROVED",
    "POA_AUTO_APPROVE_EMAIL_SENT",
    "POA_AUTO_REJECTED",
]


def upgrade() -> None:
    # We need to: 1) create new enum, 2) cast column, 3) drop old enum.
    connection = op.get_bind()

    # 1
    new_enum_values = ", ".join(f"'{v}'" for v in NEW_VALUES)
    connection.execute(
        text(f"CREATE TYPE historyeventreference_new AS ENUM ({new_enum_values})")
    )

    # 2
    connection.execute(
        text(
            "ALTER TABLE history_event ALTER COLUMN event_reference "
            "TYPE historyeventreference_new USING event_reference::text::historyeventreference_new"
        )
    )

    # 3
    connection.execute(text("DROP TYPE historyeventreference"))
    connection.execute(
        text("ALTER TYPE historyeventreference_new RENAME TO historyeventreference")
    )


def downgrade() -> None:
    # Reverse above
    connection = op.get_bind()

    # 1
    old_enum_values = ", ".join(f"'{v}'" for v in OLD_VALUES)
    connection.execute(
        text(f"CREATE TYPE historyeventreference_new AS ENUM ({old_enum_values})")
    )

    # 2
    connection.execute(
        text(
            "ALTER TABLE history_event ALTER COLUMN event_reference "
            "TYPE historyeventreference_new USING event_reference::text::historyeventreference_new"
        )
    )

    # 3
    connection.execute(text("DROP TYPE historyeventreference"))
    connection.execute(
        text("ALTER TYPE historyeventreference_new RENAME TO historyeventreference")
    )
