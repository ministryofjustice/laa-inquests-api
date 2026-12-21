from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError

from app.models.application.enums import AddressSource, PreviousApplicationAnswer
from app.models.gov_notify_templates.application_submit_personalisation import (
    NotifyApplicationSubmitTemplatePersonalisation,
)
from app.ports.provider_details_port import ProviderDetailsPort
from app.use_cases.notify.create_application_submission_email_personalisation import (
    create_application_submission_email_personalisation,
)
from tests.constants import TEST_USER_OFFICE_ID
from tests.factories import (
    build_address,
    build_application,
    build_client,
    build_deceased,
    build_office_address,
)


@pytest.fixture
def provider_details_port() -> MagicMock:
    port = MagicMock(spec=ProviderDetailsPort)
    port.get_firm_name.return_value = "Test Firm"
    port.get_office_address.return_value = build_office_address()
    return port


def test_create_application_submission_email_personalisation_returns_all_required_fields(
    provider_details_port: MagicMock,
) -> None:
    """
    Test that create_application_submission_email_personalisation returns all fields required by the GovNotify template.
    """
    application = build_application()
    provider_details_port.get_firm_name.return_value = "Leeds Solicitors"
    provider_details_port.get_office_address.return_value = build_office_address(
        address_line_1="789 Office Rd",
        address_line_2="Suite 10",
        town_or_city="Leeds",
        county="West Yorkshire",
        postcode="LS1 1AA",
    )

    result = create_application_submission_email_personalisation(
        application, provider_details_port
    )

    assert isinstance(result, NotifyApplicationSubmitTemplatePersonalisation)

    assert result.laa_reference == "INQ-YYY-YYY"
    assert result.application_submitted_at == str(application.created_at)
    assert result.client_first_name == "Jane"
    assert result.client_last_name == "Doe"
    assert result.client_last_name_at_birth == "Smith"
    assert result.client_date_of_birth == "15-06-1985"
    assert result.ni_number == "AB123456C"
    assert result.previously_applied_for_la == "Yes"
    assert result.previous_la_reference == "LAA-2024-001"
    assert "123 Main St" in result.home_address
    assert "Apt 4B" in result.home_address
    assert "London" in result.home_address
    assert "SW1A 1AA" in result.home_address
    assert (
        result.office_address
        == "789 Office Rd\nSuite 10\nLeeds\nWest Yorkshire\nLS1 1AA"
    )
    assert "456 Oak Ave" in result.correspondence_address
    assert "Manchester" in result.correspondence_address
    assert "M1 1AA" in result.correspondence_address
    assert result.care_of_recipient == "Client"
    assert result.relationship == "Son"
    assert result.matter_type == "INQUESTS"
    assert result.deceased_first_name == "Robert"
    assert result.deceased_last_name == "Johnson"
    assert result.date_of_birth == "1950-01-01"
    assert result.date_of_death == "2025-12-31"
    assert result.other_la_applications_details == "Additional context"
    assert result.other_la_applications == "Yes"
    assert result.coroners_reference == "COR-2025-123"
    assert result.public_authority == "Department for Transport"
    assert result.file_name == "Not provided"
    assert result.provider_name == "Leeds Solicitors"
    assert result.office_id == application.provider.office_id

    provider_details_port.get_firm_name.assert_called_once_with(
        "ABC123",
        TEST_USER_OFFICE_ID,
    )
    provider_details_port.get_office_address.assert_called_once_with(
        TEST_USER_OFFICE_ID,
    )


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (PreviousApplicationAnswer.YES, "Yes"),
        (PreviousApplicationAnswer.NO, "No"),
        (PreviousApplicationAnswer.DONT_KNOW, "Don't know"),
    ],
)
def test_create_application_submission_email_personalisation_describes_previous_application_answer(
    answer: PreviousApplicationAnswer, expected: str, provider_details_port: MagicMock
) -> None:
    client = build_client(previous_application_answer=answer)
    application = build_application(client=client)

    result = create_application_submission_email_personalisation(
        application, provider_details_port
    )

    assert result.previously_applied_for_la == expected


def test_application_submit_email_personalisation_rejects_missing_required_fields():
    """
    Test that NotifyApplicationSubmitTemplatePersonalisation model rejects creation with missing required fields.
    """
    with pytest.raises(ValidationError):
        NotifyApplicationSubmitTemplatePersonalisation(
            laa_reference="12345",
            client_first_name="Test",
        )


