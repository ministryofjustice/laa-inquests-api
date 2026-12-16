"""Builders for domain objects and read models. Nothing here touches a session."""

import uuid
from datetime import UTC, date, datetime
from decimal import Decimal

from app.domain.application_backlog_report import ApplicationBacklogRecord
from app.domain.claim import Claim as DomainClaim
from app.domain.claim_evidence import ClaimEvidence as DomainClaimEvidence
from app.domain.coroners_letter import CoronersLetter as DomainCoronersLetter
from app.models.application.certificate import ApplicationCertificate
from app.models.application.enums import MeritsDecision
from app.models.claim.enums import (
    ClaimType,
    InquestOutcomeCode,
    NumberOfCounselInstructed,
    POAType,
)
from tests.constants import TEST_USER_OFFICE_ID
from tests.factories.application import (
    build_application,
    build_application_proceeding,
    build_application_public_body,
    build_office_address,
)

_UNSET = object()


def build_domain_claim(**overrides) -> DomainClaim:
    """A payment on account claim by default."""
    defaults = {
        "claim_type": ClaimType.PAYMENT_ON_ACCOUNT,
        "net": Decimal("1000.00"),
        "gross": Decimal("1200.00"),
        "vat_zero_total": None,
        "poa_type": POAType.PROFIT_COST,
    }
    return DomainClaim(**(defaults | overrides))


def build_final_bill_domain_claim(**overrides) -> DomainClaim:
    defaults = {
        "claim_type": ClaimType.FINAL_BILL,
        "poa_type": None,
        "inquest_outcomes": (InquestOutcomeCode.NATURAL_CAUSES,),
        "cost_template_file_id": uuid.uuid4(),
        "cost_template_file_name": "costs.xlsx",
        "has_counsel_been_paid": True,
        "has_alternative_funding": False,
        "has_recovery_costs_awarded": True,
        "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
        "financial_recovery_cost": Decimal("200.00"),
        "financial_recovery_damages": Decimal("300.00"),
        "financial_recovery_interest": Decimal("50.00"),
        "paying_party": "Test Council",
        "number_of_counsel_instructed": NumberOfCounselInstructed.TWO,
        "last_working_date": date(2000, 1, 1),
    }
    return build_domain_claim(**(defaults | overrides))


def build_domain_coroners_letter(**overrides) -> DomainCoronersLetter:
    defaults = {
        "sds_file_name": "coroners-letter_abc123.pdf",
        "file_name": "test-coroners-letter.pdf",
        "office_id": TEST_USER_OFFICE_ID,
    }
    return DomainCoronersLetter(**(defaults | overrides))


def build_domain_claim_evidence(**overrides) -> DomainClaimEvidence:
    defaults = {
        "sds_file_name": "claim-evidence_abc123.pdf",
        "file_name": "test-claim-evidence.pdf",
        "office_id": TEST_USER_OFFICE_ID,
    }
    return DomainClaimEvidence(**(defaults | overrides))


def build_application_backlog_record(**overrides) -> ApplicationBacklogRecord:
    defaults = {
        "laa_reference": "INQ-AAA-001",
        "merits_decision": MeritsDecision.SUBMITTED,
        "created_at": datetime(2026, 1, 1, tzinfo=UTC),
        "firm_code": "123",
        "office_id": "T3STID",
        "proceeding_description": "Inquest",
        "matter_type": "INQUESTS",
        "potential_duplicate_applications": [],
    }
    return ApplicationBacklogRecord(**(defaults | overrides))


def build_certificate(
    application=_UNSET,
    application_proceeding=_UNSET,
    public_bodies=_UNSET,
    **overrides,
) -> ApplicationCertificate:
    """Build a certificate from an application graph, as the certificate use case does."""
    if application is _UNSET:
        application = build_application()
    if application_proceeding is _UNSET:
        application_proceeding = build_application_proceeding()
    if public_bodies is _UNSET:
        public_bodies = [build_application_public_body()]

    today = datetime.now(tz=UTC).date()
    proceeding = application_proceeding.proceeding
    client_address = (
        application.client.correspondence_address or application.client.home_address
    )
    defaults = {
        "client_name": f"{application.client.client_first_name} {application.client.client_last_name}",
        "client_address": client_address,
        "firm_name": application.provider.firm_code,
        "office_address": build_office_address(),
        "opponent_details": [body.public_body_description for body in public_bodies],
        "guardian_name": "Not applicable",
        "guardian_address": "Not applicable",
        "laa_reference": application.laa_reference,
        "date_created": application_proceeding.certificate_issue_date or today,
        "certificate_type": proceeding.certificate_type,
        "status": application.status,
        "effective_date": application_proceeding.certificate_start_date or today,
        "end_date": None,
        "reinstatement_date": None,
        "cost_limitation": str(proceeding.substantive_cost_limitation),
        "cost_limitation_effective_date": (
            application_proceeding.substantive_cost_limitation_effective_date or today
        ),
        "certificate_limitation": "Not applicable",
        "proceeding_name": proceeding.proceeding_name,
        "proceeding_description": proceeding.proceeding_description,
        "category_of_law": proceeding.category_of_law,
        "current_proceeding_status": application.status,
        "date_work_can_commence": application_proceeding.certificate_start_date
        or today,
        "proceeding_end_date": None,
        "client_involvement_type": "Applicant",
        "level_of_service": proceeding.level_of_service,
        "date_current_level_of_service_effective": (
            application_proceeding.certificate_start_date or today
        ),
        "previous_level_of_service": "Not applicable",
        "date_previous_level_of_service_effective": "Not applicable",
        "scope_limitation_heading": proceeding.scope_limitation_heading,
        "scope_limitation_description": proceeding.scope_description,
    }
    return ApplicationCertificate(**(defaults | overrides))
