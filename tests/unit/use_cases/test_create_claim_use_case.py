import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock, call

import pytest

from app.domain.claim_error import ClaimErrorCode
from app.domain.pay_in_full import pay_in_full_claim_from_submitted_poa_claim
from app.domain.payment_extract import (
    PaymentExtractLine,
    poa_claim_payment_extract_lines,
)
from app.models.application.enums import MeritsDecision
from app.models.application.index import Application
from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimStatus,
    ClaimType,
    InquestOutcomeCode,
    InvoiceTypeCode,
    NumberOfCounselInstructed,
    POAType,
    ReasonCode,
    TaxCode,
)
from app.models.claim.index import Claim
from app.models.history.enums import ActorType, HistoryEventReference
from app.models.notifications.enums import NotificationType
from app.ports.application_lookup_port import ApplicationLookupPort
from app.ports.claim.create_claim_decision_amount_port import (
    CreateClaimDecisionAmountPort,
)
from app.ports.claim.create_claim_decision_port import CreateClaimDecisionPort
from app.ports.claim.create_claim_port import CreateClaimPort
from app.ports.claim.create_decision_reason_port import CreateDecisionReasonPort
from app.ports.claim.create_payment_extract_port import CreatePaymentExtractPort
from app.ports.claim.get_claim_decision_port import GetClaimDecisionPort
from app.ports.claim.get_claims_for_application_port import GetClaimsForApplicationPort
from app.ports.claim.update_claim_status_port import (
    UpdateClaimStatusPort,
)
from app.ports.create_history_event_port import CreateHistoryEventPort
from app.ports.provider_details_port import ProviderDetailsPort
from app.use_cases.create_claim import (
    CreateClaimCommand,
    CreateClaimUseCase,
)
from app.use_cases.exceptions import (
    ApplicationNotFoundError,
    InvalidClaimError,
    ProviderOfficeMismatchError,
)
from tests.factories import build_claim, build_claim_decision

_UNSET = object()

FIRM_NAME = "Test Firm Name"


def _make_provider_details_port(firm_name: str = FIRM_NAME):
    port = MagicMock(spec=ProviderDetailsPort)
    port.get_firm_name.return_value = firm_name
    return port


def _make_command(overrides=None) -> CreateClaimCommand:
    payload = {
        "laa_reference": "12345",
        "firm_code": "0A123B",
        "office_codes": frozenset(["0U651L"]),
        "claim_type": ClaimType.PAYMENT_ON_ACCOUNT,
        "poa_type": POAType.PROFIT_COST,
        "net": Decimal("1000.00"),
        "gross": Decimal("1200.00"),
        "vat_zero_total": None,
        "claimant_id": "claimant-123@provider.co.uk",
        "claim_evidence_ids": [uuid.uuid4()],
        "last_working_date": None,
    }
    if overrides is not None:
        payload.update(overrides)
    return CreateClaimCommand(**payload)


def _final_bill_overrides(overrides=None) -> dict:
    payload = {
        "claim_type": ClaimType.FINAL_BILL,
        "poa_type": None,
        "net": None,
        "gross": Decimal("100.00"),
        "vat_zero_total": None,
        "inquest_outcomes": [InquestOutcomeCode.NATURAL_CAUSES],
        "cost_template_file_id": uuid.uuid4(),
        "cost_template_file_name": "costs.xlsx",
        "has_counsel_been_paid": True,
        "has_alternative_funding": False,
        "has_recovery_costs_awarded": True,
        "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
        "financial_recovery_cost": Decimal("200.00"),
        "financial_recovery_damages": Decimal("300.00"),
        "financial_recovery_interest": Decimal("50.00"),
        "paying_party": "Test Council",
        "number_of_counsel_instructed": NumberOfCounselInstructed.TWO,
        "last_working_date": date(2024, 6, 1),
    }
    if overrides is not None:
        payload.update(overrides)
    return payload


def _make_created_claim() -> Claim:
    return build_claim(
        claim_id=1,
        claim_reference="INQC-0000-0001",
        application_id=12345,
        claim_type_id="PAYMENT_ON_ACCOUNT",
        total_profit_cost_net=1000,
        total_profit_cost_gross=1200,
        total_profit_cost_vat_zero=None,
        poa_type_id="PROFIT_COST",
    )


def _make_matching_application(
    firm_code: str = "0A123B", office_id: str = "0U651L"
) -> Application:
    application = MagicMock(spec=Application)
    application.application_id = 12345
    proceeding = MagicMock()
    proceeding.substantive_cost_limitation = 1000
    proceeding.certificate_start_date = None
    application.proceeding = proceeding
    application.provider.firm_code = firm_code
    application.provider.office_id = office_id
    application.provider.email_address = "provider@example.com"
    application.overall_decision = MeritsDecision.GRANTED
    return application


def _make_application_lookup_port(application: Application | None = _UNSET):
    if application is _UNSET:
        application = _make_matching_application()
    if application is not None:
        application.provider.firm_code = "0A123B"
        application.provider.office_id = "0U651L"
    port = MagicMock(spec=ApplicationLookupPort)
    port.get_application_by_laa_reference.return_value = application
    return port


def _make_get_claims_port(claims: list[Claim] | None = None):
    port = MagicMock(spec=GetClaimsForApplicationPort)
    port.get_claims_by_application_id.return_value = claims or []
    return port


def _make_create_claim_decision_port(claim_decision_id: int = 10):
    port = MagicMock(spec=CreateClaimDecisionPort)
    port.create_claim_decision.return_value = build_claim_decision(
        claim_decision_id=claim_decision_id,
        claim_id=1,
        decision=ClaimDecisionStatus.REJECT,
    )
    return port


def _make_create_claim_decision_amount_port():
    return MagicMock(spec=CreateClaimDecisionAmountPort)


def _make_create_payment_extract_port():
    return MagicMock(spec=CreatePaymentExtractPort)


def _make_create_decision_reason_port():
    return MagicMock(spec=CreateDecisionReasonPort)


def _make_update_claim_status_port():
    return MagicMock(spec=UpdateClaimStatusPort)


def _make_get_claim_decision_port(decisions_by_claim_id=None):
    port = MagicMock(spec=GetClaimDecisionPort)
    mapping = decisions_by_claim_id or {}
    port.get_claim_decision_by_claim_id.side_effect = lambda claim_id: mapping.get(
        claim_id
    )
    return port


def _make_use_case(**kwargs):
    kwargs.setdefault(
        "create_history_event_port", MagicMock(spec=CreateHistoryEventPort)
    )
    kwargs.setdefault("provider_details_port", _make_provider_details_port())
    return CreateClaimUseCase(**kwargs)


def _claim_with_poa(poa_type, net, gross, vat_zero=None) -> Claim:
    return build_claim(
        claim_id=1,
        claim_reference="INQC-0000-0001",
        application_id=12345,
        claim_type_id="PAYMENT_ON_ACCOUNT",
        total_profit_cost_net=net,
        total_profit_cost_gross=gross,
        total_profit_cost_vat_zero=vat_zero,
        poa_type_id=poa_type,
    )


