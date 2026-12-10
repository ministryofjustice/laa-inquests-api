"""SQL conditions for whether an uploaded evidence file belongs to a submission.

Shared by the provider delete guards and the abandoned file sweep, so the two can never
disagree about which files are safe to delete.
"""

from sqlalchemy import ColumnElement, or_
from sqlmodel import exists

from app.models.application.index import Application, CoronersLetter
from app.models.claim.index import ClaimCostTemplate, ClaimEvidence


def coroners_letter_is_submitted() -> ColumnElement[bool]:
    return exists().where(
        Application.coroners_letter_id == CoronersLetter.coroners_letter_id
    )


def claim_evidence_is_submitted() -> ColumnElement[bool]:
    return or_(
        ClaimEvidence.claim_id.is_not(None),
        # A submitted final bill template keeps claim_id NULL; it is linked only
        # through claim_cost_template.
        exists().where(
            ClaimCostTemplate.claim_cost_template_file_id
            == ClaimEvidence.claim_evidence_id
        ),
    )
