import pytest
from pydantic import ValidationError

from app.models.gov_notify_templates.application_grant_personalisation import (
    NotifyApplicationGrantTemplatePersonalisation,
)
from app.use_cases.notify.create_application_grant_email_personalisation import (
    create_application_grant_email_personalisation,
)
from tests.factories import (
    build_application,
    build_application_proceeding,
    build_client,
)


def _create_test_application_and_proceeding():
    client = build_client()

    application = build_application(client=client)

    proceeding = build_application_proceeding(application=application)

    return application, proceeding


def test_create_application_grant_email_personalisation_returns_all_required_fields():
    application, proceeding = _create_test_application_and_proceeding()
    certificate_payload = {"file": "dGVzdA==", "filename": None}

    result = create_application_grant_email_personalisation(
        application, proceeding, certificate_payload
    )

    assert isinstance(result, NotifyApplicationGrantTemplatePersonalisation)
    assert result.laa_reference == "INQ-YYY-YYY"
    assert result.client_first_name == "Jane"
    assert result.client_last_name == "Doe"
    assert result.issue_date == "18 June 2026"
    assert result.certificate_download_link == certificate_payload


def test_create_application_grant_email_personalisation_rejects_missing_required_fields():
    """
    Test that NotifyApplicationGrantTemplatePersonalisation model rejects creation with missing required fields.
    """
    with pytest.raises(ValidationError):
        NotifyApplicationGrantTemplatePersonalisation(
            laa_reference="12345",
        )


def test_create_application_grant_email_personalisation_rejects_extra_fields():
    """
    Test that NotifyApplicationGrantTemplatePersonalisation model rejects creation with extra/unexpected fields.
    """
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        NotifyApplicationGrantTemplatePersonalisation(
            laa_reference="12345",
            client_first_name="Jane",
            client_last_name="Doe",
            issue_date="18 June 2026",
            certificate_download_link={"file": "dGVzdA=="},
            unexpected_field="This should not be allowed",
        )