def _execute_auto_approval(
    command,
    claim,
    create_claim_decision_amount_port,
    create_payment_extract_port=None,
):
    create_claim_port = MagicMock(spec=CreateClaimPort)
    create_claim_port.create_claim.return_value = claim

    application = MagicMock(spec=Application)
    application.status = "LIVE"
    application.overall_decision = "GRANTED"
    application.proceeding = MagicMock()
    application.proceeding.substantive_cost_limitation = 999999
    application.proceeding.certificate_start_date = None

    use_case = _make_use_case(
        create_claim_port=create_claim_port,
        application_lookup_port=_make_application_lookup_port(application),
        get_claims_for_application_port=_make_get_claims_port(),
        create_claim_decision_port=_make_create_claim_decision_port(),
        create_claim_decision_amount_port=create_claim_decision_amount_port,
        update_claim_status_port=_make_update_claim_status_port(),
        create_payment_extract_port=create_payment_extract_port,
    )
    return use_case.execute(command)


class TestOnlyCreatesClaimForProvidersOwnGrantedApplication:
    def test_execute_raises_application_not_found_when_firm_code_does_not_match(self):
        command = _make_command()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        application_lookup_port = MagicMock(spec=ApplicationLookupPort)
        application_lookup_port.get_application_by_laa_reference.return_value = (
            _make_matching_application(firm_code="ZZ999Z")
        )
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=application_lookup_port,
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(ApplicationNotFoundError):
            use_case.execute(command)
        create_claim_port.create_claim.assert_not_called()

    def test_execute_raises_provider_office_mismatch_when_office_id_not_in_office_codes(
        self,
    ):
        command = _make_command(overrides={"office_codes": frozenset(["00AABB"])})
        create_claim_port = MagicMock(spec=CreateClaimPort)
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(ProviderOfficeMismatchError):
            use_case.execute(command)
        create_claim_port.create_claim.assert_not_called()

    def test_execute_creates_claim_when_office_id_is_one_of_multiple_office_codes(self):
        command = _make_command(
            overrides={"office_codes": frozenset(["00AABB", "0U651L", "00CCDD"])}
        )
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = _make_created_claim()
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        use_case.execute(command)

        create_claim_port.create_claim.assert_called_once()

    def test_execute_raises_application_not_found_when_application_missing(self):
        command = _make_command()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(None),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(ApplicationNotFoundError):
            use_case.execute(command)
        create_claim_port.create_claim.assert_not_called()

    def test_execute_raises_invalid_claim_error_when_application_not_granted(self):
        command = _make_command()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        application = _make_matching_application()
        application.overall_decision = MeritsDecision.SUBMITTED

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert exc_info.value.code == ClaimErrorCode.APPLICATION_NOT_GRANTED
        create_claim_port.create_claim.assert_not_called()


def _make_existing_claim(claim_type, status) -> Claim:
    return build_claim(
        claim_id=99,
        claim_reference="INQC-9999-9999",
        application_id=12345,
        claim_type_id=claim_type,
        status_id=status,
        submission_date=datetime.now(UTC),
        total_profit_cost_gross=Decimal("100.00"),
    )


class TestBlocksNewClaimWhileFinalBillIsActive:
    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "blocking_status", [ClaimStatus.SUBMITTED, ClaimStatus.PAY_IN_FULL]
    )
    def test_execute_raises_invalid_claim_error_when_active_final_bill_exists(
        self, blocking_claim_type, blocking_status
    ):
        command = _make_command()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        existing_claim = _make_existing_claim(blocking_claim_type, blocking_status)

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port([existing_claim]),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert exc_info.value.code == ClaimErrorCode.ACTIVE_FINAL_BILL_EXISTS
        create_claim_port.create_claim.assert_not_called()

    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "non_blocking_status",
        [ClaimStatus.REJECTED, ClaimStatus.REJECTED_WITH_AMENDMENT],
    )
    def test_execute_proceeds_when_existing_final_bill_is_rejected(
        self, blocking_claim_type, non_blocking_status
    ):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        existing_claim = _make_existing_claim(blocking_claim_type, non_blocking_status)

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port([existing_claim]),
        )

        use_case.execute(command)

        create_claim_port.create_claim.assert_called_once()


