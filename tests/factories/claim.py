"""Factories for the claim graph.

``build_*`` returns an unsaved instance. ``create_*`` saves it and commits by default;
pass ``commit=False`` to flush only. Callers pass parent keys such as ``application_id``
or ``claim_id`` as overrides.
"""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from sqlmodel import Session

from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimStatus,
    ClaimType,
    InquestOutcomeCode,
    InvoiceTypeCode,
    POAType,
    ReasonCode,
    TaxCode,
)
from app.models.claim.index import (
    Claim,
    ClaimCostTemplate,
    ClaimDecision,
    ClaimDecisionAmount,
    ClaimEvidence,
    ClaimInquestOutcome,
    ClaimPaymentExtract,
    DecisionReason,
)
from tests.constants import TEST_USER_OFFICE_ID
from tests.factories._common import new_claim_reference, new_invoice_number, persist


def build_claim(**overrides) -> Claim:
    defaults = {
        "claim_reference": new_claim_reference(),
        "claim_type_id": ClaimType.FINAL_BILL,
        "status_id": ClaimStatus.SUBMITTED,
        "submission_date": datetime(2026, 1, 1, tzinfo=UTC),
        "total_profit_cost_vat_zero": "0.00",
        "total_profit_cost_net": "100.00",
        "total_profit_cost_gross": "120.00",
        "poa_type_id": None,
    }
    fields = defaults | overrides
    # A claim always has a reference, even when a caller forwards an unset (None) one.
    if fields["claim_reference"] is None:
        fields["claim_reference"] = defaults["claim_reference"]
    return Claim(**fields)


def create_claim(session: Session, *, commit: bool = True, **overrides) -> Claim:
    """Persist a claim submitted now, unless a ``submission_date`` is given."""
    if overrides.get("submission_date") is None:
        overrides["submission_date"] = datetime.now(UTC)
    return persist(session, build_claim(**overrides), commit=commit)


def build_poa_claim(**overrides) -> Claim:
    """An in-memory payment on account claim with fixed, easily recognised values."""
    defaults = {
        "claim_id": 1,
        "application_id": 1,
        "claim_reference": "INQC-0000-0001",
        "claim_type_id": ClaimType.PAYMENT_ON_ACCOUNT,
        "submission_date": datetime(2026, 1, 1, tzinfo=UTC),
        "total_profit_cost_net": Decimal("1000.00"),
        "total_profit_cost_gross": Decimal("1200.00"),
        "total_profit_cost_vat_zero": Decimal("500.00"),
        "poa_type_id": POAType.PROFIT_COST,
    }
    return build_claim(**(defaults | overrides))


def build_claim_decision(**overrides) -> ClaimDecision:
    defaults = {"decision": ClaimDecisionStatus.REJECT}
    return ClaimDecision(**(defaults | overrides))


def create_claim_decision(
    session: Session, *, commit: bool = True, **overrides
) -> ClaimDecision:
    return persist(session, build_claim_decision(**overrides), commit=commit)


def build_decision_reason(**overrides) -> DecisionReason:
    defaults = {
        "reason_code": ReasonCode.MAX_POA_CLAIMS_EXCEEDED,
        "justification": "Too many payment on account claims",
    }
    return DecisionReason(**(defaults | overrides))


def create_decision_reason(
    session: Session, *, commit: bool = True, **overrides
) -> DecisionReason:
    return persist(session, build_decision_reason(**overrides), commit=commit)


def build_claim_decision_amount(**overrides) -> ClaimDecisionAmount:
    return ClaimDecisionAmount(**overrides)


def create_claim_decision_amount(
    session: Session, *, commit: bool = True, **overrides
) -> ClaimDecisionAmount:
    return persist(session, build_claim_decision_amount(**overrides), commit=commit)


def build_claim_evidence(**overrides) -> ClaimEvidence:
    defaults = {
        "sds_file_name": "claim-evidence_abc123.pdf",
        "file_name": "test-claim-evidence.pdf",
        "office_id": TEST_USER_OFFICE_ID,
    }
    return ClaimEvidence(**(defaults | overrides))


def create_claim_evidence(
    session: Session, *, commit: bool = True, **overrides
) -> ClaimEvidence:
    return persist(session, build_claim_evidence(**overrides), commit=commit)


def build_claim_payment_extract(**overrides) -> ClaimPaymentExtract:
    defaults = {
        "sequence_number": 1,
        "invoice_number": new_invoice_number(),
        "invoice_amount": Decimal("100.00"),
        "invoice_date": date(2025, 3, 10),
        "invoice_type": InvoiceTypeCode.FINAL_BILL_FEES,
        "tax_code": TaxCode.GB_VAT_20,
    }
    return ClaimPaymentExtract(**(defaults | overrides))


def create_claim_payment_extract(
    session: Session, *, commit: bool = True, **overrides
) -> ClaimPaymentExtract:
    return persist(session, build_claim_payment_extract(**overrides), commit=commit)


def build_claim_cost_template(**overrides) -> ClaimCostTemplate:
    defaults = {
        "claim_cost_template_file_id": uuid.uuid4(),
        "claim_cost_template_file_name": "claim_cost_template.xlsx",
    }
    return ClaimCostTemplate(**(defaults | overrides))


def create_claim_cost_template(
    session: Session, *, commit: bool = True, **overrides
) -> ClaimCostTemplate:
    return persist(session, build_claim_cost_template(**overrides), commit=commit)


def build_claim_inquest_outcome(**overrides) -> ClaimInquestOutcome:
    defaults = {"inquest_outcome_id": InquestOutcomeCode.NATURAL_CAUSES}
    return ClaimInquestOutcome(**(defaults | overrides))


def create_claim_inquest_outcome(
    session: Session, *, commit: bool = True, **overrides
) -> ClaimInquestOutcome:
    return persist(session, build_claim_inquest_outcome(**overrides), commit=commit)
