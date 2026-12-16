from datetime import UTC, date, datetime
from unittest.mock import MagicMock, call

import pytest

from app.contexts.user import set_entra_user_context
from app.models.application.enums import MeritsDecision
from app.models.application.index import (
    Application,
    GrantApplicationUpdate,
)
from app.models.history.enums import ActorType, HistoryEventReference
from app.models.notifications.enums import NotificationType
from app.ports.update_decision_port import ApplicationDecisionPort
from app.use_cases.exceptions import (
    ApplicationAssessmentConflictError,
    ApplicationNotFoundError,
    ClientAddressNotAvailableError,
    GrantDecisionError,
)
from app.use_cases.grant_decision import GrantDecisionUseCase
from tests.factories import build_application, build_application_proceeding


@pytest.fixture(autouse=True)
def entra_user_context() -> None:
    set_entra_user_context(None, "Caseworker")


@pytest.fixture
def grant_request() -> GrantApplicationUpdate:
    return GrantApplicationUpdate(certificate_start_date=date(2000, 1, 1))


@pytest.fixture
def application(request: pytest.FixtureRequest) -> Application:
    proceeding_fields = getattr(request, "param", None)
    if proceeding_fields is None:
        return build_application()
    return build_application(
        proceeding=build_application_proceeding(**proceeding_fields)
    )


@pytest.fixture
def update_decision_port(application: Application) -> MagicMock:
    port = MagicMock(spec=ApplicationDecisionPort)
    port.get_application_by_laa_reference.return_value = application
    port.update_decision.return_value = None
    return port


@pytest.fixture
def create_certificate_context_use_case() -> MagicMock:
    return MagicMock()


@pytest.fixture
def send_grant_email_use_case() -> MagicMock:
    return MagicMock()


@pytest.fixture
def send_grant_letter_use_case() -> MagicMock:
    return MagicMock()


@pytest.fixture
def create_history_event_port() -> MagicMock:
    return MagicMock()


@pytest.fixture
def use_case(
    update_decision_port: MagicMock,
    create_certificate_context_use_case: MagicMock,
    send_grant_email_use_case: MagicMock,
    send_grant_letter_use_case: MagicMock,
    create_history_event_port: MagicMock,
) -> GrantDecisionUseCase:
    return GrantDecisionUseCase(
        update_decision_port,
        create_certificate_context_use_case,
        send_grant_email_use_case,
        send_grant_letter_use_case,
        create_history_event_port,
    )


def test_grant_decision_calls_decision_port_and_commits(
    use_case,
    create_certificate_context_use_case,
    application,
    update_decision_port,
    send_grant_email_use_case,
    grant_request,
):
    use_case.execute("1", grant_request)

    create_certificate_context_use_case.populate_certificate_context.assert_called_once_with(
        application, application.proceeding
    )
    update_decision_port.update_decision.assert_called_once_with(application.proceeding)

    update_decision_port.commit.assert_called_once()
    send_grant_email_use_case.execute.assert_called_once_with(
        application,
        application.proceeding,
        create_certificate_context_use_case.prepare_context_for_display.return_value,
    )
    update_decision_port.rollback.assert_not_called()


def test_grant_decision_creates_required_history_events(
    use_case,
    application,
    grant_request,
    create_certificate_context_use_case,
    create_history_event_port,
):
    use_case.execute("1", grant_request)

    assert create_history_event_port.create_history_event.call_count == 4
    create_history_event_port.create_history_event.assert_has_calls(
        [
            call(
                event_reference=HistoryEventReference.APPLICATION_ASSESSMENT_COMPLETED,
                actor="Caseworker",
                actor_type=ActorType.CASEWORKER,
                application_id=application.application_id,
                event_data={
                    "merits_decision": "Granted",
                },
            ),
            call(
                event_reference=HistoryEventReference.CERTIFICATE_CREATED,
                actor="Caseworker",
                actor_type=ActorType.CASEWORKER,
                application_id=application.application_id,
                event_data={
                    "laa_reference": application.laa_reference,
                },
            ),
            call(
                event_reference=HistoryEventReference.APPLICATION_GRANTED_EMAIL,
                actor="System",
                actor_type=ActorType.SYSTEM,
                application_id=application.application_id,
                event_data={
                    "recipient": application.provider.email_address,
                    "channel": NotificationType.EMAIL,
                },
            ),
            call(
                event_reference=HistoryEventReference.APPLICATION_GRANTED_LETTER,
                actor="System",
                actor_type=ActorType.SYSTEM,
                application_id=application.application_id,
                event_data={
                    "recipient": create_certificate_context_use_case.prepare_context_for_display.return_value.client_address.model_dump(),
                    "channel": NotificationType.LETTER,
                },
            ),
        ]
    )

    create_history_event_port.commit.assert_called_once()
    create_history_event_port.rollback.assert_not_called()


