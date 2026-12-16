from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.models.application.enums import AddressSource, MeritsDecision, ProceedingId
from app.models.gov_notify_templates.application_refuse_personalisation import (
    NotifyApplicationRefuseTemplatePersonalisation,
)
from app.use_cases.notify.create_application_refusal_email_personalisation import (
    create_application_refusal_email_personalisation,
)
from tests.factories import (
    build_application,
    build_application_proceeding,
    build_client,
)


def _create_test_application_and_proceeding(
    application_id: int = 12345, **proceeding_fields
):
    client = build_client(
        client_id=1,
        client_first_name="Jane",
        client_last_name="Doe",
        date_of_birth="15-06-1985",
        correspondence_address_source=AddressSource.USE_CLIENT_HOME_ADDRESS,
    )

    application = build_application(
        application_id=application_id,
        laa_reference="INQ-YYY-YYY",
        created_at=datetime(2026, 6, 18, 14, 3, tzinfo=UTC),
        client_id=1,
        client=client,
        deceased_id=1,
        provider_id=1,
    )

    proceeding = build_application_proceeding(
        **{
            "application_proceeding_id": 1,
            "application_id": application_id,
            "proceeding_id": ProceedingId.IQ042,
            "merits_decision": MeritsDecision.REFUSED,
            "reason_for_refusal": "NOT_IN_SCOPE",
            "justification": "The matter does not meet scope requirements.",
            **proceeding_fields,
        }
    )

    return application, proceeding


def test_create_application_refusal_email_personalisation_returns_all_required_fields():
    application, proceeding = _create_test_application_and_proceeding(
        application_id=12345
    )

    result = create_application_refusal_email_personalisation(application, proceeding)

    assert isinstance(result, NotifyApplicationRefuseTemplatePersonalisation)
    assert result.client_first_name == "Jane"
    assert result.client_last_name == "Doe"
    assert result.laa_reference == "INQ-YYY-YYY"
    assert result.application_submitted_at == "18 June 2026 14:03 UTC"
    assert result.reason_for_refusal == "Not in scope"
    assert result.justification == "The matter does not meet scope requirements."


@pytest.mark.parametrize(
    "reason_for_refusal, expected",
    [
        ("NOT_IN_SCOPE", "Not in scope"),
        ("INSUFFICIENT_INFORMATION", "Insufficient information"),
        ("DUPLICATE_CASE", "Duplicate case"),
    ],
)
def test_create_application_refusal_email_personalisation_converts_reason_for_refusal(
    reason_for_refusal, expected
):
    application, proceeding = _create_test_application_and_proceeding(
        application_id=12345, reason_for_refusal=reason_for_refusal
    )

    result = create_application_refusal_email_personalisation(application, proceeding)

    assert result.reason_for_refusal == expected


def test_create_application_refusal_email_personalisation_rejects_missing_required_fields():
    """
    Test that NotifyApplicationRefuseTemplatePersonalisation model rejects creation with missing required fields.
    """
    with pytest.raises(ValidationError):
        NotifyApplicationRefuseTemplatePersonalisation(
            laa_reference="12345",
        )


def test_create_application_refusal_email_personalisation_rejects_extra_fields():
    """
    Test that NotifyApplicationRefuseTemplatePersonalisation model rejects creation with extra/unexpected fields.
    """
    with pytest.raises(ValidationError):
        NotifyApplicationRefuseTemplatePersonalisation(
            laa_reference="12345",
            client_first_name="Jane",
            client_last_name="Doe",
            application_submitted_at="18 June 2026 14:03 UTC",
            reason_for_refusal="Not in scope",
            justification="The matter does not meet scope requirements.",
            unexpected_field="This should not be allowed",
        )
