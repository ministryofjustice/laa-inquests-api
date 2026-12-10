"""E2E tests for the job that deletes uploaded evidence files that were never submitted."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from sqlmodel import Session, SQLModel

from app.adapters.abandoned_evidence_files_repository_adapter import (
    AbandonedEvidenceFilesRepositoryAdapter,
)
from app.adapters.application_repository_adapter import ApplicationRepositoryAdapter
from app.adapters.claim_repository_adapter import ClaimRepositoryAdapter
from app.models.application.index import CoronersLetter
from app.models.claim.index import ClaimCostTemplate, ClaimEvidence
from app.use_cases.delete_abandoned_evidence_files import (
    DeleteAbandonedEvidenceFilesUseCase,
)
from tests.e2e.factories import (
    create_application_in_db,
    create_claim_evidence_in_db,
    create_claim_in_db,
    create_coroners_letter_in_db,
)

RUN_TIME = datetime(2026, 12, 9, 2, 0, tzinfo=UTC)
RETENTION = timedelta(hours=24)
OLDER_THAN_RETENTION = RUN_TIME - RETENTION - timedelta(hours=1)
NEWER_THAN_RETENTION = RUN_TIME - timedelta(hours=1)

UploadedFile = CoronersLetter | ClaimEvidence


def _unsubmitted_coroners_letter(created_at: datetime | None):
    def create(session: Session) -> UploadedFile:
        return create_coroners_letter_in_db(session, created_at=created_at)

    return create


def _unsubmitted_claim_evidence(created_at: datetime | None):
    def create(session: Session) -> UploadedFile:
        return create_claim_evidence_in_db(session, created_at=created_at)

    return create


def _coroners_letter_on_a_submitted_application(session: Session) -> UploadedFile:
    coroners_letter = create_coroners_letter_in_db(
        session, created_at=OLDER_THAN_RETENTION
    )
    create_application_in_db(
        session, coroners_letter_id=coroners_letter.coroners_letter_id
    )
    return coroners_letter


def _claim_evidence_on_a_submitted_claim(session: Session) -> UploadedFile:
    claim = create_claim_in_db(
        session, application_id=create_application_in_db(session).application_id
    )
    return create_claim_evidence_in_db(
        session, created_at=OLDER_THAN_RETENTION, claim_id=claim.claim_id
    )


def _final_bill_template_on_a_submitted_claim(session: Session) -> UploadedFile:
    # A submitted final bill template keeps claim_id NULL; it is linked only through
    # claim_cost_template.
    template = create_claim_evidence_in_db(session, created_at=OLDER_THAN_RETENTION)
    claim = create_claim_in_db(
        session, application_id=create_application_in_db(session).application_id
    )
    session.add(
        ClaimCostTemplate(
            claim_id=claim.claim_id,
            claim_cost_template_file_id=template.claim_evidence_id,
            claim_cost_template_file_name=template.file_name,
        )
    )
    session.commit()
    return template


def _build_sweep(
    session: Session,
) -> tuple[DeleteAbandonedEvidenceFilesUseCase, MagicMock]:
    """Wire the sweep with real repositories and a mocked document store."""
    sds_port = MagicMock()
    use_case = DeleteAbandonedEvidenceFilesUseCase(
        list_abandoned_evidence_files_port=AbandonedEvidenceFilesRepositoryAdapter(
            session=session
        ),
        sds_port=sds_port,
        delete_coroners_letter_port=ApplicationRepositoryAdapter(session=session),
        delete_claim_evidence_port=ClaimRepositoryAdapter(session=session),
        retention=RETENTION,
    )
    return use_case, sds_port


def _primary_key(uploaded_file: UploadedFile):
    if isinstance(uploaded_file, CoronersLetter):
        return uploaded_file.coroners_letter_id
    return uploaded_file.claim_evidence_id


def _still_stored(session: Session, model: type[SQLModel], primary_key) -> bool:
    session.expire_all()
    return session.get(model, primary_key) is not None


def _sds_deleted(sds_port: MagicMock, sds_file_name: str) -> bool:
    sds_calls = [
        *sds_port.delete_coroners_letter.call_args_list,
        *sds_port.delete_claim_evidence.call_args_list,
    ]
    return any(sds_file_name in call.args for call in sds_calls)


@pytest.mark.parametrize(
    ("create_uploaded_file", "expect_deleted"),
    [
        pytest.param(
            _unsubmitted_coroners_letter(OLDER_THAN_RETENTION),
            True,
            id="unsubmitted coroners letter older than the retention period",
        ),
        pytest.param(
            _unsubmitted_claim_evidence(OLDER_THAN_RETENTION),
            True,
            id="unsubmitted claim evidence older than the retention period",
        ),
        pytest.param(
            _unsubmitted_coroners_letter(NEWER_THAN_RETENTION),
            False,
            id="unsubmitted coroners letter newer than the retention period",
        ),
        pytest.param(
            _unsubmitted_claim_evidence(None),
            False,
            id="file uploaded before created_at existed",
        ),
        pytest.param(
            _coroners_letter_on_a_submitted_application,
            False,
            id="coroners letter on a submitted application",
        ),
        pytest.param(
            _claim_evidence_on_a_submitted_claim,
            False,
            id="claim evidence on a submitted claim",
        ),
        pytest.param(
            _final_bill_template_on_a_submitted_claim,
            False,
            id="final bill template on a submitted claim",
        ),
    ],
)
def test_sweep_deletes_only_abandoned_evidence_files(
    session: Session,
    create_uploaded_file: Callable[[Session], UploadedFile],
    expect_deleted: bool,
):
    uploaded_file = create_uploaded_file(session)
    model, primary_key = type(uploaded_file), _primary_key(uploaded_file)
    sds_file_name = uploaded_file.sds_file_name
    use_case, sds_port = _build_sweep(session)

    use_case.execute(now=RUN_TIME)

    assert _still_stored(session, model, primary_key) is not expect_deleted
    assert _sds_deleted(sds_port, sds_file_name) is expect_deleted