def test_application_submit_email_personalisation_rejects_extra_fields():
    """
    Test that NotifyApplicationSubmitTemplatePersonalisation model rejects extra/unexpected fields.
    """
    with pytest.raises(ValidationError):
        NotifyApplicationSubmitTemplatePersonalisation(
            laa_reference="12345",
            client_first_name="Test",
            client_last_name="User",
            application_submitted_at="18 June 2026",
            provider_name="Test Firm",
            office_address="Test Office",
            office_id="0U1234",
            client_date_of_birth="01-01-1990",
            previously_applied_for_la="No",
            correspondence_address="Test Address",
            care_of_recipient="Client",
            relationship="Son",
            matter_type="INQUESTS",
            deceased_first_name="Test",
            deceased_last_name="Deceased",
            date_of_birth="01-01-1950",
            date_of_death="01-01-2025",
            other_la_applications="No",
            other_la_applications_details="",
            public_authority="Test Department",
            unexpected_field="This should not be allowed",
        )


def test_create_application_submission_email_personalisation_handles_optional_fields(
    provider_details_port: MagicMock,
) -> None:
    """
    Test that create_application_submission_email_personalisation handles missing/optional fields correctly.
    """
    client = build_client(
        client_last_name_at_birth=None,
        national_insurance_number=None,
        previous_application_answer=PreviousApplicationAnswer.NO,
        prev_application_reference=None,
        correspondence_address_source=AddressSource.USE_CLIENT_HOME_ADDRESS,
        correspondence_address=None,
        correspondence_recipient_type=None,
        correspondence_recipient_name=None,
    )

    deceased = build_deceased(
        further_information=None,
    )

    application = build_application(
        client=client,
        deceased=deceased,
    )

    result = create_application_submission_email_personalisation(
        application, provider_details_port
    )

    assert isinstance(result, NotifyApplicationSubmitTemplatePersonalisation)
    assert result.client_last_name_at_birth == "Not provided"
    assert result.ni_number == "Not provided"
    assert result.previously_applied_for_la == "No"
    assert result.previous_la_reference == "Not provided"
    assert result.correspondence_address == "Same as home address"
    assert result.care_of_recipient == "Client"
    assert result.other_la_applications_details == ""
    assert result.other_la_applications == "No"


def test_create_application_submission_email_personalisation_describes_provider_address_source(
    provider_details_port: MagicMock,
) -> None:
    client = build_client(
        correspondence_address_source=AddressSource.USE_PROVIDER_ADDRESS,
        correspondence_address=None,
    )
    application = build_application(client=client)

    result = create_application_submission_email_personalisation(
        application, provider_details_port
    )

    assert result.correspondence_address == "Same as office address"


def test_create_application_submission_email_personalisation_formats_address_correctly(
    provider_details_port: MagicMock,
) -> None:
    """
    Test that addresses are formatted correctly with line breaks.
    """
    home_address = build_address(
        address_line_1="123 Test Street",
        address_line_2="Floor 2",
        town_or_city="Test City",
        county="Test County",
        postcode="TC1 1TC",
    )

    client = build_client(
        home_address=home_address,
    )

    application = build_application(
        client=client,
    )

    result = create_application_submission_email_personalisation(
        application, provider_details_port
    )

    assert isinstance(result, NotifyApplicationSubmitTemplatePersonalisation)
    expected_address = "123 Test Street\nFloor 2\nTest City\nTest County\nTC1 1TC"
    assert result.home_address == expected_address


def test_default_home_address_value_set_to_no_fixed_abode_when_not_provided(
    provider_details_port: MagicMock,
) -> None:
    """
    Test that default value for home address is set correctly.
    """
    client = build_client(
        home_address=None,
    )

    application = build_application(client=client)

    result = create_application_submission_email_personalisation(
        application, provider_details_port
    )

    assert isinstance(result, NotifyApplicationSubmitTemplatePersonalisation)

    assert result.home_address == "No fixed abode"
    assert "456 Oak Ave" in result.correspondence_address
    assert "Manchester" in result.correspondence_address
    assert "M1 1AA" in result.correspondence_address
