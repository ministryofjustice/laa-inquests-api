from unittest.mock import ANY, MagicMock

import pytest

from app.models.audit.enums import ReportType
from app.routers.dependencies.report_audit_event_factory import ReportAuditEventFactory
from tests.factories import build_report_audit


def test_builds_report_audit_event_for_the_report_type():
    audit_event = ReportAuditEventFactory(report_type=ReportType.CLAIMS_BACKLOG)(
        user_email_address="user@example.com",
        request=MagicMock(query_params={}),
    )

    assert audit_event == build_report_audit(
        timestamp=ANY,
        user_email_address="user@example.com",
        report_type=ReportType.CLAIMS_BACKLOG,
        parameters=None,
    )


def test_payment_extract_audit_event_records_query_parameters():
    query_params = {"from": "2024-01-01", "to": "2024-01-31"}

    audit_event = ReportAuditEventFactory(report_type=ReportType.PAYMENT_EXTRACT)(
        user_email_address="user@example.com",
        request=MagicMock(query_params=query_params),
    )

    assert audit_event.parameters == query_params


def test_ogd_costs_audit_event_records_query_parameters():
    query_params = {"from": "2024-01-01", "to": "2024-03-30"}

    audit_event = ReportAuditEventFactory(report_type=ReportType.OGD_COSTS)(
        user_email_address="user@example.com",
        request=MagicMock(query_params=query_params),
    )

    assert audit_event.report_type == ReportType.OGD_COSTS
    assert audit_event.parameters == query_params


def test_cost_limit_forecast_audit_event_records_query_parameters():
    query_params = {"from": "2024-01-01", "to": "2024-12-31"}

    audit_event = ReportAuditEventFactory(report_type=ReportType.COST_LIMIT_FORECAST)(
        user_email_address="user@example.com",
        request=MagicMock(query_params=query_params),
    )

    assert audit_event.report_type == ReportType.COST_LIMIT_FORECAST
    assert audit_event.parameters == query_params


def test_decisions_audit_event_records_query_parameters():
    query_params = {"from": "2024-01-01", "to": "2024-01-31"}

    audit_event = ReportAuditEventFactory(report_type=ReportType.DECISIONS)(
        user_email_address="user@example.com",
        request=MagicMock(query_params=query_params),
    )

    assert audit_event.report_type == ReportType.DECISIONS
    assert audit_event.parameters == query_params


@pytest.mark.parametrize(
    "report_type", [ReportType.APPLICATIONS_BACKLOG, ReportType.CLAIMS_BACKLOG]
)
def test_backlog_audit_events_ignore_query_parameters(report_type):
    audit_event = ReportAuditEventFactory(report_type=report_type)(
        user_email_address="user@example.com",
        request=MagicMock(query_params={"unexpected": "value"}),
    )

    assert audit_event.parameters is None


def test_audit_trail_audit_event_records_query_parameters():
    query_params = {"from": "2024-01-01", "to": "2024-01-30"}

    audit_event = ReportAuditEventFactory(report_type=ReportType.AUDIT_TRAIL)(
        user_email_address="user@example.com",
        request=MagicMock(query_params=query_params),
    )

    assert audit_event == build_report_audit(
        timestamp=ANY,
        user_email_address="user@example.com",
        report_type=ReportType.AUDIT_TRAIL,
        parameters=query_params,
    )


def test_audit_trail_report_type_reads_as_a_report_name():
    assert ReportType.AUDIT_TRAIL.value == "User Audit Trail"
