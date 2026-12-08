"""Seed synthetic final bills into a database at the pre-rollup Alembic revision."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlmodel import select

from app.db import CustomSessionLocal
from app.domain.pay_in_full import PayInFullClaim
from app.domain.payment_extract import PaymentExtractLine
from app.models.application.index import Application, CoronersLetter, Provider
from app.models.claim.enums import ClaimType
from app.models.claim.index import Claim
from bin.seed_dev import (
    SEED_FIRM_CODE,
    SEED_OFFICE_ID,
    SessionFactory,
    _ClaimSeeder,
    _create_granted_application,
    _FinalBillClaimSpec,
    _named_address,
    _named_party_fields,
)

BASE_REVISION = "idds_1282_last_working_date"
SUBMITTED_AT = datetime(2026, 12, 7, tzinfo=UTC)
SEED_LETTER_ID = UUID("dbc13650-9436-4b62-a29f-b4cd9525ef67")
CASES = (
    ("INQ-DRL-001", "INQC-D000-0001", Decimal("100.00")),
    ("INQ-DRL-002", "INQC-D000-0002", Decimal("60.00")),
    ("INQ-DRL-003", "INQC-D000-0003", Decimal("40.00")),
)


class _PreRollupClaimSeeder(_ClaimSeeder):
    def _store_payment_extracts(
        self,
        claim: Claim,
        decided_at: datetime,
        extract_lines: list[PaymentExtractLine],
    ) -> None:
        # This seed targets the old schema even after the application's writer changes.
        for line in extract_lines:
            self.db_session.execute(
                text("""
                    INSERT INTO claim_payment_extract
                        (claim_id, sequence_number, invoice_number, invoice_amount,
                         invoice_date, invoice_type, tax_code, created_at)
                    VALUES (:claim_id, :sequence_number, :invoice_number, :invoice_amount,
                            :invoice_date, :invoice_type, :tax_code, :created_at)
                """),
                {
                    "claim_id": claim.claim_id,
                    "sequence_number": line.sequence_number,
                    "invoice_number": line.invoice_number,
                    "invoice_amount": line.invoice_amount,
                    "invoice_date": line.invoice_date,
                    "invoice_type": line.invoice_type.name,
                    "tax_code": line.tax_code.name,
                    "created_at": decided_at,
                },
            )


def seed_provider_payment_rollup(
    session_factory: SessionFactory = CustomSessionLocal,
) -> None:
    with session_factory() as session:
        if session.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalars().all() != [BASE_REVISION]:
            raise RuntimeError(f"Seed requires Alembic revision {BASE_REVISION}.")

        case_references = [case for case, _, _ in CASES]
        existing = session.exec(
            select(Application.laa_reference).where(
                Application.laa_reference.in_(case_references)
            )
        ).all()
        seed_letter = session.get(CoronersLetter, SEED_LETTER_ID)
        if set(existing) == set(case_references) and seed_letter is not None:
            return
        if existing or seed_letter is not None:
            raise RuntimeError("Drill seed references already exist; seed refused.")

        provider = Provider(
            firm_code=SEED_FIRM_CODE,
            office_id=SEED_OFFICE_ID,
            email_address="drill@example.invalid",
        )
        for index, (case, claim, gross) in enumerate(CASES):
            application = _create_granted_application(
                session,
                laa_reference=case,
                coroners_letter=CoronersLetter(
                    coroners_letter_id=SEED_LETTER_ID if index == 0 else uuid4(),
                    sds_file_name=f"seed-{case}-coroners-letter",
                    file_name="coroners-letter.pdf",
                    office_id=provider.office_id,
                ),
                **_named_party_fields(),
                correspondence_address=_named_address(),
                home_address=_named_address(),
                provider=provider,
                recipient_name="Synthetic Recipient",
                submitted_at=SUBMITTED_AT - timedelta(days=30),
            )
            net = (gross / Decimal("1.20")).quantize(Decimal("0.01"))
            _PreRollupClaimSeeder(session, application).final_bill(
                _FinalBillClaimSpec(
                    claim_reference=claim,
                    submitted_at=SUBMITTED_AT,
                    paid=index < 2,
                    profit_cost_net=net,
                    profit_cost_gross=gross,
                    approved_amounts=PayInFullClaim(
                        claim_type_id=ClaimType.FINAL_BILL,
                        profit_cost_net=net,
                        profit_cost_gross=gross,
                        disbursement_net=Decimal("0.00"),
                        disbursement_gross=Decimal("0.00"),
                    ),
                )
            )
        session.commit()


if __name__ == "__main__":
    seed_provider_payment_rollup()
