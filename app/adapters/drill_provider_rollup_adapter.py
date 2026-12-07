from sqlalchemy import text
from sqlmodel import Session

from app.domain.payment_extract import PaymentExtractLine
from app.models.claim.index import ClaimPaymentExtract
from app.ports.claim.create_payment_extract_port import CreatePaymentExtractPort


class DrillProviderRollupAdapter(CreatePaymentExtractPort):
    """Local exercise only: record amounts without retaining invoice identity."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def create_payment_extract(
        self, claim_id: int, lines: list[PaymentExtractLine]
    ) -> list[ClaimPaymentExtract]:
        provider_id = self.session.execute(
            text("""
                SELECT p.provider_id
                FROM claim c
                JOIN application a ON a.application_id = c.application_id
                JOIN provider p ON p.provider_id = a.provider_id
                WHERE c.claim_id = :claim_id
            """),
            {"claim_id": claim_id},
        ).scalar_one()
        self.session.execute(
            text("""
                INSERT INTO claim_payment_extract
                    (provider_id, invoice_date, invoice_type, tax_code, invoice_amount)
                VALUES (:provider_id, :invoice_date, :invoice_type, :tax_code, :amount)
                ON CONFLICT (provider_id, invoice_date, invoice_type, tax_code)
                DO UPDATE SET invoice_amount =
                    claim_payment_extract.invoice_amount + EXCLUDED.invoice_amount
            """),
            [
                {
                    "provider_id": provider_id,
                    "invoice_date": line.invoice_date,
                    "invoice_type": line.invoice_type.name,
                    "tax_code": line.tax_code.name,
                    "amount": line.invoice_amount,
                }
                for line in lines
            ],
        )
        return []  # No invoice-level records were created.