class TestRejectsClaimWithMissingEvidenceOrInvalidCosts:
    def test_execute_raises_invalid_claim_error_when_no_evidence_ids_provided(self):
        command = _make_command({"claim_evidence_ids": []})
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert exc_info.value.code == ClaimErrorCode.MISSING_CLAIM_EVIDENCE

    def test_execute_raises_invalid_claim_error_when_payment_on_account_without_poa_type(
        self,
    ):
        command = _make_command({"poa_type": None})
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert (
            exc_info.value.code
            == ClaimErrorCode.MISSING_POA_TYPE_FOR_PAYMENT_ON_ACCOUNT
        )

    def test_execute_raises_invalid_claim_error_when_non_payment_on_account_with_poa_type(
        self,
    ):
        command = _make_command(
            {
                "claim_type": ClaimType.FINAL_BILL,
                "poa_type": POAType.PROFIT_COST,
            }
        )
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert (
            exc_info.value.code
            == ClaimErrorCode.POA_TYPE_NOT_ALLOWED_FOR_NON_PAYMENT_ON_ACCOUNT
        )

    def test_execute_raises_invalid_claim_error_when_profit_cost_has_no_costs(self):
        command = _make_command({"net": None, "gross": None, "vat_zero_total": None})
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert exc_info.value.code == ClaimErrorCode.MISSING_TOTAL_CLAIM_COST

    def test_execute_raises_invalid_claim_error_when_net_higher_than_gross(self):
        command = _make_command(
            {"net": Decimal("1200.00"), "gross": Decimal("1000.00")}
        )
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert exc_info.value.code == ClaimErrorCode.NET_TOTAL_HIGHER_THAN_GROSS_TOTAL

    def test_execute_raises_invalid_claim_error_when_non_profit_cost_net_higher_than_gross(
        self,
    ):
        command = _make_command(
            {
                "poa_type": POAType.EXPERT_COST,
                "net": Decimal("120.00"),
                "gross": Decimal("100.00"),
            }
        )
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)

        assert exc_info.value.code == ClaimErrorCode.NET_TOTAL_HIGHER_THAN_GROSS_TOTAL

    def test_execute_raises_invalid_claim_error_when_non_profit_cost_has_no_costs(self):
        command = _make_command(
            {
                "poa_type": POAType.EXPERT_COST,
                "net": None,
                "gross": None,
                "vat_zero_total": None,
            }
        )
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)

        assert exc_info.value.code == ClaimErrorCode.MISSING_NON_PROFIT_COST_TOTAL

    def test_execute_raises_invalid_claim_error_when_mixing_vat_rates(self):
        command = _make_command({"vat_zero_total": Decimal("500.00")})
        use_case = _make_use_case(
            create_claim_port=MagicMock(spec=CreateClaimPort),
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)
        assert exc_info.value.code == ClaimErrorCode.PROFIT_COST_MIXED_VAT

    def test_execute_does_not_raise_for_final_bill_with_gross_only(self):
        command = _make_command(
            {
                "claim_type": ClaimType.FINAL_BILL,
                "poa_type": None,
                "net": None,
                "gross": Decimal("100.00"),
                "vat_zero_total": None,
                "inquest_outcomes": [InquestOutcomeCode.NATURAL_CAUSES],
                "cost_template_file_id": uuid.uuid4(),
                "cost_template_file_name": "costs.xlsx",
                "has_counsel_been_paid": True,
                "has_alternative_funding": False,
                "has_recovery_costs_awarded": True,
                "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
                "financial_recovery_cost": Decimal("200.00"),
                "financial_recovery_damages": Decimal("300.00"),
                "financial_recovery_interest": Decimal("50.00"),
                "paying_party": "Test Council",
                "number_of_counsel_instructed": NumberOfCounselInstructed.TWO,
                "last_working_date": date(2024, 6, 1),
            }
        )
        port = MagicMock(spec=CreateClaimPort)
        port.create_claim.return_value = _make_created_claim()
        use_case = _make_use_case(
            create_claim_port=port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        use_case.execute(command)  # should not raise

    def test_execute_accepts_non_profit_cost_with_vat_zero_only(self):
        command = _make_command(
            {
                "poa_type": POAType.EXPERT_COST,
                "net": None,
                "gross": None,
                "vat_zero_total": Decimal("150.00"),
            }
        )
        port = MagicMock(spec=CreateClaimPort)
        port.create_claim.return_value = _make_created_claim()
        use_case = _make_use_case(
            create_claim_port=port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        use_case.execute(command)

    def test_execute_does_not_raise_when_application_total_exceeds_limit(self):
        command = _make_command()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = _make_created_claim()

        existing_claim = MagicMock(spec=Claim)
        existing_claim.total_profit_cost_gross = Decimal("9000.00")

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        application.proceeding.certificate_start_date = None
        application.overall_decision = MeritsDecision.GRANTED

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port([existing_claim]),
        )

        use_case.execute(command)  # should not raise


class TestSavesClaimWithSubmittedDetailsAndLinkedRecords:
    def test_execute_creates_claim_and_commits(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        application_lookup_port = _make_application_lookup_port()
        application = _make_matching_application()
        application_lookup_port.get_application_by_laa_reference.return_value = (
            application
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=application_lookup_port,
            get_claims_for_application_port=_make_get_claims_port(),
        )
        use_case.execute(command)

        create_claim_port.create_claim.assert_called_once()
        _, kwargs = create_claim_port.create_claim.call_args
        assert kwargs["application_id"] == application.application_id
        assert kwargs["claimant_id"] == command.claimant_id
        assert kwargs["claim"].claim_type == command.claim_type
        create_claim_port.commit.assert_called_once()

    def test_execute_links_claim_evidence_to_created_claim(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )
        use_case.execute(command)

        create_claim_port.link_evidence_to_claim.assert_called_once_with(
            claim.claim_id, command.claim_evidence_ids
        )

    def test_execute_links_inquest_outcomes_to_created_claim(self):
        command = _make_command(
            {
                "claim_type": ClaimType.FINAL_BILL,
                "poa_type": None,
                "net": None,
                "inquest_outcomes": [InquestOutcomeCode.NATURAL_CAUSES],
                "cost_template_file_id": uuid.uuid4(),
                "cost_template_file_name": "costs.xlsx",
                "has_counsel_been_paid": True,
                "has_alternative_funding": False,
                "has_recovery_costs_awarded": True,
                "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
                "financial_recovery_cost": Decimal("200.00"),
                "financial_recovery_damages": Decimal("300.00"),
                "financial_recovery_interest": Decimal("50.00"),
                "paying_party": "Test Council",
                "number_of_counsel_instructed": NumberOfCounselInstructed.TWO,
                "last_working_date": date(2024, 6, 1),
            }
        )
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )
        use_case.execute(command)

        create_claim_port.link_inquest_outcomes_to_claim.assert_called_once_with(
            claim.claim_id, command.inquest_outcomes
        )

    def test_execute_links_cost_template_to_created_claim(self):
        file_id = uuid.uuid4()
        command = _make_command(
            {
                "claim_type": ClaimType.FINAL_BILL,
                "poa_type": None,
                "net": None,
                "inquest_outcomes": [InquestOutcomeCode.NATURAL_CAUSES],
                "cost_template_file_id": file_id,
                "cost_template_file_name": "final_bill_costs.xlsx",
                "has_counsel_been_paid": True,
                "has_alternative_funding": False,
                "has_recovery_costs_awarded": True,
                "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
                "financial_recovery_cost": Decimal("200.00"),
                "financial_recovery_damages": Decimal("300.00"),
                "financial_recovery_interest": Decimal("50.00"),
                "paying_party": "Test Council",
                "number_of_counsel_instructed": NumberOfCounselInstructed.TWO,
                "last_working_date": date(2024, 6, 1),
            }
        )
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )
        use_case.execute(command)

        create_claim_port.link_cost_template_to_claim.assert_called_once_with(
            claim.claim_id, file_id, "final_bill_costs.xlsx"
        )

    def test_execute_does_not_link_cost_template_for_payment_on_account(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )
        use_case.execute(command)

        create_claim_port.link_cost_template_to_claim.assert_not_called()

    def test_execute_returns_created_claim(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )
        result = use_case.execute(command)

        assert result.claim is claim

    def test_execute_uses_validated_domain_values_when_calling_port(self):
        command = _make_command(
            {
                "poa_type": POAType.EXPERT_COST,
                "net": None,
                "gross": None,
                "vat_zero_total": Decimal("150.00"),
            }
        )
        port = MagicMock(spec=CreateClaimPort)
        port.create_claim.return_value = _make_created_claim()
        use_case = _make_use_case(
            create_claim_port=port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        use_case.execute(command)

        _, kwargs = port.create_claim.call_args
        assert kwargs["claim"].net == Decimal("0.00")
        assert kwargs["claim"].gross == Decimal("150.00")
        assert kwargs["claim"].vat_zero_total == Decimal("150.00")

    def test_execute_fetches_application_before_creating_claim(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        application_lookup_port = _make_application_lookup_port()

        marker = {"application_fetched": False}

        def mark_application_fetched(_laa_reference: str) -> Application:
            marker["application_fetched"] = True
            return _make_matching_application()

        def assert_application_fetched_before_create(*_args, **_kwargs) -> MagicMock:
            assert marker["application_fetched"] is True
            return claim

        application_lookup_port.get_application_by_laa_reference.side_effect = (
            mark_application_fetched
        )
        create_claim_port.create_claim.side_effect = (
            assert_application_fetched_before_create
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=application_lookup_port,
            get_claims_for_application_port=_make_get_claims_port(),
        )

        use_case.execute(command)

    def test_execute_fetches_existing_claims_with_correct_laa_reference(self):
        command = _make_command()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = _make_created_claim()
        get_claims_port = _make_get_claims_port()
        application_lookup_port = _make_application_lookup_port()
        application = _make_matching_application()
        application_lookup_port.get_application_by_laa_reference.return_value = (
            application
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=application_lookup_port,
            get_claims_for_application_port=get_claims_port,
        )
        use_case.execute(command)

        get_claims_port.get_claims_by_application_id.assert_called_once_with(
            application.application_id
        )

    def test_execute_passes_last_working_date_to_create_claim_port(self):
        command = _make_command(_final_bill_overrides())
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = _make_created_claim()
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        use_case.execute(command)

        _, kwargs = create_claim_port.create_claim.call_args
        assert kwargs["claim"].last_working_date == date(2024, 6, 1)

    def test_execute_raises_when_final_bill_has_no_last_working_date(self):
        command = _make_command(_final_bill_overrides({"last_working_date": None}))
        create_claim_port = MagicMock(spec=CreateClaimPort)
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)

        assert exc_info.value.code == ClaimErrorCode.MISSING_COUNSEL_DETAILS
        create_claim_port.create_claim.assert_not_called()

    def test_execute_raises_when_payment_on_account_has_last_working_date(self):
        command = _make_command({"last_working_date": date(2024, 6, 1)})
        create_claim_port = MagicMock(spec=CreateClaimPort)
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)

        assert exc_info.value.code == ClaimErrorCode.COUNSEL_DETAILS_NOT_ALLOWED
        create_claim_port.create_claim.assert_not_called()

    def test_execute_raises_when_last_working_date_is_in_the_future(self):
        tomorrow = datetime.now(UTC).date() + timedelta(days=1)
        command = _make_command(_final_bill_overrides({"last_working_date": tomorrow}))
        create_claim_port = MagicMock(spec=CreateClaimPort)
        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
        )

        with pytest.raises(InvalidClaimError) as exc_info:
            use_case.execute(command)

        assert exc_info.value.code == ClaimErrorCode.LAST_WORKING_DATE_IN_FUTURE
        create_claim_port.create_claim.assert_not_called()


