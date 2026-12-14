"""Factories for audit events."""

from sqlmodel import Session

from app.models.audit.enums import ApplicationPageType, ReportType
from app.models.audit.index import ReportAudit, ViewApplicationPagesAudit
from tests.factories._common import persist


def build_report_audit(**overrides) -> ReportAudit:
    defaults = {
        "user_email_address": "caseworker@example.com",
        "report_type": ReportType.CLAIMS_BACKLOG,
        "parameters": None,
    }
    return ReportAudit(**(defaults | overrides))


def create_report_audit(
    session: Session, *, commit: bool = True, **overrides
) -> ReportAudit:
    return persist(session, build_report_audit(**overrides), commit=commit)


def build_view_application_pages_audit(**overrides) -> ViewApplicationPagesAudit:
    defaults = {
        "user_email_address": "caseworker@example.com",
        "laa_reference": "INQ-YYY-YYY",
        "page": ApplicationPageType.OVERVIEW,
    }
    return ViewApplicationPagesAudit(**(defaults | overrides))


def create_view_application_pages_audit(
    session: Session, *, commit: bool = True, **overrides
) -> ViewApplicationPagesAudit:
    return persist(
        session, build_view_application_pages_audit(**overrides), commit=commit
    )
