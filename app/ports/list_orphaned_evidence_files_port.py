from abc import ABC, abstractmethod
from datetime import datetime

from app.domain.orphaned_evidence_file import OrphanedEvidenceFile


class ListOrphanedEvidenceFilesPort(ABC):
    @abstractmethod
    def list_orphaned_evidence_files(
        self, uploaded_before: datetime
    ) -> list[OrphanedEvidenceFile]:
        """List unsubmitted evidence files uploaded before the given time."""
        ...