class TestNotifiesProviderAndRecordsSubmissionHistory:
    def test_execute_sends_claim_submission_email_when_application_exists(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = MagicMock(spec=Application)
        proceeding = MagicMock()
        proceeding.substantive_cost_limitation = 1000
        proceeding.certificate_start_date = None
        application.proceeding = proceeding
        application.provider.firm_code = "0A123B"
        application.provider.email_address = "provider@example.com"
        application.overall_decision = MeritsDecision.GRANTED
        gov_notify_port = MagicMock()

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            gov_notify_port=gov_notify_port,
        )

        use_case.execute(command)

        gov_notify_port.send_claim_submit_confirmation_email.assert_called_once_with(
            claim=claim,
            application=application,
            recipient_email="provider@example.com",
            firm_name=FIRM_NAME,
        )

    def test_execute_creates_submission_confirmation_history_event_when_notify_succeeds(
        self,
    ):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = _make_matching_application()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
            gov_notify_port=gov_notify_port,
        )

        use_case.execute(command)

        create_history_event_port.create_history_event.assert_any_call(
            event_reference=HistoryEventReference.CLAIM_SUBMISSION_CONFIRMATION,
            actor=ActorType.SYSTEM,
            actor_type=ActorType.SYSTEM,
            application_id=application.application_id,
            event_data={
                "recipient": application.provider.email_address,
                "channel": NotificationType.EMAIL,
            },
        )
        create_history_event_port.commit.assert_called_once()
        create_history_event_port.rollback.assert_not_called()

    def test_execute_does_not_create_submission_confirmation_history_event_when_notify_fails(
        self,
    ):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = _make_matching_application()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()
        gov_notify_port.send_claim_submit_confirmation_email.side_effect = RuntimeError(
            "notify failed"
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
            gov_notify_port=gov_notify_port,
        )

        use_case.execute(command)

        create_history_event_port.commit.assert_not_called()
        create_history_event_port.rollback.assert_called_once()

    def test_execute_creates_claim_approved_history_event_when_notify_succeeds(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = _make_matching_application()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
            gov_notify_port=gov_notify_port,
        )

        use_case.execute(command)

        create_history_event_port.create_history_event.assert_any_call(
            event_reference=HistoryEventReference.CLAIM_SUBMISSION_CONFIRMATION,
            actor=ActorType.SYSTEM,
            actor_type=ActorType.SYSTEM,
            application_id=application.application_id,
            event_data={
                "recipient": application.provider.email_address,
                "channel": NotificationType.EMAIL,
            },
        )
        create_history_event_port.commit.assert_called_once()
        create_history_event_port.rollback.assert_not_called()

    def test_execute_does_not_create_claim_approved_history_event_when_notify_fails(
        self,
    ):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = _make_matching_application()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()
        gov_notify_port.send_claim_submit_confirmation_email.side_effect = RuntimeError(
            "notify failed"
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
            gov_notify_port=gov_notify_port,
        )

        use_case.execute(command)

        create_history_event_port.commit.assert_not_called()
        create_history_event_port.rollback.assert_called_once()

    def test_execute_does_not_notify_when_create_history_event_fails(self):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = _make_matching_application()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        create_history_event_port.create_history_event.side_effect = [
            None,
            Exception("Unable to create event"),
        ]
        gov_notify_port = MagicMock()

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
            gov_notify_port=gov_notify_port,
        )

        use_case.execute(command)

        gov_notify_port.send_claim_submit_confirmation_email.assert_not_called()
        create_history_event_port.commit.assert_not_called()

    def test_execute_creates_claim_submitted_history_event_when_submission_succeeds(
        self,
    ):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        application = _make_matching_application()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
        )

        use_case.execute(command)

        create_history_event_port.create_history_event.assert_called_once_with(
            event_reference=HistoryEventReference.CLAIM_SUBMITTED,
            actor=command.claimant_id,
            actor_type=ActorType.PROVIDER,
            application_id=application.application_id,
            event_data={
                "claim_type": command.claim_type,
                "claim_reference": claim.claim_reference,
            },
        )
        create_claim_port.commit.assert_called_once_with()

    def test_execute_rolls_back_claim_and_history_when_history_event_creation_fails(
        self,
    ):
        command = _make_command()
        claim = _make_created_claim()
        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        create_history_event_port.create_history_event.side_effect = Exception(
            "Unable to create event"
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(),
            get_claims_for_application_port=_make_get_claims_port(),
            create_history_event_port=create_history_event_port,
        )

        with pytest.raises(Exception, match="Unable to create event"):
            use_case.execute(command)

        create_claim_port.commit.assert_not_called()
        create_claim_port.rollback.assert_called_once_with()


def _execute_auto_rejection(create_history_event_port, gov_notify_port, fail_reject):
    command = _make_command({"net": Decimal("1.00"), "gross": Decimal("1.00")})
    create_claim_port = MagicMock(spec=CreateClaimPort)
    create_claim_port.create_claim.return_value = _make_created_claim()
    create_decision_reason_port = _make_create_decision_reason_port()
    if fail_reject:
        create_decision_reason_port.create_decision_reason.side_effect = Exception(
            "Unable to create decision reason"
        )

    application = _make_matching_application()
    application.proceeding.substantive_cost_limitation = 999999
    existing_claims = [
        build_claim(
            claim_id=index + 100,
            application_id=12345,
            claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
            status_id=ClaimStatus.SUBMITTED,
            poa_type_id=POAType.PROFIT_COST,
            submission_date=datetime.now(UTC),
            total_profit_cost_net=Decimal("1.00"),
            total_profit_cost_gross=Decimal("1.00"),
        )
        for index in range(4)
    ]

    use_case = _make_use_case(
        create_claim_port=create_claim_port,
        application_lookup_port=_make_application_lookup_port(application),
        get_claims_for_application_port=_make_get_claims_port(existing_claims),
        create_claim_decision_port=_make_create_claim_decision_port(),
        create_decision_reason_port=create_decision_reason_port,
        update_claim_status_port=_make_update_claim_status_port(),
        create_history_event_port=create_history_event_port,
        gov_notify_port=gov_notify_port,
    )
    return use_case.execute(command)


