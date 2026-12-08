"""Seed synthetic final bills into a database after the provider rollup migration."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlmodel import Session, select

from app.db import CustomSessionLocal
from app.domain.pay_in_full import PayInFullClaim
from app.models.application.index import Application, CoronersLetter, Provider
from app.models.claim.enums import ClaimType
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

DRILL_REVISION = "d8a0c7e41f52"
CLAIM_COUNT = 1000
PROVIDER_COUNT = 20
PAYMENT_DAYS = 25
SEED_LETTER_ID = UUID("44f60f35-709e-44ba-bed5-5e7b88287943")


def seed_final_bill(
    session: Session,
    *,
    case: str,
    claim: str,
    provider: Provider,
    submitted_at: datetime,
    gross: Decimal,
    paid: bool,
    letter_id: UUID,
) -> None:
    application = _create_granted_application(
        session,
        laa_reference=case,
        coroners_letter=CoronersLetter(
            coroners_letter_id=letter_id,
            sds_file_name=f"seed-{case}-coroners-letter",
            file_name="coroners-letter.pdf",
            office_id=provider.office_id,
        ),
        **_named_party_fields(),
        correspondence_address=_named_address(),
        home_address=_named_address(),
        provider=provider,
        recipient_name="Synthetic Recipient",
        submitted_at=submitted_at - timedelta(days=30),
    )
    net = (gross / Decimal("1.20")).quantize(Decimal("0.01"))
    _ClaimSeeder(session, application).final_bill(
        _FinalBillClaimSpec(
            claim_reference=claim,
            submitted_at=submitted_at,
            paid=paid,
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


def seed_provider_payment_rollup(
    session_factory: SessionFactory = CustomSessionLocal,
) -> None:
    with session_factory() as session:
        if session.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalars().all() != [DRILL_REVISION]:
            raise RuntimeError(f"Seed requires Alembic revision {DRILL_REVISION}.")

        if session.get(CoronersLetter, SEED_LETTER_ID) is not None:
            return
        case_references = [f"INQ-DRB-{index:03X}" for index in range(CLAIM_COUNT)]
        existing = session.exec(
            select(Application.laa_reference)
            .where(Application.laa_reference.in_(case_references))
            .limit(1)
        ).first()
        if existing is not None:
            raise RuntimeError(f"Drill seed case reference {existing} already exists.")

        providers = [
            Provider(
                firm_code=SEED_FIRM_CODE,
                office_id=SEED_OFFICE_ID,
                email_address=f"drill-{index:02d}@example.invalid",
            )
            for index in range(PROVIDER_COUNT)
        ]
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        for index, case in enumerate(case_references):
            day, provider_index = divmod(index, PROVIDER_COUNT)
            seed_final_bill(
                session,
                case=case,
                claim=f"INQC-DRBL-{index:04X}",
                provider=providers[provider_index],
                submitted_at=today - timedelta(days=1 + day % PAYMENT_DAYS),
                gross=Decimal(100 + index % 137) * Decimal("1.20"),
                paid=True,
                letter_id=SEED_LETTER_ID if index == 0 else uuid4(),
            )
        session.commit()


if __name__ == "__main__":
    seed_provider_payment_rollup()
