"""Unit tests for GovNotifyAdapter."""

from datetime import UTC, datetime
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

import pytest

from app.adapters.gov_notify import GovNotifyAdapter
from app.config import Config
from app.models.claim.enums import ClaimType
from app.ports.provider_details_port import ProviderDetailsPort
from tests.factories import (
    build_application,
    build_application_proceeding,
    build_claim,
    build_office_address,
)


@pytest.fixture
def provider_details_port() -> Mock:
    return Mock(spec=ProviderDetailsPort)


def _create_test_application_and_proceeding(**proceeding_fields):
    """Create test application with specific overrides for GovNotify tests."""
    utc = ZoneInfo("UTC")
    application = build_application(
        created_at=datetime(2026, 6, 18, 14, 3, tzinfo=utc),
        proceeding=build_application_proceeding(
            **{
                "merits_decision": "REFUSED",
                "reason_for_refusal": "NOT_IN_SCOPE",
                "justification": "The matter does not meet scope requirements.",
                **proceeding_fields,
            }
        ),
    )
    return application, application.proceeding


def test_gov_notify_adapter_sends_refusal_email_successfully(
    provider_details_port: Mock,
) -> None:
    application, proceeding = _create_test_application_and_proceeding()
    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch.object(
            Config,
            "GOV_NOTIFY_APPLICATION_REFUSE_TEMPLATE_ID",
            "test-refuse-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_application_refused_decision_email(
            application, proceeding, "provider@example.com"
        )

        mock_api_client.assert_called_once_with(Config.GOV_NOTIFY_API_KEY)
        call_kwargs = mock_notifications_client.send_email_notification.call_args.kwargs
        assert call_kwargs["email_address"] == "provider@example.com"
        assert call_kwargs["template_id"] == "test-refuse-template-id"
        assert isinstance(call_kwargs["personalisation"], dict)
        assert (
            call_kwargs["personalisation"]["laa_reference"] == application.laa_reference
        )
        assert (
            call_kwargs["personalisation"]["application_submitted_at"]
            == "18 June 2026 14:03 UTC"
        )


def test_gov_notify_adapter_sends_confirmation_email_successfully(
    provider_details_port: Mock,
) -> None:
    application, _ = _create_test_application_and_proceeding()
    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }
    provider_details_port.get_firm_name.return_value = "Test Firm"
    provider_details_port.get_office_address.return_value = build_office_address()

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch.object(
            Config,
            "GOV_NOTIFY_APPLICATION_SUBMIT_TEMPLATE_ID",
            "test-submit-template-id",
        ),
        patch.object(
            Config,
            "GOV_NOTIFY_APPLICATION_REFUSE_TEMPLATE_ID",
            "test-refuse-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_application_submit_confirmation_email(
            application, "provider@example.com"
        )

        mock_api_client.assert_called_once_with(Config.GOV_NOTIFY_API_KEY)
        call_kwargs = mock_notifications_client.send_email_notification.call_args.kwargs
        assert call_kwargs["email_address"] == "provider@example.com"
        assert call_kwargs["template_id"] == "test-submit-template-id"
        assert isinstance(call_kwargs["personalisation"], dict)
        assert (
            call_kwargs["personalisation"]["laa_reference"] == application.laa_reference
        )
        assert call_kwargs["personalisation"]["client_first_name"] == "Jane"
        assert call_kwargs["personalisation"]["client_last_name"] == "Doe"


