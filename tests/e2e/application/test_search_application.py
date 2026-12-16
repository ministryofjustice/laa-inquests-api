from app.auth.rbac import Role
from app.models.application.enums import MeritsDecision
from tests.constants import TEST_USER_FIRM_CODE, TEST_USER_OFFICE_ID
from tests.factories import create_application


def _seed_application_for_other_firm(session, firm_code: str = "ZZ999Z") -> str:
    other_application = create_application(
        session,
        provider_overrides={
            "firm_code": firm_code,
            "office_id": "002",
            "email_address": "other@example.com",
        },
    )
    return other_application.laa_reference


def test_200_search_application_by_reference_returns_expected_fields(
    client, seeded_application
):
    laa_reference = seeded_application.laa_reference
    response = client.get(
        "/applications/search",
        params={"laa_reference": laa_reference},
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body, list)
    assert len(body) == 1
    result = body[0]
    assert result["laaReference"] == laa_reference
    assert result["clientFirstName"] == "Test"
    assert result["clientLastName"] == "Surname"
    assert result["clientDateOfBirth"] == "01-02-2003"
    assert "dateSubmitted" in result
    assert result["firmName"] == "Test Firm Name"
    assert result["firmNumber"] == TEST_USER_FIRM_CODE
    assert result["officeId"] == TEST_USER_OFFICE_ID
    assert result["overallDecision"] == MeritsDecision.GRANTED


def test_200_search_application_trims_leading_and_trailing_spaces(
    client, seeded_application
):
    laa_reference = seeded_application.laa_reference
    response = client.get(
        "/applications/search",
        params={"laa_reference": f"  {laa_reference}  "},
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert response.json()[0]["laaReference"] == laa_reference


def test_200_search_application_returns_empty_list_for_unknown_reference(client):
    response = client.get(
        "/applications/search",
        params={"laa_reference": "99999"},
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert response.json() == []


def test_200_search_application_includes_pending_application_when_no_merits_filter(
    session, client, seeded_application
):
    seeded_application.proceeding.merits_decision = MeritsDecision.SUBMITTED
    session.add(seeded_application.proceeding)
    session.commit()

    response = client.get(
        "/applications/search",
        params={"laa_reference": str(seeded_application.laa_reference)},
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["laaReference"] == seeded_application.laa_reference


def test_200_search_application_with_merits_filter_returns_only_granted(
    session, client, seeded_application
):
    seeded_application.proceeding.merits_decision = MeritsDecision.GRANTED
    session.add(seeded_application.proceeding)
    session.commit()

    response = client.get(
        "/applications/search",
        params={
            "laa_reference": str(seeded_application.laa_reference),
            "merits_decision": MeritsDecision.GRANTED.value,
        },
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["laaReference"] == seeded_application.laa_reference


def test_200_search_application_with_granted_filter_excludes_pending_application(
    session, client, seeded_application
):
    seeded_application.proceeding.merits_decision = MeritsDecision.SUBMITTED
    session.add(seeded_application.proceeding)
    session.commit()

    response = client.get(
        "/applications/search",
        params={
            "laa_reference": str(seeded_application.laa_reference),
            "merits_decision": MeritsDecision.GRANTED.value,
        },
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert response.json() == []


def test_422_search_application_returns_unprocessable_when_laa_reference_missing(
    client,
):
    response = client.get(
        "/applications/search",
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 422


def test_200_search_application_excludes_application_belonging_to_another_firm(
    session, client
):
    other_firm_reference = _seed_application_for_other_firm(session)

    response = client.get(
        "/applications/search",
        params={"laa_reference": str(other_firm_reference)},
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert response.json() == []


def test_200_search_application_excludes_application_belonging_to_another_office_in_the_same_firm(
    session, client
):
    other_application = create_application(
        session,
        provider_overrides={
            "firm_code": TEST_USER_FIRM_CODE,
            "office_id": "00AABB",
            "email_address": "other@example.com",
        },
    )

    response = client.get(
        "/applications/search",
        params={"laa_reference": str(other_application.laa_reference)},
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 200
    assert response.json() == []