class TestAutoRejectsClaimThatFailsEligibilityRules:
    @pytest.mark.parametrize(
        ("cost_limit", "expected_reasons"),
        [
            (999999, [ReasonCode.MAX_POA_CLAIMS_EXCEEDED]),
            (
                0,
                [
                    ReasonCode.MAX_POA_CLAIMS_EXCEEDED,
                    ReasonCode.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT,
                ],
            ),
        ],
    )
    def test_execute_persists_auto_reject_and_returns_rejection_reasons_and_creates_history_event(
        self, cost_limit, expected_reasons
    ):
        command = _make_command({"net": Decimal("1.00"), "gross": Decimal("1.00")})
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        create_decision_reason_port = _make_create_decision_reason_port()
        update_claim_status_port = _make_update_claim_status_port()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = cost_limit
        application.proceeding.certificate_start_date = None
        application.overall_decision = MeritsDecision.GRANTED

        existing_claims = [
            build_claim(
                claim_id=index + 100,
                application_id=12345,
                claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
                status_id=ClaimStatus.SUBMITTED,
                poa_type_id=POAType.PROFIT_COST,
                submission_date=datetime.now(UTC),
                total_profit_cost_net=Decimal("1.00"),
                total_profit_cost_gross=Decimal("1.00"),
            )
            for index in range(4)
        ]

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(existing_claims),
            create_claim_decision_port=create_claim_decision_port,
            create_decision_reason_port=create_decision_reason_port,
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.REJECTED
        assert result.rejection_reasons == expected_reasons
        create_claim_decision_port.create_claim_decision.assert_called_once_with(
            claim_id=1,
            decision_status=ClaimDecisionStatus.REJECT,
        )
        assert create_decision_reason_port.create_decision_reason.call_args_list == [
            call(claim_decision_id=10, reason_code=reason, justification=None)
            for reason in expected_reasons
        ]
        update_claim_status_port.update_claim_status.assert_called_once_with(
            claim_id=1,
            status=ClaimStatus.REJECTED,
        )
        create_history_event_port.create_history_event.assert_any_call(
            event_reference=HistoryEventReference.POA_AUTO_REJECTED,
            actor=ActorType.SYSTEM,
            actor_type=ActorType.SYSTEM,
            application_id=application.application_id,
            event_data={
                "claim_reference": "INQC-0000-0001",
                "rejection_reasons": [reason.value for reason in expected_reasons],
            },
        )
        assert create_claim_port.commit.call_count == 2

    def test_execute_does_not_send_submission_email_or_history_event_when_claim_auto_rejected(
        self,
    ):
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()

        result = _execute_auto_rejection(
            create_history_event_port, gov_notify_port, fail_reject=False
        )

        assert result.claim.status_id == ClaimStatus.REJECTED
        gov_notify_port.send_claim_submit_confirmation_email.assert_not_called()
        gov_notify_port.send_claim_rejected_decision_email.assert_not_called()
        references = [
            c.kwargs["event_reference"]
            for c in create_history_event_port.create_history_event.mock_calls
        ]
        assert HistoryEventReference.CLAIM_SUBMISSION_CONFIRMATION not in references

    def test_execute_sends_submission_email_when_auto_reject_persistence_fails(self):
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()

        result = _execute_auto_rejection(
            create_history_event_port, gov_notify_port, fail_reject=True
        )

        assert result.claim.status_id == ClaimStatus.SUBMITTED
        gov_notify_port.send_claim_submit_confirmation_email.assert_called_once()

    def test_execute_returns_submitted_claim_when_auto_reject_persistence_fails_and_does_not_create_history_event(
        self,
    ):
        command = _make_command({"net": Decimal("1.00"), "gross": Decimal("1.00")})
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        create_decision_reason_port = _make_create_decision_reason_port()
        create_decision_reason_port.create_decision_reason.side_effect = Exception(
            "Unable to create decision reason"
        )
        update_claim_status_port = _make_update_claim_status_port()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None
        application.overall_decision = MeritsDecision.GRANTED

        existing_claims = [
            build_claim(
                claim_id=index + 200,
                application_id=12345,
                claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
                status_id=ClaimStatus.SUBMITTED,
                poa_type_id=POAType.PROFIT_COST,
                submission_date=datetime.now(UTC),
                total_profit_cost_net=Decimal("1.00"),
                total_profit_cost_gross=Decimal("1.00"),
            )
            for index in range(4)
        ]

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(existing_claims),
            create_claim_decision_port=create_claim_decision_port,
            create_decision_reason_port=create_decision_reason_port,
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.SUBMITTED
        assert result.rejection_reasons is None
        create_history_event_port.create_history_event.assert_called()  # This is for the claim submitted history event
        assert all(
            event.kwargs["event_reference"] != HistoryEventReference.POA_AUTO_REJECTED
            for event in create_history_event_port.create_history_event.mock_calls
        )
        create_claim_port.rollback.assert_called_once()
        assert create_claim_port.commit.call_count == 1

    def test_execute_auto_reject_does_not_persist_when_auto_reject_create_history_event_fails(
        self,
    ):
        command = _make_command({"net": Decimal("1.00"), "gross": Decimal("1.00")})
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        create_decision_reason_port = _make_create_decision_reason_port()
        update_claim_status_port = _make_update_claim_status_port()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        create_history_event_port.create_history_event.side_effect = [
            None,
            Exception("Unable to create event"),
        ]

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None
        application.overall_decision = MeritsDecision.GRANTED

        existing_claims = [
            build_claim(
                claim_id=index + 100,
                application_id=12345,
                claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
                status_id=ClaimStatus.SUBMITTED,
                poa_type_id=POAType.PROFIT_COST,
                submission_date=datetime.now(UTC),
                total_profit_cost_net=Decimal("1.00"),
                total_profit_cost_gross=Decimal("1.00"),
            )
            for index in range(4)
        ]

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(existing_claims),
            create_claim_decision_port=create_claim_decision_port,
            create_decision_reason_port=create_decision_reason_port,
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.SUBMITTED
        assert result.rejection_reasons is None
        create_decision_reason_port.create_decision_reason.assert_called_once_with(
            claim_decision_id=10,
            reason_code=ReasonCode.MAX_POA_CLAIMS_EXCEEDED,
            justification=None,
        )
        update_claim_status_port.update_claim_status.assert_called_once_with(
            claim_id=1,
            status=ClaimStatus.REJECTED,
        )
        create_history_event_port.create_history_event.assert_any_call(
            event_reference=HistoryEventReference.POA_AUTO_REJECTED,
            actor=ActorType.SYSTEM,
            actor_type=ActorType.SYSTEM,
            application_id=application.application_id,
            event_data={
                "claim_reference": "INQC-0000-0001",
                "rejection_reasons": ["MAX_POA_CLAIMS_EXCEEDED"],
            },
        )
        assert (
            create_claim_port.commit.call_count == 1
        )  # This commit is for create claim
        assert (
            create_claim_port.rollback.call_count == 1
        )  # This rollback is for auto reject claim


