import uuid

import pytest

from app.adapters.claim_repository_adapter import ClaimRepositoryAdapter
from app.models.claim.index import ClaimCostTemplate, ClaimEvidence
from tests.e2e.factories import (
    create_claim_evidence_in_db,
    create_claim_in_db,
)
from tests.factories import create_application
from tests.unit.factories import create_base_claim_evidence_domain


@pytest.fixture
def adapter(session):
    return ClaimRepositoryAdapter(session)


class TestSaveUploadedClaimEvidence:
    def test_stores_office_id(self, session, adapter):
        claim_evidence_id = adapter.save_uploaded_claim_evidence(
            create_base_claim_evidence_domain(office_id="1A234B")
        )

        saved = session.get(ClaimEvidence, claim_evidence_id)
        assert saved.office_id == "1A234B"


class TestGetClaimEvidenceById:
    def test_returns_domain_claim_evidence_when_found(self, session, adapter):
        stored = create_claim_evidence_in_db(session, office_id="1A234B")

        result = adapter.get_claim_evidence_by_id(stored.claim_evidence_id)

        assert result == create_base_claim_evidence_domain(office_id="1A234B")

    def test_returns_none_when_not_found(self, adapter):
        assert adapter.get_claim_evidence_by_id(uuid.uuid4()) is None

    def test_returns_is_submitted_true_when_evidence_is_linked_to_a_claim(
        self, session, adapter
    ):
        application = create_application(session)
        claim = create_claim_in_db(session, application_id=application.application_id)
        stored = create_claim_evidence_in_db(session, claim_id=claim.claim_id)

        result = adapter.get_claim_evidence_by_id(stored.claim_evidence_id)

        assert result.is_submitted is True

    def test_returns_is_submitted_true_when_evidence_is_a_claim_cost_template(
        self, session, adapter
    ):
        application = create_application(session)
        claim = create_claim_in_db(session, application_id=application.application_id)
        stored = create_claim_evidence_in_db(session)
        session.add(
            ClaimCostTemplate(
                claim_id=claim.claim_id,
                claim_cost_template_file_id=stored.claim_evidence_id,
                claim_cost_template_file_name="cost-template.xlsx",
            )
        )
        session.commit()

        result = adapter.get_claim_evidence_by_id(stored.claim_evidence_id)

        assert result.is_submitted is True
