from datetime import datetime

from sqlmodel import Session, select

from app.adapters.evidence_file_queries import (
    claim_evidence_is_submitted,
    coroners_letter_is_submitted,
)
from app.domain.orphaned_evidence_file import EvidenceFileKind, OrphanedEvidenceFile
from app.models.application.index import CoronersLetter
from app.models.claim.index import ClaimEvidence
from app.ports.list_orphaned_evidence_files_port import ListOrphanedEvidenceFilesPort


class OrphanedEvidenceFilesRepositoryAdapter(ListOrphanedEvidenceFilesPort):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_orphaned_evidence_files(
        self, uploaded_before: datetime
    ) -> list[OrphanedEvidenceFile]:
        coroners_letters = self.session.exec(
            select(CoronersLetter).where(
                CoronersLetter.created_at < uploaded_before,
                ~coroners_letter_is_submitted(),
            )
        ).all()
        claim_evidence = self.session.exec(
            select(ClaimEvidence).where(
                ClaimEvidence.created_at < uploaded_before,
                ~claim_evidence_is_submitted(),
            )
        ).all()
        return [
            *(
                OrphanedEvidenceFile(
                    kind=EvidenceFileKind.CORONERS_LETTER,
                    file_id=letter.coroners_letter_id,
                    sds_file_name=letter.sds_file_name,
                )
                for letter in coroners_letters
            ),
            *(
                OrphanedEvidenceFile(
                    kind=EvidenceFileKind.CLAIM_EVIDENCE,
                    file_id=evidence.claim_evidence_id,
                    sds_file_name=evidence.sds_file_name,
                )
                for evidence in claim_evidence
            ),
        ]