class TestBuildsPaymentExtractLinesForPoaClaim:
    def test_build_payment_extract_maps_vat_profit_cost_claim(self):
        claim = _claim_with_poa(
            POAType.PROFIT_COST, Decimal("1000.00"), Decimal("1200.00")
        )

        lines = poa_claim_payment_extract_lines(
            claim, pay_in_full_claim_from_submitted_poa_claim(claim)
        )

        assert lines == [
            PaymentExtractLine(
                sequence_number=1,
                invoice_number="INQC-0000-0001_001",
                invoice_amount=Decimal("960.00"),
                invoice_date=claim.submission_date.date(),
                invoice_type=InvoiceTypeCode.POA,
                tax_code=TaxCode.GB_VAT_20,
            )
        ]

    def test_build_payment_extract_maps_zero_vat_profit_cost_claim(self):
        claim = _claim_with_poa(
            POAType.PROFIT_COST, None, None, vat_zero=Decimal("1000.00")
        )

        lines = poa_claim_payment_extract_lines(
            claim, pay_in_full_claim_from_submitted_poa_claim(claim)
        )

        assert lines == [
            PaymentExtractLine(
                sequence_number=1,
                invoice_number="INQC-0000-0001_001",
                invoice_amount=Decimal("800.00"),
                invoice_date=claim.submission_date.date(),
                invoice_type=InvoiceTypeCode.POA,
                tax_code=TaxCode.ZERO_VAT,
            )
        ]

    def test_build_payment_extract_maps_disbursement_claim_to_two_lines(self):
        claim = _claim_with_poa(
            POAType.EXPERT_COST,
            Decimal("1000.00"),
            Decimal("1200.00"),
            vat_zero=Decimal("200.00"),
        )

        lines = poa_claim_payment_extract_lines(
            claim, pay_in_full_claim_from_submitted_poa_claim(claim)
        )

        assert lines == [
            PaymentExtractLine(
                sequence_number=1,
                invoice_number="INQC-0000-0001_001",
                invoice_amount=Decimal("1000.00"),
                invoice_date=claim.submission_date.date(),
                invoice_type=InvoiceTypeCode.POA,
                tax_code=TaxCode.GB_VAT_20,
            ),
            PaymentExtractLine(
                sequence_number=2,
                invoice_number="INQC-0000-0001_002",
                invoice_amount=Decimal("200.00"),
                invoice_date=claim.submission_date.date(),
                invoice_type=InvoiceTypeCode.POA,
                tax_code=TaxCode.ZERO_VAT,
            ),
        ]


