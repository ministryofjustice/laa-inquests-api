import pytest

from app.auth.rbac import Role
from tests.constants import TEST_USER_EMAIL, TEST_USER_OFFICE_ID
from tests.factories import create_coroners_letter

pytestmark = pytest.mark.usefixtures("mock_gov_notify")


def test_200_read_application_by_reference_returns_expected_application(
    client, seeded_application
):
    first_application_laa_reference = seeded_application.laa_reference

    response = client.get(
        f"/applications/{first_application_laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    requested_application = response.json()
    assert requested_application["laaReference"] == first_application_laa_reference


def test_200_proceeding_details_included_on_application_response(
    client, seeded_application
):
    first_application_laa_reference = seeded_application.laa_reference

    response = client.get(
        f"/applications/{first_application_laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    requested_application = response.json()
    proceeding = requested_application["proceeding"]
    assert proceeding is not None
    assert isinstance(proceeding["proceedingName"], str)
    assert isinstance(proceeding["proceedingDescription"], str)


def test_200_client_addresses_included_on_application_response(
    client, seeded_application
):
    first_application_laa_reference = seeded_application.laa_reference

    response = client.get(
        f"/applications/{first_application_laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    requested_application = response.json()
    client_details = requested_application["client"]
    assert client_details["correspondenceAddressSource"] == "USE_CLIENT_HOME_ADDRESS"
    assert client_details["correspondenceAddress"] is None
    assert client_details["homeAddress"] == {
        "addressLine1": "1 Example Lane",
        "addressLine2": None,
        "townOrCity": "London",
        "county": None,
        "postcode": "SW1A 1AA",
    }


def test_200_returns_client_correspondence_recipient_flag_when_client_is_recipient(
    client, seeded_application
):
    first_application_laa_reference = seeded_application.laa_reference

    response = client.get(
        f"/applications/{first_application_laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    requested_application = response.json()
    assert requested_application["client"]["correspondenceRecipient"] is None


def test_200_returns_explicit_correspondence_recipient_from_stored_application(
    client, session
):
    letter = create_coroners_letter(session)

    create_response = client.post(
        "/applications",
        json={
            "coronersLetterId": str(letter.coroners_letter_id),
            "proceeding": {"proceedingId": "IQ042"},
            "client": {
                "clientFirstName": "Test",
                "clientLastName": "Surname",
                "dateOfBirth": "1990-01-01",
                "nationalInsuranceNumber": "AB123456A",
                "correspondenceAddressSource": "USE_SPECIFIED_ADDRESS",
                "correspondenceAddress": {
                    "addressLine1": "2 Example Lane",
                    "townOrCity": "London",
                    "postcode": "SW1A 1AA",
                },
                "correspondenceRecipient": {
                    "recipientType": "ORGANISATION",
                    "recipientName": "Inquests Support Org",
                },
                "hasNoFixedAbode": False,
                "homeAddress": {
                    "addressLine1": "1 Example Lane",
                    "addressLine2": "Flat 2",
                    "townOrCity": "London",
                    "county": "Greater London",
                    "postcode": "SW1A 1AA",
                },
            },
            "publicBodies": [{"publicBodyId": "Department for Transport"}],
            "deceased": {
                "deceasedFirstName": "Test",
                "deceasedLastName": "Surname",
                "deceasedDateOfBirth": "2000-01-01",
                "deceasedDateOfDeath": "2025-01-01",
                "coronersReference": "COR-2025-001",
                "furtherInformation": "Further details to be confirmed",
                "clientRelationshipToDeceased": "guardian",
            },
            "provider": {
                "officeId": TEST_USER_OFFICE_ID,
                "emailAddress": "provider@example.com",
            },
        },
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {Role.PROVIDER_APPLICATION_USER.value}",
        },
    )

    assert create_response.status_code == 201
    created_application = create_response.json()
    laa_reference = created_application["laaReference"]

    response = client.get(
        f"/applications/{laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    requested_application = response.json()
    assert requested_application["client"]["correspondenceRecipient"] == {
        "recipientType": "ORGANISATION",
        "recipientName": "Inquests Support Org",
    }


def test_404_read_application_returns_404_when_not_found(client):
    response = client.get(
        "/applications/99999",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    assert response.status_code == 404


def test_200_get_application_includes_provider_email(client, seeded_application):
    laa_reference = seeded_application.laa_reference

    response = client.get(
        f"/applications/{laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    assert response.status_code == 200
    assert response.json()["provider"]["emailAddress"] == TEST_USER_EMAIL


def test_200_provider_details_included_on_application_response(
    client, seeded_application
):
    first_application_laa_reference = seeded_application.laa_reference

    response = client.get(
        f"/applications/{first_application_laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    provider = response.json()["provider"]
    assert provider["firmName"] == "Test Firm Name"
    assert provider["accountNumber"] == TEST_USER_OFFICE_ID
    assert provider["officeAddress"]["addressLine1"] == "Test Office Street"
    assert provider["officeAddress"]["townOrCity"] == "Test City"
    assert provider["officeAddress"]["postcode"] == "TE1 1ST"


def test_200_provider_fields_are_null_when_provider_api_unavailable(
    session, seeded_application
):
    from unittest.mock import MagicMock

    from fastapi.testclient import TestClient

    from app import api
    from app.db import get_session
    from app.routers.applications import get_provider_details_port

    mock_port = MagicMock()
    mock_port.get_firm_name.return_value = None
    mock_port.get_office_address.return_value = None

    original_overrides = api.dependency_overrides.copy()
    api.dependency_overrides[get_provider_details_port] = lambda: mock_port

    try:
        with TestClient(api) as test_client:
            api.dependency_overrides[get_session] = lambda: session
            response = test_client.get(
                f"/applications/{seeded_application.laa_reference}",
                headers={
                    "Content-Type": "application/x-www-form-urlencoded",
                    "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
                },
            )
    finally:
        api.dependency_overrides = original_overrides

    assert response.json()["provider"]["firmName"] is None
    assert response.json()["provider"]["officeAddress"] is None


def test_200_read_application_response_includes_coroners_letter_file_name(
    session, client, seeded_application
):
    laa_reference = seeded_application.laa_reference

    coroners_letter = create_coroners_letter(
        session,
        sds_file_name="sds-abc123.pdf",
        file_name="test-document.pdf",
    )

    seeded_application.coroners_letter_id = coroners_letter.coroners_letter_id
    session.add(seeded_application)
    session.commit()

    response = client.get(
        f"/applications/{laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    assert response.status_code == 200
    assert response.json()["coronersLetter"]["fileName"] == "test-document.pdf"


def test_200_coroners_letter_id_in_application_response_can_be_used_to_retrieve_file(
    client, seeded_application
):
    headers = {"Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}"}
    response = client.get(
        f"/applications/{seeded_application.laa_reference}", headers=headers
    )

    assert response.status_code == 200
    coroners_letter = response.json()["coronersLetter"]
    assert coroners_letter["coronersLetterId"] == str(
        seeded_application.coroners_letter_id
    )
    assert coroners_letter["fileName"]

    letter_response = client.get(
        f"/applications/coroners-letter/{coroners_letter['coronersLetterId']}",
        headers=headers,
    )
    assert letter_response.status_code == 200
    assert letter_response.content == b"file bytes"


def test_200_potential_duplicate_applications_is_empty_when_no_duplicates_exist(
    client, seeded_application
):
    response = client.get(
        f"/applications/{seeded_application.laa_reference}",
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}",
        },
    )

    assert response.status_code == 200
    assert response.json()["potentialDuplicateApplications"] == []
