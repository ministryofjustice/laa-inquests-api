import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, call

import pytest

from app.domain.abandoned_evidence_file import AbandonedEvidenceFile, EvidenceFileKind
from app.ports.claim.delete_claim_evidence_port import DeleteClaimEvidencePort
from app.ports.delete_coroners_letter_port import DeleteCoronersLetterPort
from app.ports.list_abandoned_evidence_files_port import ListAbandonedEvidenceFilesPort
from app.ports.sds_port import SdsPort
from app.use_cases.delete_abandoned_evidence_files import (
    DeleteAbandonedEvidenceFilesResult,
    DeleteAbandonedEvidenceFilesUseCase,
)

NOW = datetime(2026, 12, 9, 2, 0, tzinfo=UTC)
RETENTION = timedelta(hours=24)

CORONERS_LETTER = AbandonedEvidenceFile(
    kind=EvidenceFileKind.CORONERS_LETTER,
    file_id=uuid.uuid4(),
    sds_file_name="letter.pdf",
)
CLAIM_EVIDENCE = AbandonedEvidenceFile(
    kind=EvidenceFileKind.CLAIM_EVIDENCE,
    file_id=uuid.uuid4(),
    sds_file_name="evidence.pdf",
)


@pytest.fixture
def ports() -> MagicMock:
    """One parent mock, so calls across all ports are recorded in order."""
    ports = MagicMock()
    ports.attach_mock(MagicMock(spec=ListAbandonedEvidenceFilesPort), "list")
    ports.attach_mock(MagicMock(spec=SdsPort), "sds")
    ports.attach_mock(MagicMock(spec=DeleteCoronersLetterPort), "coroners_letters")
    ports.attach_mock(MagicMock(spec=DeleteClaimEvidencePort), "claim_evidence")
    return ports


def _sweep(ports: MagicMock, *files: AbandonedEvidenceFile):
    ports.list.list_abandoned_evidence_files.return_value = list(files)
    use_case = DeleteAbandonedEvidenceFilesUseCase(
        list_abandoned_evidence_files_port=ports.list,
        sds_port=ports.sds,
        delete_coroners_letter_port=ports.coroners_letters,
        delete_claim_evidence_port=ports.claim_evidence,
        retention=RETENTION,
    )
    return use_case.execute(now=NOW)


def test_lists_files_uploaded_before_the_retention_period(ports):
    _sweep(ports)

    ports.list.list_abandoned_evidence_files.assert_called_once_with(NOW - RETENTION)


def test_deletes_each_file_from_document_storage_before_its_database_row(ports):
    result = _sweep(ports, CORONERS_LETTER, CLAIM_EVIDENCE)

    assert ports.mock_calls[1:] == [
        call.sds.delete_coroners_letter("letter.pdf"),
        call.coroners_letters.delete_coroners_letter_by_id(CORONERS_LETTER.file_id),
        call.sds.delete_claim_evidence("evidence.pdf"),
        call.claim_evidence.delete_claim_evidence_by_id(CLAIM_EVIDENCE.file_id),
    ]
    assert result == DeleteAbandonedEvidenceFilesResult(deleted=2, failed=0)


def test_keeps_the_database_row_and_carries_on_when_a_file_fails_to_delete(ports):
    ports.sds.delete_coroners_letter.side_effect = RuntimeError("SDS unavailable")

    result = _sweep(ports, CORONERS_LETTER, CLAIM_EVIDENCE)

    ports.coroners_letters.delete_coroners_letter_by_id.assert_not_called()
    ports.claim_evidence.delete_claim_evidence_by_id.assert_called_once_with(
        CLAIM_EVIDENCE.file_id
    )
    assert result == DeleteAbandonedEvidenceFilesResult(deleted=1, failed=1)