class TestAutoApprovesEligiblePaymentOnAccountClaim:
    def test_execute_auto_approves_eligible_payment_on_account_claim(self):
        command = _make_command(
            {"net": Decimal("50000.00"), "gross": Decimal("50000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        create_claim_decision_amount_port = _make_create_claim_decision_amount_port()
        create_payment_extract_port = _make_create_payment_extract_port()
        update_claim_status_port = _make_update_claim_status_port()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            create_claim_decision_amount_port=create_claim_decision_amount_port,
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
            create_payment_extract_port=create_payment_extract_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.PAY_IN_FULL
        assert result.rejection_reasons is None
        create_claim_decision_port.create_claim_decision.assert_called_once_with(
            claim_id=1,
            decision_status=ClaimDecisionStatus.PAY_IN_FULL,
        )
        create_claim_decision_amount_port.create_claim_decision_amount.assert_called_once_with(
            claim_decision_id=10,
            profit_cost_net=claim.total_profit_cost_net,
            profit_cost_gross=claim.total_profit_cost_gross,
            profit_cost_vat_zero=claim.total_profit_cost_vat_zero,
            disbursement_net=None,
            disbursement_gross=None,
            disbursement_vat_zero=None,
        )
        create_payment_extract_port.create_payment_extract.assert_called_once_with(
            claim_id=1,
            lines=[
                PaymentExtractLine(
                    sequence_number=1,
                    invoice_number="INQC-0000-0001_001",
                    invoice_amount=Decimal("960.00"),
                    invoice_date=claim.submission_date.date(),
                    invoice_type=InvoiceTypeCode.POA,
                    tax_code=TaxCode.GB_VAT_20,
                )
            ],
        )
        update_claim_status_port.update_claim_status.assert_called_once_with(
            claim_id=1,
            status=ClaimStatus.PAY_IN_FULL,
        )
        create_history_event_port.create_history_event.assert_any_call(
            event_reference=HistoryEventReference.POA_AUTO_APPROVED,
            actor=ActorType.SYSTEM,
            actor_type=ActorType.SYSTEM,
            application_id=application.application_id,
            event_data={"claim_reference": "INQC-0000-0001"},
        )
        assert create_claim_port.commit.call_count == 2

    def test_execute_auto_approval_persists_profit_cost_amounts_for_profit_cost_poa(
        self,
    ):
        command = _make_command(
            {
                "poa_type": POAType.PROFIT_COST,
                "net": Decimal("40000.00"),
                "gross": Decimal("40000.00"),
            }
        )
        claim = _claim_with_poa(
            POAType.PROFIT_COST, Decimal("40000.00"), Decimal("40000.00")
        )
        amount_port = _make_create_claim_decision_amount_port()
        extract_port = _make_create_payment_extract_port()

        result = _execute_auto_approval(command, claim, amount_port, extract_port)

        assert result.claim.status_id == ClaimStatus.PAY_IN_FULL
        amount_port.create_claim_decision_amount.assert_called_once_with(
            claim_decision_id=10,
            profit_cost_net=Decimal("40000.00"),
            profit_cost_gross=Decimal("40000.00"),
            profit_cost_vat_zero=None,
            disbursement_net=None,
            disbursement_gross=None,
            disbursement_vat_zero=None,
        )
        extract_port.create_payment_extract.assert_called_once_with(
            claim_id=1,
            lines=[
                PaymentExtractLine(
                    sequence_number=1,
                    invoice_number="INQC-0000-0001_001",
                    invoice_amount=Decimal("38400.00"),
                    invoice_date=claim.submission_date.date(),
                    invoice_type=InvoiceTypeCode.POA,
                    tax_code=TaxCode.GB_VAT_20,
                )
            ],
        )

    def test_execute_auto_approval_persists_zero_vat_payment_extract_for_profit_cost_poa(
        self,
    ):
        command = _make_command(
            {
                "poa_type": POAType.PROFIT_COST,
                "net": None,
                "gross": None,
                "vat_zero_total": Decimal("1000.00"),
            }
        )
        claim = _claim_with_poa(
            POAType.PROFIT_COST, None, None, vat_zero=Decimal("1000.00")
        )
        amount_port = _make_create_claim_decision_amount_port()
        extract_port = _make_create_payment_extract_port()

        result = _execute_auto_approval(command, claim, amount_port, extract_port)

        assert result.claim.status_id == ClaimStatus.PAY_IN_FULL
        amount_port.create_claim_decision_amount.assert_called_once_with(
            claim_decision_id=10,
            profit_cost_net=None,
            profit_cost_gross=None,
            profit_cost_vat_zero=Decimal("1000.00"),
            disbursement_net=None,
            disbursement_gross=None,
            disbursement_vat_zero=None,
        )
        extract_port.create_payment_extract.assert_called_once_with(
            claim_id=1,
            lines=[
                PaymentExtractLine(
                    sequence_number=1,
                    invoice_number="INQC-0000-0001_001",
                    invoice_amount=Decimal("800.00"),
                    invoice_date=claim.submission_date.date(),
                    invoice_type=InvoiceTypeCode.POA,
                    tax_code=TaxCode.ZERO_VAT,
                )
            ],
        )

    def test_execute_auto_approval_persists_disbursement_amounts_for_expert_cost_poa(
        self,
    ):
        command = _make_command(
            {
                "poa_type": POAType.EXPERT_COST,
                "net": Decimal("40000.00"),
                "gross": Decimal("40000.00"),
            }
        )
        claim = _claim_with_poa(
            POAType.EXPERT_COST, Decimal("40000.00"), Decimal("40000.00")
        )
        amount_port = _make_create_claim_decision_amount_port()
        extract_port = _make_create_payment_extract_port()

        result = _execute_auto_approval(command, claim, amount_port, extract_port)

        assert result.claim.status_id == ClaimStatus.PAY_IN_FULL
        amount_port.create_claim_decision_amount.assert_called_once_with(
            claim_decision_id=10,
            profit_cost_net=None,
            profit_cost_gross=None,
            profit_cost_vat_zero=None,
            disbursement_net=Decimal("40000.00"),
            disbursement_gross=Decimal("40000.00"),
            disbursement_vat_zero=None,
        )
        extract_port.create_payment_extract.assert_called_once_with(
            claim_id=1,
            lines=[
                PaymentExtractLine(
                    sequence_number=1,
                    invoice_number="INQC-0000-0001_001",
                    invoice_amount=Decimal("40000.00"),
                    invoice_date=claim.submission_date.date(),
                    invoice_type=InvoiceTypeCode.POA,
                    tax_code=TaxCode.GB_VAT_20,
                )
            ],
        )

    def test_execute_auto_approval_persists_disbursement_amounts_for_non_expert_poa(
        self,
    ):
        command = _make_command(
            {
                "poa_type": POAType.NON_EXPERT_DISBURSEMENT,
                "net": Decimal("40000.00"),
                "gross": Decimal("40000.00"),
            }
        )
        claim = _claim_with_poa(
            POAType.NON_EXPERT_DISBURSEMENT, Decimal("40000.00"), Decimal("40000.00")
        )
        amount_port = _make_create_claim_decision_amount_port()
        extract_port = _make_create_payment_extract_port()

        result = _execute_auto_approval(command, claim, amount_port, extract_port)

        assert result.claim.status_id == ClaimStatus.PAY_IN_FULL
        amount_port.create_claim_decision_amount.assert_called_once_with(
            claim_decision_id=10,
            profit_cost_net=None,
            profit_cost_gross=None,
            profit_cost_vat_zero=None,
            disbursement_net=Decimal("40000.00"),
            disbursement_gross=Decimal("40000.00"),
            disbursement_vat_zero=None,
        )
        extract_port.create_payment_extract.assert_called_once_with(
            claim_id=1,
            lines=[
                PaymentExtractLine(
                    sequence_number=1,
                    invoice_number="INQC-0000-0001_001",
                    invoice_amount=Decimal("40000.00"),
                    invoice_date=claim.submission_date.date(),
                    invoice_type=InvoiceTypeCode.POA,
                    tax_code=TaxCode.GB_VAT_20,
                )
            ],
        )

    def test_execute_does_not_persist_decision_amount_when_claim_auto_rejected(self):
        command = _make_command(
            {"net": Decimal("5000.00"), "gross": Decimal("5000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        amount_port = _make_create_claim_decision_amount_port()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=_make_create_claim_decision_port(),
            create_claim_decision_amount_port=amount_port,
            create_decision_reason_port=_make_create_decision_reason_port(),
            update_claim_status_port=_make_update_claim_status_port(),
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.REJECTED
        amount_port.create_claim_decision_amount.assert_not_called()

    def test_execute_does_not_persist_decision_amount_when_claim_needs_manual_review(
        self,
    ):
        command = _make_command(
            {"net": Decimal("50000.01"), "gross": Decimal("50000.01")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        amount_port = _make_create_claim_decision_amount_port()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=_make_create_claim_decision_port(),
            create_claim_decision_amount_port=amount_port,
            update_claim_status_port=_make_update_claim_status_port(),
        )

        result = use_case.execute(command)

        assert result.claim.status_id != ClaimStatus.PAY_IN_FULL
        amount_port.create_claim_decision_amount.assert_not_called()

    def test_execute_reverts_to_submitted_when_persisting_decision_amount_fails(self):
        command = _make_command(
            {"net": Decimal("50000.00"), "gross": Decimal("50000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        amount_port = _make_create_claim_decision_amount_port()
        amount_port.create_claim_decision_amount.side_effect = Exception(
            "Unable to persist decision amount"
        )
        update_claim_status_port = _make_update_claim_status_port()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            create_claim_decision_amount_port=amount_port,
            update_claim_status_port=update_claim_status_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.SUBMITTED
        assert result.rejection_reasons is None
        update_claim_status_port.update_claim_status.assert_not_called()
        assert create_claim_port.commit.call_count == 1
        assert create_claim_port.rollback.call_count == 1

    def test_execute_does_not_send_grant_email_when_auto_approving_poa_claim(self):
        command = _make_command(
            {"net": Decimal("50000.00"), "gross": Decimal("50000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        update_claim_status_port = _make_update_claim_status_port()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        gov_notify_port = MagicMock()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.provider.email_address = "provider@example.com"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            create_claim_decision_amount_port=_make_create_claim_decision_amount_port(),
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
            gov_notify_port=gov_notify_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.PAY_IN_FULL
        gov_notify_port.send_claim_granted_decision_email.assert_not_called()

    def test_execute_does_not_create_history_event_if_auto_approve_eligible_update_claim_status_fails(
        self,
    ):
        command = _make_command(
            {"net": Decimal("50000.00"), "gross": Decimal("50000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        update_claim_status_port = _make_update_claim_status_port()
        update_claim_status_port.update_claim_status.side_effect = Exception(
            "Unable to update claim status"
        )
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            create_claim_decision_amount_port=_make_create_claim_decision_amount_port(),
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.SUBMITTED
        assert result.rejection_reasons is None
        create_claim_decision_port.create_claim_decision.assert_called_once_with(
            claim_id=1,
            decision_status=ClaimDecisionStatus.PAY_IN_FULL,
        )
        update_claim_status_port.update_claim_status.assert_called_once_with(
            claim_id=1,
            status=ClaimStatus.PAY_IN_FULL,
        )
        assert (
            call(
                event_reference=HistoryEventReference.POA_AUTO_APPROVED,
                actor=ActorType.SYSTEM,
                actor_type=ActorType.SYSTEM,
                application_id=application.application_id,
                event_data={"claim_reference": "INQC-0000-0001"},
            )
            not in create_history_event_port.create_history_event.mock_calls
        )
        assert create_claim_port.commit.call_count == 1
        assert create_claim_port.rollback.call_count == 1

    def test_execute_does_not_auto_approve_if_create_history_event_fails(self):
        command = _make_command(
            {"net": Decimal("50000.00"), "gross": Decimal("50000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        update_claim_status_port = _make_update_claim_status_port()
        create_history_event_port = MagicMock(spec=CreateHistoryEventPort)
        create_history_event_port.create_history_event.side_effect = [
            None,
            Exception("Unable to create event"),
        ]

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            create_claim_decision_amount_port=_make_create_claim_decision_amount_port(),
            update_claim_status_port=update_claim_status_port,
            create_history_event_port=create_history_event_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id == ClaimStatus.SUBMITTED
        assert result.rejection_reasons is None
        create_claim_decision_port.create_claim_decision.assert_called_once_with(
            claim_id=1,
            decision_status=ClaimDecisionStatus.PAY_IN_FULL,
        )
        update_claim_status_port.update_claim_status.assert_called_once_with(
            claim_id=1,
            status=ClaimStatus.PAY_IN_FULL,
        )
        create_history_event_port.create_history_event.assert_any_call(
            event_reference=HistoryEventReference.POA_AUTO_APPROVED,
            actor=ActorType.SYSTEM,
            actor_type=ActorType.SYSTEM,
            application_id=application.application_id,
            event_data={"claim_reference": "INQC-0000-0001"},
        )
        assert create_claim_port.commit.call_count == 1
        assert create_claim_port.rollback.call_count == 1

    def test_execute_does_not_auto_approve_when_amount_exceeds_threshold(self):
        command = _make_command(
            {"net": Decimal("50000.01"), "gross": Decimal("50000.01")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        update_claim_status_port = _make_update_claim_status_port()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            update_claim_status_port=update_claim_status_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id != ClaimStatus.PAY_IN_FULL
        assert result.rejection_reasons is None
        create_claim_decision_port.create_claim_decision.assert_not_called()
        update_claim_status_port.update_claim_status.assert_not_called()
        assert create_claim_port.commit.call_count == 1

    def test_execute_does_not_auto_approve_non_payment_on_account_claim(self):
        command = _make_command(
            {
                "claim_type": ClaimType.FINAL_BILL,
                "poa_type": None,
                "net": None,
                "gross": Decimal("50000.00"),
                "inquest_outcomes": [InquestOutcomeCode.NATURAL_CAUSES],
                "cost_template_file_id": uuid.uuid4(),
                "cost_template_file_name": "costs.xlsx",
                "has_counsel_been_paid": True,
                "has_alternative_funding": False,
                "has_recovery_costs_awarded": True,
                "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
                "financial_recovery_cost": Decimal("200.00"),
                "financial_recovery_damages": Decimal("300.00"),
                "financial_recovery_interest": Decimal("50.00"),
                "paying_party": "Test Council",
                "number_of_counsel_instructed": NumberOfCounselInstructed.TWO,
                "last_working_date": date(2024, 6, 1),
            }
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        update_claim_status_port = _make_update_claim_status_port()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 999999
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(),
            create_claim_decision_port=create_claim_decision_port,
            update_claim_status_port=update_claim_status_port,
        )

        result = use_case.execute(command)

        assert result.claim.status_id != ClaimStatus.PAY_IN_FULL
        create_claim_decision_port.create_claim_decision.assert_not_called()
        update_claim_status_port.update_claim_status.assert_not_called()


class TestCalculatesRemainingFundsAfterNewClaim:
    def test_execute_sets_funds_from_cumulative_approved_claims_and_new_amount(self):
        command = _make_command({"net": Decimal("800.00"), "gross": Decimal("1000.00")})
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 10000
        application.proceeding.certificate_start_date = None

        def _existing_claim(claim_id, gross=None, vat_zero=None):
            return build_claim(
                claim_id=claim_id,
                application_id=12345,
                claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
                status_id=ClaimStatus.PAY_IN_FULL,
                poa_type_id=POAType.PROFIT_COST,
                submission_date=datetime.now(UTC),
                total_profit_cost_gross=gross,
                total_profit_cost_vat_zero=vat_zero,
            )

        granted = _existing_claim(2, gross=Decimal("2000.00"))
        paid_in_full = _existing_claim(3, vat_zero=Decimal("1500.00"))
        rejected = _existing_claim(4, gross=Decimal("5000.00"))
        pending = _existing_claim(5, gross=Decimal("3000.00"))

        get_claim_decision_port = _make_get_claim_decision_port(
            {
                2: build_claim_decision(
                    claim_decision_id=2, claim_id=2, decision=ClaimDecisionStatus.GRANT
                ),
                3: build_claim_decision(
                    claim_decision_id=3,
                    claim_id=3,
                    decision=ClaimDecisionStatus.PAY_IN_FULL,
                ),
                4: build_claim_decision(
                    claim_decision_id=4, claim_id=4, decision=ClaimDecisionStatus.REJECT
                ),
                5: build_claim_decision(
                    claim_decision_id=5,
                    claim_id=5,
                    decision=ClaimDecisionStatus.PENDING,
                ),
            }
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port(
                [granted, paid_in_full, rejected, pending]
            ),
            get_claim_decision_port=get_claim_decision_port,
        )

        use_case.execute(command)

        # 10000 limit - (2000 + 1500 approved) - 1000 new claim requested = 5500
        funds_arg = create_claim_port.create_claim.call_args.kwargs[
            "total_funds_remaining_after_claim"
        ]
        assert funds_arg == Decimal("5500.00")

    def test_execute_sets_funds_deducting_new_amount_even_when_auto_approved(self):
        command = _make_command(
            {"net": Decimal("2000.00"), "gross": Decimal("2000.00")}
        )
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim
        create_claim_decision_port = _make_create_claim_decision_port()
        update_claim_status_port = _make_update_claim_status_port()

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 10000
        application.proceeding.certificate_start_date = None

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port([]),
            create_claim_decision_port=create_claim_decision_port,
            create_claim_decision_amount_port=_make_create_claim_decision_amount_port(),
            update_claim_status_port=update_claim_status_port,
            get_claim_decision_port=_make_get_claim_decision_port(),
        )

        use_case.execute(command)

        # No existing claims, so 10000 - 2000 (this claim's requested amount) = 8000
        funds_arg = create_claim_port.create_claim.call_args.kwargs[
            "total_funds_remaining_after_claim"
        ]
        assert funds_arg == Decimal("8000.00")

    def test_execute_sets_funds_without_decision_port_treats_existing_as_unapproved(
        self,
    ):
        command = _make_command({"net": Decimal("500.00"), "gross": Decimal("500.00")})
        claim = _make_created_claim()

        create_claim_port = MagicMock(spec=CreateClaimPort)
        create_claim_port.create_claim.return_value = claim

        application = MagicMock(spec=Application)
        application.status = "LIVE"
        application.overall_decision = "GRANTED"
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 10000
        application.proceeding.certificate_start_date = None

        existing_claim = build_claim(
            claim_id=2,
            application_id=12345,
            claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
            status_id=ClaimStatus.PAY_IN_FULL,
            poa_type_id=POAType.PROFIT_COST,
            submission_date=datetime.now(UTC),
            total_profit_cost_gross=Decimal("2000.00"),
        )

        use_case = _make_use_case(
            create_claim_port=create_claim_port,
            application_lookup_port=_make_application_lookup_port(application),
            get_claims_for_application_port=_make_get_claims_port([existing_claim]),
        )

        use_case.execute(command)

        # Without a decision port the existing claim is not treated as approved:
        # 10000 - 500 (new claim requested amount) = 9500
        funds_arg = create_claim_port.create_claim.call_args.kwargs[
            "total_funds_remaining_after_claim"
        ]
        assert funds_arg == Decimal("9500.00")
