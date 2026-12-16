import pytest
from sqlmodel import select

from app.auth.rbac import Role
from app.models.claim.enums import ClaimType
from app.models.history.index import HistoryEvent
from tests.factories import create_application, create_claim
from tests.helpers.application_lookup import get_application_id

pytestmark = pytest.mark.usefixtures("mock_gov_notify")

REJECTED_PROSE = [
    "<script>alert(1)</script>",
    "a > b",
    "<Test'';!--\"=&{()}>",
    "bad\x00value",
    "bad\x1bvalue",
]
ACCEPTED_PROSE = [
    'It\'s "quoted"; see = A1 -- fine & (ok) {yes}',
    "Line one\nLine two",
]


def _headers(role: Role) -> dict[str, str]:
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {role.value}",
    }


class TestRefuseDecisionJustification:
    @staticmethod
    def _refuse(client, laa_reference, justification):
        return client.patch(
            f"/applications/{laa_reference}/refuse-decision",
            json={"reasonForRefusal": "NOT_IN_SCOPE", "justification": justification},
            headers=_headers(Role.APPLICATIONS_CASEWORKER),
        )

    @pytest.mark.parametrize("value", REJECTED_PROSE)
    def test_422_rejects_disallowed_characters(self, session, client, value):
        application = create_application(session)

        response = self._refuse(client, application.laa_reference, value)

        assert response.status_code == 422

    @pytest.mark.parametrize("value", ACCEPTED_PROSE)
    def test_204_accepts_quotes_semicolons_and_newlines(self, session, client, value):
        application = create_application(session)

        response = self._refuse(client, application.laa_reference, value)

        assert response.status_code == 204

    def test_204_accepts_exactly_1500_characters(self, session, client):
        application = create_application(session)

        response = self._refuse(client, application.laa_reference, "A" * 1500)

        assert response.status_code == 204

    def test_422_rejects_more_than_1500_characters(self, session, client):
        application = create_application(session)

        response = self._refuse(client, application.laa_reference, "A" * 1501)

        assert response.status_code == 422


class TestRejectClaimJustification:
    @staticmethod
    def _reject(client, session, seeded_application, justification):
        laa_reference = seeded_application.laa_reference
        claim = create_claim(
            session,
            application_id=get_application_id(session, laa_reference),
            claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
        )
        return client.patch(
            f"/applications/{laa_reference}/claims/{claim.claim_reference}/reject",
            json={"justification": justification},
            headers=_headers(Role.CLAIMS_CASEWORKER),
        )

    @pytest.mark.parametrize("value", REJECTED_PROSE)
    def test_422_rejects_disallowed_characters(
        self, session, client, value, seeded_application
    ):
        assert (
            self._reject(client, session, seeded_application, value).status_code == 422
        )

    @pytest.mark.parametrize("value", ACCEPTED_PROSE)
    def test_204_accepts_quotes_semicolons_and_newlines(
        self, session, client, value, seeded_application
    ):
        assert (
            self._reject(client, session, seeded_application, value).status_code == 204
        )

    def test_204_accepts_exactly_500_characters(
        self, session, client, seeded_application
    ):
        assert (
            self._reject(client, session, seeded_application, "A" * 500).status_code
            == 204
        )

    @pytest.mark.parametrize("value", ["A" * 501, "", " ", "\n\t"])
    def test_422_rejects_blank_and_more_than_500_characters(
        self, session, client, value, seeded_application
    ):
        assert (
            self._reject(client, session, seeded_application, value).status_code == 422
        )


class TestCreateNoteText:
    @staticmethod
    def _create_note(client, seeded_application, note_text):
        laa_reference = seeded_application.laa_reference
        return client.post(
            f"/applications/{laa_reference}/note",
            json={"noteText": note_text},
            headers=_headers(Role.APPLICATIONS_CASEWORKER),
        )

    @pytest.mark.parametrize("value", REJECTED_PROSE)
    def test_422_rejects_disallowed_characters(self, client, value, seeded_application):
        assert self._create_note(client, seeded_application, value).status_code == 422

    @pytest.mark.parametrize("value", ACCEPTED_PROSE)
    def test_204_accepts_quotes_semicolons_and_newlines(
        self, client, value, seeded_application
    ):
        assert self._create_note(client, seeded_application, value).status_code == 204


class TestRejectedProseNeverReachesTheHistory:
    """Notes, refusals and rejections are copied into history events and the audit
    report, so text that fails validation must leave no event behind."""

    @pytest.mark.parametrize("value", ["<script>alert(1)</script>", "bad\x00value"])
    def test_rejected_note_refusal_and_rejection_add_no_history_event(
        self, session, client, value
    ):
        application = create_application(session)
        reference = application.laa_reference
        claim = create_claim(
            session,
            application_id=application.application_id,
            claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
        )
        events_before = len(session.exec(select(HistoryEvent)).all())

        responses = [
            client.post(
                f"/applications/{reference}/note",
                json={"noteText": value},
                headers=_headers(Role.APPLICATIONS_CASEWORKER),
            ),
            client.patch(
                f"/applications/{reference}/refuse-decision",
                json={"reasonForRefusal": "NOT_IN_SCOPE", "justification": value},
                headers=_headers(Role.APPLICATIONS_CASEWORKER),
            ),
            client.patch(
                f"/applications/{reference}/claims/{claim.claim_reference}/reject",
                json={"justification": value},
                headers=_headers(Role.CLAIMS_CASEWORKER),
            ),
        ]

        assert [response.status_code for response in responses] == [422, 422, 422]
        assert len(session.exec(select(HistoryEvent)).all()) == events_before
