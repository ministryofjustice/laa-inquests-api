"""Replace invoice details with provider totals (destructive DR drill).

Revision ID: d8a0c7e41f52
Revises: idds_1282_last_working_date
"""

import sqlalchemy as sa
from alembic import context, op
from sqlalchemy.dialects import postgresql

revision = "d8a0c7e41f52"
down_revision = "idds_1282_last_working_date"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if (
        context.get_x_argument(as_dictionary=True).get("provider_payment_rollup_drill")
        != "1"
    ):
        raise RuntimeError(
            "Destructive DR drill: use the local provider payment rollup runner."
        )

    # Prevent writes to invoice rows while copying and replacing the table.
    op.execute("LOCK TABLE claim_payment_extract IN ACCESS EXCLUSIVE MODE")
    op.create_table(
        "provider_rollup_replacement",
        sa.Column("provider_id", sa.Integer(), sa.ForeignKey("provider.provider_id")),
        sa.Column("invoice_date", sa.Date()),
        sa.Column(
            "invoice_type", postgresql.ENUM(name="invoicetypecode", create_type=False)
        ),
        sa.Column("tax_code", postgresql.ENUM(name="taxcode", create_type=False)),
        sa.Column("invoice_amount", sa.Numeric(scale=2), nullable=False),
        sa.PrimaryKeyConstraint(
            "provider_id", "invoice_date", "invoice_type", "tax_code"
        ),
    )
    # A missing provider fails the NOT NULL constraint instead of dropping its payments.
    op.execute("""
        INSERT INTO provider_rollup_replacement
            (provider_id, invoice_date, invoice_type, tax_code, invoice_amount)
        SELECT p.provider_id, e.invoice_date, e.invoice_type, e.tax_code,
               SUM(e.invoice_amount)
        FROM claim_payment_extract e
        LEFT JOIN claim c ON c.claim_id = e.claim_id
        LEFT JOIN application a ON a.application_id = c.application_id
        LEFT JOIN provider p ON p.provider_id = a.provider_id
        GROUP BY p.provider_id, e.invoice_date, e.invoice_type, e.tax_code
    """)
    op.drop_table("claim_payment_extract")
    op.rename_table("provider_rollup_replacement", "claim_payment_extract")


def downgrade() -> None:
    raise RuntimeError(
        "Invoice identifiers were destroyed by the provider rollup; "
        "restore the pre-drill backup instead of downgrading."
    )
