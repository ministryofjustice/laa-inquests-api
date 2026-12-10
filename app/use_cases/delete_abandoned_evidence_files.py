"""Use case for deleting uploaded evidence files that were never submitted."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.abandoned_evidence_file import AbandonedEvidenceFile, EvidenceFileKind
from app.logging_utils import build_log_extra
from app.ports.claim.delete_claim_evidence_port import DeleteClaimEvidencePort
from app.ports.delete_coroners_letter_port import DeleteCoronersLetterPort
from app.ports.list_abandoned_evidence_files_port import ListAbandonedEvidenceFilesPort
from app.ports.sds_port import SdsPort

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeleteAbandonedEvidenceFilesResult:
    deleted: int
    failed: int


class DeleteAbandonedEvidenceFilesUseCase:
    """Delete evidence files that were uploaded but never submitted."""

    def __init__(
        self,
        list_abandoned_evidence_files_port: ListAbandonedEvidenceFilesPort,
        sds_port: SdsPort,
        delete_coroners_letter_port: DeleteCoronersLetterPort,
        delete_claim_evidence_port: DeleteClaimEvidencePort,
        retention: timedelta,
    ) -> None:
        self.list_abandoned_evidence_files_port = list_abandoned_evidence_files_port
        self.retention = retention
        # Document storage first, then the row: if storage fails the row stays, so the
        # file is retried on the next run instead of being left with no record.
        self._delete_by_kind: dict[
            EvidenceFileKind, Callable[[AbandonedEvidenceFile], None]
        ] = {
            EvidenceFileKind.CORONERS_LETTER: lambda file: (
                sds_port.delete_coroners_letter(file.sds_file_name),
                delete_coroners_letter_port.delete_coroners_letter_by_id(file.file_id),
            ),
            EvidenceFileKind.CLAIM_EVIDENCE: lambda file: (
                sds_port.delete_claim_evidence(file.sds_file_name),
                delete_claim_evidence_port.delete_claim_evidence_by_id(file.file_id),
            ),
        }

    def execute(self, now: datetime) -> DeleteAbandonedEvidenceFilesResult:
        files = self.list_abandoned_evidence_files_port.list_abandoned_evidence_files(
            now - self.retention
        )
        deleted = failed = 0
        for file in files:
            try:
                self._delete_by_kind[file.kind](file)
                deleted += 1
            except Exception:
                failed += 1
                logger.exception(
                    "Abandoned evidence file delete failed",
                    extra=build_log_extra(
                        event="abandoned_evidence_file_delete_failed",
                        file_kind=file.kind,
                        file_id=str(file.file_id),
                    ),
                )
        logger.info(
            "Abandoned evidence file sweep completed",
            extra=build_log_extra(
                event="abandoned_evidence_file_sweep_completed",
                deleted_count=deleted,
                failed_count=failed,
            ),
        )
        return DeleteAbandonedEvidenceFilesResult(deleted=deleted, failed=failed)
