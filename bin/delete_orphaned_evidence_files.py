import os
import sys
from datetime import UTC, datetime, timedelta

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.adapters.application_repository_adapter import ApplicationRepositoryAdapter
from app.adapters.claim_repository_adapter import ClaimRepositoryAdapter
from app.adapters.orphaned_evidence_files_repository_adapter import (
    OrphanedEvidenceFilesRepositoryAdapter,
)
from app.config import Config
from app.db import CustomSessionLocal
from app.routers.dependencies.providers import get_sds_port
from app.use_cases.delete_orphaned_evidence_files import (
    DeleteOrphanedEvidenceFilesUseCase,
)


def delete_orphaned_evidence_files() -> None:
    """Delete uploaded evidence files that were never submitted."""
    with CustomSessionLocal() as session:
        use_case = DeleteOrphanedEvidenceFilesUseCase(
            list_orphaned_evidence_files_port=OrphanedEvidenceFilesRepositoryAdapter(
                session=session
            ),
            sds_port=get_sds_port(),
            delete_coroners_letter_port=ApplicationRepositoryAdapter(session=session),
            delete_claim_evidence_port=ClaimRepositoryAdapter(session=session),
            retention=timedelta(hours=Config.ORPHANED_FILE_RETENTION_HOURS),
        )
        use_case.execute(now=datetime.now(UTC))


if __name__ == "__main__":
    delete_orphaned_evidence_files()