def test_grant_decision_sets_merits_decision_to_granted(
    use_case, application, grant_request
):
    use_case.execute("1", grant_request)

    assert application.proceeding.merits_decision == MeritsDecision.GRANTED


def test_grant_decision_sets_certificate_dates(use_case, application, grant_request):
    use_case.execute("1", grant_request)

    assert application.proceeding.substantive_cost_limitation_effective_date == date(
        2000, 1, 1
    )
    assert application.proceeding.certificate_start_date == date(2000, 1, 1)
    assert application.proceeding.certificate_issue_date == datetime.now(UTC).date()


@pytest.mark.parametrize(
    "application",
    [
        {
            "reason_for_refusal": "NOT_IN_SCOPE",
            "justification": "A previous justification.",
        }
    ],
    indirect=True,
)
def test_grant_decision_clears_refusal_fields(use_case, application, grant_request):
    use_case.execute("1", grant_request)

    assert application.proceeding.reason_for_refusal is None
    assert application.proceeding.justification is None


def test_grant_decision_sets_overall_decision_on_application(
    use_case, application, grant_request
):
    use_case.execute("1", grant_request)

    assert application.overall_decision == MeritsDecision.GRANTED


def test_grant_decision_raises_404_when_application_not_found(
    use_case, update_decision_port, grant_request
):
    update_decision_port.get_application_by_laa_reference.return_value = None

    with pytest.raises(ApplicationNotFoundError):
        use_case.execute("99999", grant_request)


def test_grant_decision_raises_exception_when_create_certificate_model_use_case_fails_and_rollbacks(
    use_case,
    update_decision_port,
    create_certificate_context_use_case,
    grant_request,
    create_history_event_port,
):
    create_certificate_context_use_case.populate_certificate_context.side_effect = (
        Exception("Create Certificate Model failure")
    )

    with pytest.raises(GrantDecisionError):
        use_case.execute("1", grant_request)

    update_decision_port.rollback.assert_called_once()
    create_history_event_port.rollback.assert_called_once()


def test_grant_decision_raises_exception_when_send_grant_email_fails_and_rollbacks(
    use_case,
    update_decision_port,
    send_grant_email_use_case,
    grant_request,
    create_history_event_port,
):
    send_grant_email_use_case.execute.side_effect = Exception(
        "Send grant email failure"
    )

    with pytest.raises(GrantDecisionError):
        use_case.execute("1", grant_request)

    update_decision_port.rollback.assert_called_once()
    create_history_event_port.rollback.assert_called_once()


def test_grant_decision_calls_send_grant_letter_use_case(
    use_case,
    create_certificate_context_use_case,
    send_grant_letter_use_case,
    grant_request,
):
    use_case.execute("1", grant_request)

    send_grant_letter_use_case.execute.assert_called_once_with(
        create_certificate_context_use_case.prepare_context_for_display.return_value,
    )


def test_grant_decision_raises_exception_when_send_grant_letter_fails_and_rollbacks(
    use_case,
    update_decision_port,
    send_grant_letter_use_case,
    grant_request,
    create_history_event_port,
):
    send_grant_letter_use_case.execute.side_effect = Exception(
        "Send grant letter failure"
    )

    with pytest.raises(GrantDecisionError):
        use_case.execute("1", grant_request)

    update_decision_port.rollback.assert_called_once()
    create_history_event_port.rollback.assert_called_once()


@pytest.mark.parametrize(
    "application", [{"merits_decision": MeritsDecision.GRANTED}], indirect=True
)
def test_grant_decision_raises_ApplicationAssessmentConflictError_when_application_already_granted(
    use_case,
    update_decision_port,
    create_history_event_port,
    send_grant_email_use_case,
    send_grant_letter_use_case,
    grant_request,
):
    with pytest.raises(
        ApplicationAssessmentConflictError,
        match="Application 1 has already been granted and in protected final state",
    ):
        use_case.execute("1", grant_request)

    update_decision_port.commit.assert_not_called()
    update_decision_port.rollback.assert_not_called()
    create_history_event_port.commit.assert_not_called()
    create_history_event_port.rollback.assert_not_called()
    send_grant_email_use_case.execute.assert_not_called()
    send_grant_letter_use_case.execute.assert_not_called()


def test_grant_decision_raises_client_address_not_available_before_sending_anything(
    use_case,
    update_decision_port,
    create_certificate_context_use_case,
    send_grant_email_use_case,
    send_grant_letter_use_case,
    create_history_event_port,
    grant_request,
):
    create_certificate_context_use_case.prepare_context_for_display.return_value.client_address = None

    with pytest.raises(ClientAddressNotAvailableError):
        use_case.execute("1", grant_request)

    send_grant_email_use_case.execute.assert_not_called()
    send_grant_letter_use_case.execute.assert_not_called()
    update_decision_port.commit.assert_not_called()
    update_decision_port.rollback.assert_called_once()
    create_history_event_port.rollback.assert_called_once()
