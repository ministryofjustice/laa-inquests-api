"""IDDS-1285 convert datetime columns to timestamptz

Converts the following 7 columns from timestamp to timestamptz:
- application.created_at
- application.updated_at
- claim.submission_date
- claim_decision.created_at
- claim_payment_extract.created_at
- history_event.timestamp
- report_audit_event.timestamp

Existing values are assumed to be UTC.

Revision ID: idds_1285_fix_datetime_tz
Revises: idds_1285_remove_enum_values
Create Date: 2026-12-08 10:05:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "idds_1285_fix_datetime_tz"
down_revision: str | Sequence[str] | None = "idds_1285_remove_enum_values"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        "ALTER INDEX ix_view_application_pages_audit_event "
        "RENAME TO ix_view_application_pages_audit_event_timestamp"
    )

    # Convert application.created_at
    op.alter_column(
        "application",
        "created_at",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )

    # Convert application.updated_at
    op.alter_column(
        "application",
        "updated_at",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="updated_at AT TIME ZONE 'UTC'",
    )

    # Convert claim.submission_date
    op.alter_column(
        "claim",
        "submission_date",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="submission_date AT TIME ZONE 'UTC'",
    )

    # Convert claim_decision.created_at
    op.alter_column(
        "claim_decision",
        "created_at",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=True,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )

    # Convert claim_payment_extract.created_at
    op.alter_column(
        "claim_payment_extract",
        "created_at",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=True,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )

    # Convert history_event.timestamp
    op.alter_column(
        "history_event",
        "timestamp",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="timestamp AT TIME ZONE 'UTC'",
    )

    # Convert report_audit_event.timestamp
    op.alter_column(
        "report_audit_event",
        "timestamp",
        existing_type=sa.DateTime(),
        type_=sa.DateTime(timezone=True),
        existing_nullable=False,
        postgresql_using="timestamp AT TIME ZONE 'UTC'",
    )


def downgrade() -> None:
    # Convert report_audit_event.timestamp back to timestamp
    op.alter_column(
        "report_audit_event",
        "timestamp",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="timestamp AT TIME ZONE 'UTC'",
    )

    # Convert history_event.timestamp back to timestamp
    op.alter_column(
        "history_event",
        "timestamp",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="timestamp AT TIME ZONE 'UTC'",
    )

    # Convert claim_payment_extract.created_at back to timestamp
    op.alter_column(
        "claim_payment_extract",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=True,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )

    # Convert claim_decision.created_at back to timestamp
    op.alter_column(
        "claim_decision",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=True,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )

    # Convert claim.submission_date back to timestamp
    op.alter_column(
        "claim",
        "submission_date",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="submission_date AT TIME ZONE 'UTC'",
    )

    # Convert application.updated_at back to timestamp
    op.alter_column(
        "application",
        "updated_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="updated_at AT TIME ZONE 'UTC'",
    )

    # Convert application.created_at back to timestamp
    op.alter_column(
        "application",
        "created_at",
        existing_type=sa.DateTime(timezone=True),
        type_=sa.DateTime(),
        existing_nullable=False,
        postgresql_using="created_at AT TIME ZONE 'UTC'",
    )
    op.execute(
        "ALTER INDEX ix_view_application_pages_audit_event_timestamp "
        "RENAME TO ix_view_application_pages_audit_event"
    )
