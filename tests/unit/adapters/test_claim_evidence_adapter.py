import uuid

import pytest

from app.adapters.claim_repository_adapter import ClaimRepositoryAdapter
from app.models.claim.index import ClaimEvidence
from tests.factories import (
    create_application,
    create_claim,
    create_claim_cost_template,
    create_claim_evidence,
)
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
        stored = create_claim_evidence(session, office_id="1A234B")

        result = adapter.get_claim_evidence_by_id(stored.claim_evidence_id)

        assert result == create_base_claim_evidence_domain(office_id="1A234B")

    def test_returns_none_when_not_found(self, adapter):
        assert adapter.get_claim_evidence_by_id(uuid.uuid4()) is None

    def test_returns_is_submitted_true_when_evidence_is_linked_to_a_claim(
        self, session, adapter
    ):
        application = create_application(session)
        claim = create_claim(session, application_id=application.application_id)
        stored = create_claim_evidence(session, claim_id=claim.claim_id)

        result = adapter.get_claim_evidence_by_id(stored.claim_evidence_id)

        assert result.is_submitted is True

    def test_returns_is_submitted_true_when_evidence_is_a_claim_cost_template(
        self, session, adapter
    ):
        application = create_application(session)
        claim = create_claim(session, application_id=application.application_id)
        stored = create_claim_evidence(session)
        create_claim_cost_template(
            session,
            claim_id=claim.claim_id,
            claim_cost_template_file_id=stored.claim_evidence_id,
            claim_cost_template_file_name="cost-template.xlsx",
        )

        result = adapter.get_claim_evidence_by_id(stored.claim_evidence_id)

        assert result.is_submitted is True
