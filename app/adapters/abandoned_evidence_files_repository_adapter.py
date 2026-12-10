from datetime import datetime

from sqlmodel import Session, select

from app.adapters.evidence_file_queries import (
    claim_evidence_is_submitted,
    coroners_letter_is_submitted,
)
from app.domain.abandoned_evidence_file import AbandonedEvidenceFile, EvidenceFileKind
from app.models.application.index import CoronersLetter
from app.models.claim.index import ClaimEvidence
from app.ports.list_abandoned_evidence_files_port import ListAbandonedEvidenceFilesPort


class AbandonedEvidenceFilesRepositoryAdapter(ListAbandonedEvidenceFilesPort):
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_abandoned_evidence_files(
        self, uploaded_before: datetime
    ) -> list[AbandonedEvidenceFile]:
        # Files without created_at were uploaded before it existed and are never matched.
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
                AbandonedEvidenceFile(
                    kind=EvidenceFileKind.CORONERS_LETTER,
                    file_id=letter.coroners_letter_id,
                    sds_file_name=letter.sds_file_name,
                )
                for letter in coroners_letters
            ),
            *(
                AbandonedEvidenceFile(
                    kind=EvidenceFileKind.CLAIM_EVIDENCE,
                    file_id=evidence.claim_evidence_id,
                    sds_file_name=evidence.sds_file_name,
                )
                for evidence in claim_evidence
            ),
        ]