def test_gov_notify_adapter_sends_claim_submit_confirmation_email_successfully(
    provider_details_port: Mock,
) -> None:
    application, _ = _create_test_application_and_proceeding()
    claim = build_claim(
        claim_id=1,
        application_id=12345,
        claim_type_id="PAYMENT_ON_ACCOUNT",
        claim_reference="INQC-ABCD-1234",
        submission_date=datetime(2026, 6, 18, 14, 3, tzinfo=ZoneInfo("UTC")),
        total_profit_cost_net=1000,
        total_profit_cost_gross=1200,
        total_profit_cost_vat_zero=None,
        poa_type_id="PROFIT_COST",
    )
    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch.object(
            Config,
            "GOV_NOTIFY_CLAIM_SUBMIT_TEMPLATE_ID",
            "test-claim-submit-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_claim_submit_confirmation_email(
            claim,
            application,
            "provider@example.com",
            "Test Firm Name",
        )

        mock_api_client.assert_called_once_with(Config.GOV_NOTIFY_API_KEY)
        call_kwargs = mock_notifications_client.send_email_notification.call_args.kwargs
        assert call_kwargs["email_address"] == "provider@example.com"
        assert call_kwargs["template_id"] == "test-claim-submit-template-id"
        assert isinstance(call_kwargs["personalisation"], dict)
        assert call_kwargs["personalisation"]["provider_name"] == "Test Firm Name"
        assert call_kwargs["personalisation"]["ref_number"] == str(
            application.laa_reference
        )
        assert call_kwargs["personalisation"]["client_first_name"] == "Jane"
        assert call_kwargs["personalisation"]["client_last_name"] == "Doe"
        assert (
            call_kwargs["personalisation"]["date_of_claim"] == "18 June 2026 14:03 UTC"
        )
        assert call_kwargs["personalisation"]["claim_type"] == "Payment on account"
        assert call_kwargs["personalisation"]["claim_reference"] == "INQC-ABCD-1234"
        assert call_kwargs["personalisation"]["claimed_amount"] == "1,200.00"


def test_gov_notify_adapter_sends_claim_rejected_decision_email_successfully(
    provider_details_port: Mock,
) -> None:
    application, _ = _create_test_application_and_proceeding()
    claim = build_claim(
        claim_id=7,
        application_id=12345,
        claim_type_id="PAYMENT_ON_ACCOUNT",
        claim_reference="INQC-ABCD-1234",
        submission_date=datetime(2026, 6, 18, 14, 3, tzinfo=ZoneInfo("UTC")),
        total_profit_cost_net=1000,
        total_profit_cost_gross=1200,
        total_profit_cost_vat_zero=None,
        poa_type_id="PROFIT_COST",
    )
    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch.object(
            Config,
            "GOV_NOTIFY_CLAIM_REJECT_TEMPLATE_ID",
            "test-claim-reject-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_claim_rejected_decision_email(
            claim,
            application,
            "Rejected following manual review.",
            "claimant-123@provider.co.uk",
            "Test Solicitors",
        )

        mock_api_client.assert_called_once_with(Config.GOV_NOTIFY_API_KEY)
        call_kwargs = mock_notifications_client.send_email_notification.call_args.kwargs
        assert call_kwargs["email_address"] == "claimant-123@provider.co.uk"
        assert call_kwargs["template_id"] == "test-claim-reject-template-id"
        assert isinstance(call_kwargs["personalisation"], dict)
        assert (
            call_kwargs["personalisation"]["cert_ref_number"]
            == application.laa_reference
        )
        assert call_kwargs["personalisation"]["provider_name"] == "Test Solicitors"
        assert call_kwargs["personalisation"]["client_first_name"] == "Jane"
        assert call_kwargs["personalisation"]["client_last_name"] == "Doe"
        assert (
            call_kwargs["personalisation"]["claim_submitted_at"]
            == "18 June 2026 14:03 UTC"
        )
        assert call_kwargs["personalisation"]["claim_type"] == "Payment on account"
        assert call_kwargs["personalisation"]["claim_ref"] == "INQC-ABCD-1234"
        assert call_kwargs["personalisation"]["total_claim_amount"] == "1,200.00"
        assert call_kwargs["personalisation"]["date_of_rejection"]
        assert (
            call_kwargs["personalisation"]["justification"]
            == "Rejected following manual review."
        )


def test_gov_notify_adapter_sends_final_bill_claim_rejection_email_successfully(
    provider_details_port: Mock,
) -> None:
    application, _ = _create_test_application_and_proceeding()
    claim = build_claim(
        claim_id=7,
        claim_reference="INQC-0007-0007",
        application_id=12345,
        claim_type_id=ClaimType.FINAL_BILL,
        submission_date=datetime(2026, 6, 18, 14, 3, tzinfo=ZoneInfo("UTC")),
        total_profit_cost_net=None,
        total_profit_cost_gross=1200,
        total_profit_cost_vat_zero=None,
    )
    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch.object(
            Config,
            "GOV_NOTIFY_FINAL_BILL_CLAIM_REJECT_TEMPLATE_ID",
            "test-final-bill-claim-reject-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_claim_rejected_decision_email(
            claim,
            application,
            "Rejected following manual review.",
            "claimant-123@provider.co.uk",
            "Test Solicitors",
        )

        call_kwargs = mock_notifications_client.send_email_notification.call_args.kwargs
        assert call_kwargs["template_id"] == "test-final-bill-claim-reject-template-id"
        assert call_kwargs["personalisation"] == {
            "ref_number": application.laa_reference,
            "provider_name": "Test Solicitors",
            "client_first_name": "Jane",
            "client_last_name": "Doe",
            "claim_submitted_at": "18 June 2026 14:03 UTC",
            "claim_type": "Final bill",
            "claim_reference": "INQC-0007-0007",
            "claimed_amount": "1,200.00",
            "reason_for_refusal": "Rejected following manual review.",
            "date_of_rejection": call_kwargs["personalisation"]["date_of_rejection"],
        }


