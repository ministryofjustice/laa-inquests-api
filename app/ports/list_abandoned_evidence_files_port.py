from abc import ABC, abstractmethod
from datetime import datetime

from app.domain.abandoned_evidence_file import AbandonedEvidenceFile


class ListAbandonedEvidenceFilesPort(ABC):
    @abstractmethod
    def list_abandoned_evidence_files(
        self, uploaded_before: datetime
    ) -> list[AbandonedEvidenceFile]:
        """List unsubmitted evidence files uploaded before the given time."""
        ...
