"""Shared factories for E2E tests that need DB-persisted records."""

import uuid
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.models.application.index import Application
from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimStatus,
    ClaimType,
    POAType,
    ReasonCode,
)
from app.models.claim.index import (
    Claim,
    ClaimDecision,
    ClaimDecisionAmount,
    ClaimEvidence,
    DecisionReason,
)


def _new_claim_reference() -> str:
    return f"INQC-{uuid.uuid4().hex[:4].upper()}-{uuid.uuid4().hex[:4].upper()}"


def get_application_id(session: Session, laa_reference: str | int) -> int:
    return session.exec(
        select(Application.application_id).where(
            Application.laa_reference == laa_reference
        )
    ).one()


def create_claim_in_db(
    session: Session,
    *,
    application_id: int,
    status: ClaimStatus = ClaimStatus.SUBMITTED,
    submission_date: datetime | None = None,
    total_profit_cost_vat_zero: str = "0.00",
    total_profit_cost_net: str = "100.00",
    total_profit_cost_gross: str = "120.00",
    claim_type: ClaimType = ClaimType.FINAL_BILL,
    claim_reference: str | None = None,
    poa_type: POAType | None = None,
    **overrides,
) -> Claim:
    """Persist a claim with optional field overrides."""
    fields = {
        "application_id": application_id,
        "claim_reference": claim_reference or _new_claim_reference(),
        "claim_type_id": claim_type,
        "status_id": status,
        "submission_date": submission_date or datetime.now(UTC),
        "total_profit_cost_vat_zero": total_profit_cost_vat_zero,
        "total_profit_cost_net": total_profit_cost_net,
        "total_profit_cost_gross": total_profit_cost_gross,
        "poa_type_id": poa_type,
    }
    claim = Claim(**(fields | overrides))
    session.add(claim)
    session.commit()
    session.refresh(claim)
    return claim


def create_claim_decision_in_db(
    session: Session, claim_id: int, decision: ClaimDecisionStatus, **overrides
) -> ClaimDecision:
    """Persist a decision for this claim with optional field overrides."""
    claim_decision = ClaimDecision(claim_id=claim_id, decision=decision, **overrides)
    session.add(claim_decision)
    session.commit()
    session.refresh(claim_decision)
    return claim_decision


def create_decision_reason_in_db(
    session: Session, claim_decision_id: int, **overrides
) -> DecisionReason:
    """Persist a decision reason with optional field overrides."""
    defaults = {
        "reason_code": ReasonCode.MAX_POA_CLAIMS_EXCEEDED,
        "justification": "Too many payment on account claims",
    }
    reason = DecisionReason(
        claim_decision_id=claim_decision_id, **(defaults | overrides)
    )
    session.add(reason)
    session.commit()
    session.refresh(reason)
    return reason


def create_claim_decision_amount_in_db(
    session: Session, claim_decision_id: int, **amounts
) -> ClaimDecisionAmount:
    """Persist decision amounts; ``**amounts`` are ``ClaimDecisionAmount`` fields."""
    decision_amount = ClaimDecisionAmount(
        claim_decision_id=claim_decision_id, **amounts
    )
    session.add(decision_amount)
    session.commit()
    session.refresh(decision_amount)
    return decision_amount


def create_claim_evidence_in_db(session: Session, **overrides) -> ClaimEvidence:
    """Persist claim evidence with optional field overrides."""
    defaults = {
        "sds_file_name": "claim-evidence_abc123.pdf",
        "file_name": "test-claim-evidence.pdf",
        "office_id": "0U651L",
    }
    claim_evidence = ClaimEvidence(**(defaults | overrides))
    session.add(claim_evidence)
    session.commit()
    session.refresh(claim_evidence)
    return claim_evidence
