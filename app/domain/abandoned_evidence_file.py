import uuid
from dataclasses import dataclass
from enum import StrEnum


class EvidenceFileKind(StrEnum):
    CORONERS_LETTER = "CORONERS_LETTER"
    CLAIM_EVIDENCE = "CLAIM_EVIDENCE"


@dataclass(frozen=True)
class AbandonedEvidenceFile:
    """An uploaded file that was never submitted and is past the retention period."""

    kind: EvidenceFileKind
    file_id: uuid.UUID
    sds_file_name: str
