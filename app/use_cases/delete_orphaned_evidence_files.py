"""Use case for deleting uploaded evidence files that were never submitted with an application/claim."""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from app.domain.orphaned_evidence_file import EvidenceFileKind, OrphanedEvidenceFile
from app.logging_utils import build_log_extra
from app.ports.claim.delete_claim_evidence_port import DeleteClaimEvidencePort
from app.ports.delete_coroners_letter_port import DeleteCoronersLetterPort
from app.ports.list_orphaned_evidence_files_port import ListOrphanedEvidenceFilesPort
from app.ports.sds_port import SdsPort

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class DeleteOrphanedEvidenceFilesResult:
    deleted: int
    failed: int


class DeleteOrphanedEvidenceFilesUseCase:
    """Delete evidence files that were uploaded but never submitted with an application/claim."""

    def __init__(
        self,
        list_orphaned_evidence_files_port: ListOrphanedEvidenceFilesPort,
        sds_port: SdsPort,
        delete_coroners_letter_port: DeleteCoronersLetterPort,
        delete_claim_evidence_port: DeleteClaimEvidencePort,
        retention: timedelta,
    ) -> None:
        self.list_orphaned_evidence_files_port = list_orphaned_evidence_files_port
        self.retention = retention
        # Document storage first, then the row: if storage fails the row stays, so the
        # file is retried on the next run instead of being left with no record.
        self._delete_by_kind: dict[
            EvidenceFileKind, Callable[[OrphanedEvidenceFile], None]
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

    def execute(self, now: datetime) -> DeleteOrphanedEvidenceFilesResult:
        files = self.list_orphaned_evidence_files_port.list_orphaned_evidence_files(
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
                    "Orphaned evidence file delete failed",
                    extra=build_log_extra(
                        event="orphaned_evidence_file_delete_failed",
                        file_kind=file.kind,
                        file_id=str(file.file_id),
                    ),
                )
        logger.info(
            "Orphaned evidence file sweep completed",
            extra=build_log_extra(
                event="orphaned_evidence_file_sweep_completed",
                deleted_count=deleted,
                failed_count=failed,
            ),
        )
        return DeleteOrphanedEvidenceFilesResult(deleted=deleted, failed=failed)