def test_gov_notify_adapter_raises_exception_on_api_error(
    provider_details_port: Mock,
) -> None:
    application, proceeding = _create_test_application_and_proceeding()
    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.side_effect = Exception(
        "API Error: Invalid API key"
    )

    with patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client:
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)

        with pytest.raises(Exception) as exc_info:
            adapter.send_application_refused_decision_email(
                application, proceeding, "provider@example.com"
            )

        assert "API Error: Invalid API key" in str(exc_info.value)


def test_gov_notify_adapter_uses_config_api_key(provider_details_port: Mock) -> None:
    mock_notifications_client = Mock()

    with patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client:
        mock_api_client.return_value = mock_notifications_client

        GovNotifyAdapter(provider_details_port)

        mock_api_client.assert_called_once_with(Config.GOV_NOTIFY_API_KEY)


def test_gov_notify_adapter_sends_grant_email_successfully(
    provider_details_port: Mock,
) -> None:
    from datetime import date

    application, proceeding = _create_test_application_and_proceeding(
        merits_decision="GRANTED", certificate_issue_date=date(2026, 6, 18)
    )

    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch.object(
            Config,
            "GOV_NOTIFY_APPLICATION_GRANT_TEMPLATE_ID",
            "test-grant-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_application_granted_decision_email(
            application,
            proceeding,
            "provider@example.com",
            certificate_pdf=b"dummy-pdf-content",
        )

        mock_api_client.assert_called_once_with(Config.GOV_NOTIFY_API_KEY)
        call_kwargs = mock_notifications_client.send_email_notification.call_args.kwargs
        assert call_kwargs["email_address"] == "provider@example.com"
        assert call_kwargs["template_id"] == "test-grant-template-id"
        assert isinstance(call_kwargs["personalisation"], dict)
        assert (
            call_kwargs["personalisation"]["laa_reference"] == application.laa_reference
        )
        assert call_kwargs["personalisation"]["issue_date"] == "18 June 2026"


def test_gov_notify_formats_filename(provider_details_port: Mock) -> None:
    from datetime import date

    application, proceeding = _create_test_application_and_proceeding(
        merits_decision="GRANTED", certificate_issue_date=date(2026, 6, 18)
    )

    mock_notifications_client = Mock()
    mock_notifications_client.send_email_notification.return_value = {
        "id": "test-notification-id"
    }
    mock_datetime = datetime(2026, 6, 18, 14, 3, 0, tzinfo=UTC)
    expected_filename = "INQ-YYY-YYY_Certificate_20260618_140300.pdf"

    with (
        patch("app.adapters.gov_notify.NotificationsAPIClient") as mock_api_client,
        patch("app.adapters.gov_notify.datetime") as mock_datetime_module,
        patch("app.adapters.gov_notify.prepare_upload") as mock_prepare_upload,
        patch.object(
            Config,
            "GOV_NOTIFY_APPLICATION_GRANT_TEMPLATE_ID",
            "test-grant-template-id",
        ),
    ):
        mock_api_client.return_value = mock_notifications_client
        mock_datetime_module.now.return_value = mock_datetime
        mock_prepare_upload.return_value = {"file": "encoded-content"}

        adapter = GovNotifyAdapter(provider_details_port)
        adapter.send_application_granted_decision_email(
            application,
            proceeding,
            "provider@example.com",
            certificate_pdf=b"dummy-pdf-content",
        )

        # Verify prepare_upload was called with the correctly formatted filename
        mock_prepare_upload.assert_called_once()
        call_kwargs = mock_prepare_upload.call_args.kwargs
        assert call_kwargs["filename"] == expected_filename
