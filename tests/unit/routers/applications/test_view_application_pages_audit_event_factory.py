from unittest.mock import ANY, MagicMock

from app.routers.dependencies.view_application_pages_audit_event_factory import (
    ViewApplicationPagesAuditEventFactory,
)
from tests.factories import build_view_application_pages_audit


def test_builds_view_application_audit_event_for_the_requested_application():
    audit_event = ViewApplicationPagesAuditEventFactory(page="overview")(
        user_email_address="user@example.com",
        request=MagicMock(path_params={"laa_reference": "LAA123"}),
    )

    assert audit_event == build_view_application_pages_audit(
        timestamp=ANY,
        user_email_address="user@example.com",
        laa_reference="LAA123",
        page="overview",
    )
