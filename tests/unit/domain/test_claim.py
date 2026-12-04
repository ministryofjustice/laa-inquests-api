import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from app.domain.claim import Claim, ExistingClaimSummary
from app.domain.claim_error import ClaimErrorCode, ClaimValidationError
from app.domain.claim_rejection import ClaimRejectionReason
from app.domain.claim_total import resolve_claim_total
from app.models.application.enums import MeritsDecision
from app.models.application.index import Application
from app.models.claim.enums import (
    ClaimStatus,
    ClaimType,
    InquestOutcomeCode,
    NumberOfCounselInstructed,
    POAType,
)

LAST_WORKING_DATE = date(2026, 6, 1)


def _disbursement_claim(
    net: Decimal | None,
    gross: Decimal | None,
    vat_zero_total: Decimal | None,
    poa_type: POAType = POAType.EXPERT_COST,
) -> Claim:
    return Claim(
        claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
        poa_type=poa_type,
        net=net,
        gross=gross,
        vat_zero_total=vat_zero_total,
    )


def _final_bill_claim(overrides: dict | None = None) -> Claim:
    kwargs = {
        "claim_type": ClaimType.FINAL_BILL,
        "poa_type": None,
        "net": None,
        "gross": Decimal("100.00"),
        "vat_zero_total": None,
        "inquest_outcomes": (InquestOutcomeCode.NATURAL_CAUSES,),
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
        "last_working_date": LAST_WORKING_DATE,
    }
    if overrides is not None:
        kwargs.update(overrides)
    return Claim(**kwargs)


def _nil_bill_claim(overrides: dict | None = None) -> Claim:
    kwargs = {
        "claim_type": ClaimType.NIL_BILL,
        "poa_type": None,
        "net": None,
        "gross": Decimal("0.00"),
        "vat_zero_total": None,
        "inquest_outcomes": (InquestOutcomeCode.OPEN_CONCLUSION,),
        "has_alternative_funding": False,
        "has_recovery_costs_awarded": True,
        "financial_recovery_previous_pre_certificate_costs": Decimal("100.00"),
        "financial_recovery_cost": Decimal("200.00"),
        "financial_recovery_damages": Decimal("300.00"),
        "financial_recovery_interest": Decimal("50.00"),
        "paying_party": "Test Council",
    }
    if overrides is not None:
        kwargs.update(overrides)
    return Claim(**kwargs)


def _make_domain_claim(gross=Decimal("500.00"), net=Decimal("400.00")):
    return Claim(
        claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
        poa_type=POAType.PROFIT_COST,
        net=net,
        gross=gross,
        vat_zero_total=None,
    )


def _make_application(limit=1000):
    application = MagicMock(spec=Application)
    application.proceeding = MagicMock()
    application.proceeding.substantive_cost_limitation = limit
    application.proceeding.certificate_start_date = None
    return application


def _make_existing_claim(
    net: Decimal | None = None,
    gross: Decimal | None = None,
    vat_zero_total: Decimal | None = None,
    status: ClaimStatus = ClaimStatus.SUBMITTED,
    poa_type: POAType | None = None,
    submission_date: datetime | None = None,
    claim_type: ClaimType = ClaimType.PAYMENT_ON_ACCOUNT,
) -> ExistingClaimSummary:
    return ExistingClaimSummary(
        claim_type=claim_type,
        status=status,
        poa_type=poa_type,
        submission_date=submission_date or datetime.now(UTC),
        net=net,
        gross=gross,
        vat_zero_total=vat_zero_total,
    )


def _make_existing_profit_cost_poa(
    submission_date: datetime,
    status: ClaimStatus = ClaimStatus.SUBMITTED,
) -> ExistingClaimSummary:
    return ExistingClaimSummary(
        claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
        status=status,
        poa_type=POAType.PROFIT_COST,
        submission_date=submission_date,
        net=Decimal("500.00"),
        gross=Decimal("600.00"),
        vat_zero_total=None,
    )


def _make_application_with_certificate(start: date | None, limit=1000000):
    application = MagicMock(spec=Application)
    proceeding = MagicMock()
    proceeding.substantive_cost_limitation = limit
    proceeding.certificate_start_date = start
    application.proceeding = proceeding
    return application


class TestResolvesClaimTotal:
    def test_resolve_claim_total_prefers_gross_when_both_present(self):
        assert resolve_claim_total(Decimal("1320.00"), Decimal("120.00")) == Decimal(
            "1320.00"
        )

    def test_resolve_claim_total_returns_gross_when_no_vat_zero(self):
        assert resolve_claim_total(Decimal("1200.00"), None) == Decimal("1200.00")

    def test_resolve_claim_total_returns_vat_zero_when_gross_is_none(self):
        assert resolve_claim_total(None, Decimal("500.00")) == Decimal("500.00")

    def test_resolve_claim_total_returns_vat_zero_when_gross_is_zero(self):
        assert resolve_claim_total(Decimal("0.00"), Decimal("150.00")) == Decimal(
            "150.00"
        )

    def test_resolve_claim_total_returns_zero_when_gross_and_vat_zero_are_zero(self):
        assert resolve_claim_total(Decimal("0.00"), Decimal("0.00")) == Decimal("0.00")

    def test_resolve_claim_total_returns_zero_gross_when_no_vat_zero(self):
        assert resolve_claim_total(Decimal("0.00"), None) == Decimal("0.00")

    def test_resolve_claim_total_returns_none_when_neither_set(self):
        assert resolve_claim_total(None, None) is None


class TestNormalisesDisbursementTotals:
    @pytest.mark.parametrize(
        "poa_type", [POAType.EXPERT_COST, POAType.NON_EXPERT_DISBURSEMENT]
    )
    @pytest.mark.parametrize(
        ("net", "gross"),
        [
            (None, None),
            (None, Decimal("0.00")),
            (Decimal("0.00"), Decimal("0.00")),
        ],
    )
    def test_disbursement_with_only_vat_zero_stores_gross_as_vat_zero(
        self, poa_type, net, gross
    ):
        claim = _disbursement_claim(net, gross, Decimal("150.00"), poa_type)

        claim.validate_total_claim_cost()

        assert claim.net == Decimal("0.00")
        assert claim.gross == Decimal("150.00")
        assert claim.vat_zero_total == Decimal("150.00")

    def test_disbursement_with_vat_zero_and_gross_keeps_supplied_gross(self):
        claim = _disbursement_claim(None, Decimal("150.00"), Decimal("100.00"))

        claim.validate_total_claim_cost()

        assert claim.net == Decimal("0.00")
        assert claim.gross == Decimal("150.00")
        assert claim.vat_zero_total == Decimal("100.00")

    def test_disbursement_with_net_vat_zero_and_gross_keeps_all_three(self):
        claim = _disbursement_claim(
            Decimal("1000.00"), Decimal("1320.00"), Decimal("120.00")
        )

        claim.validate_total_claim_cost()

        assert claim.net == Decimal("1000.00")
        assert claim.gross == Decimal("1320.00")
        assert claim.vat_zero_total == Decimal("120.00")

    def test_disbursement_with_net_and_gross_defaults_vat_zero_to_zero(self):
        claim = _disbursement_claim(Decimal("1000.00"), Decimal("1200.00"), None)

        claim.validate_total_claim_cost()

        assert claim.gross == Decimal("1200.00")
        assert claim.vat_zero_total == Decimal("0.00")

    def test_disbursement_with_gross_only_defaults_net_and_vat_zero_to_zero(self):
        claim = _disbursement_claim(None, Decimal("500.00"), None)

        claim.validate_total_claim_cost()

        assert claim.net == Decimal("0.00")
        assert claim.gross == Decimal("500.00")
        assert claim.vat_zero_total == Decimal("0.00")

    @pytest.mark.parametrize("vat_zero_total", [None, Decimal("120.00")])
    def test_raises_when_disbursement_net_provided_without_gross(self, vat_zero_total):
        claim = _disbursement_claim(Decimal("1000.00"), None, vat_zero_total)

        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()

        assert (
            exc_info.value.code == ClaimErrorCode.MISSING_GROSS_TOTAL_WHEN_NET_ENTERED
        )

    def test_disbursement_vat_zero_only_claim_counts_vat_zero_towards_limit(self):
        claim = _disbursement_claim(None, None, Decimal("1500.00"))
        claim.validate_total_claim_cost()

        reason = claim.should_auto_reject_for_limit(_make_application(limit=1000))

        assert reason is ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT

    def test_disbursement_vat_zero_only_claim_over_hard_limit_is_not_auto_approved(
        self,
    ):
        claim = _disbursement_claim(None, None, Decimal("50000.01"))
        claim.validate_total_claim_cost()
        application = _make_application(limit=1000000)
        application.status = "ACTIVE"
        application.overall_decision = MeritsDecision.GRANTED

        assert claim.is_eligible_for_auto_approval(application) is False
        assert claim.requires_manual_review(application, []) is True

    def test_disbursement_vat_zero_only_claim_counts_towards_aggregate_limit(self):
        claim = _disbursement_claim(None, None, Decimal("600.00"))
        claim.validate_total_claim_cost()
        existing = [
            _make_existing_claim(
                net=Decimal("0.00"),
                gross=Decimal("0.00"),
                vat_zero_total=Decimal("500.00"),
                status=ClaimStatus.PAY_IN_FULL,
            )
        ]

        assert claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )


class TestValidatesPaymentOnAccountTotals:
    def test_valid_with_net_and_gross(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=1000,
            gross=1200,
            vat_zero_total=None,
        )
        claim.validate_total_claim_cost()

    def test_valid_with_vat_zero_only(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=None,
            gross=None,
            vat_zero_total=500,
        )
        claim.validate_total_claim_cost()

    def test_valid_when_gross_equals_net(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=1000,
            gross=1000,
            vat_zero_total=None,
        )
        claim.validate_total_claim_cost()

    def test_raises_when_vat_zero_and_net_both_provided(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=1000,
            gross=None,
            vat_zero_total=500,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.PROFIT_COST_MIXED_VAT

    def test_raises_when_vat_zero_and_gross_both_provided(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=None,
            gross=1200,
            vat_zero_total=500,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.PROFIT_COST_MIXED_VAT

    def test_raises_when_nothing_provided(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=None,
            gross=None,
            vat_zero_total=None,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.MISSING_TOTAL_CLAIM_COST

    def test_raises_when_net_provided_without_gross(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=1000,
            gross=None,
            vat_zero_total=None,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert (
            exc_info.value.code == ClaimErrorCode.MISSING_GROSS_TOTAL_WHEN_NET_ENTERED
        )

    def test_raises_when_net_higher_than_gross(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=1200,
            gross=1000,
            vat_zero_total=None,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.NET_TOTAL_HIGHER_THAN_GROSS_TOTAL

    def test_raises_when_net_is_negative(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=-1,
            gross=1000,
            vat_zero_total=None,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.NEGATIVE_NET_COST

    def test_raises_when_non_profit_cost_has_no_totals(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.EXPERT_COST,
            net=None,
            gross=None,
            vat_zero_total=None,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()

        assert exc_info.value.code == ClaimErrorCode.MISSING_NON_PROFIT_COST_TOTAL

    def test_raises_when_non_profit_cost_net_higher_than_gross(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.NON_EXPERT_DISBURSEMENT,
            net=Decimal("120.00"),
            gross=Decimal("100.00"),
            vat_zero_total=None,
        )
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()

        assert exc_info.value.code == ClaimErrorCode.NET_TOTAL_HIGHER_THAN_GROSS_TOTAL

    def test_no_validation_when_poa_type_is_none(self):
        claim = Claim(
            claim_type=ClaimType.FINAL_BILL,
            poa_type=None,
            net=None,
            gross=Decimal("100.00"),
            vat_zero_total=None,
            inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
            cost_template_file_id=uuid.uuid4(),
            cost_template_file_name="costs.xlsx",
            has_counsel_been_paid=True,
            has_alternative_funding=False,
            has_recovery_costs_awarded=True,
            financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
            financial_recovery_cost=Decimal("200.00"),
            financial_recovery_damages=Decimal("300.00"),
            financial_recovery_interest=Decimal("50.00"),
            paying_party="Test Council",
            number_of_counsel_instructed=NumberOfCounselInstructed.TWO,
            last_working_date=LAST_WORKING_DATE,
        )
        claim.validate_total_claim_cost()


class TestValidatesPoaTypeForClaimType:
    def test_raises_when_payment_on_account_without_poa_type(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
            )
        assert (
            exc_info.value.code
            == ClaimErrorCode.MISSING_POA_TYPE_FOR_PAYMENT_ON_ACCOUNT
        )

    def test_raises_when_non_payment_on_account_with_poa_type(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.FINAL_BILL,
                poa_type=POAType.PROFIT_COST,
                net=None,
                gross=None,
                vat_zero_total=None,
            )
        assert (
            exc_info.value.code
            == ClaimErrorCode.POA_TYPE_NOT_ALLOWED_FOR_NON_PAYMENT_ON_ACCOUNT
        )


class TestValidatesInquestOutcomes:
    def test_raises_when_final_bill_has_no_inquest_outcomes(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.FINAL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_INQUEST_OUTCOMES

    def test_raises_when_nil_bill_has_no_inquest_outcomes(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.NIL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_INQUEST_OUTCOMES

    def test_raises_when_payment_on_account_has_inquest_outcomes(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                poa_type=POAType.PROFIT_COST,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
            )
        assert exc_info.value.code == ClaimErrorCode.INQUEST_OUTCOMES_NOT_ALLOWED

    def test_valid_nil_bill_with_multiple_inquest_outcomes(self):
        claim = Claim(
            claim_type=ClaimType.NIL_BILL,
            poa_type=None,
            net=None,
            gross=Decimal("0.00"),
            vat_zero_total=None,
            inquest_outcomes=(
                InquestOutcomeCode.NARRATIVE_CONCLUSION,
                InquestOutcomeCode.NATURAL_CAUSES,
            ),
            has_alternative_funding=False,
            has_recovery_costs_awarded=True,
            financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
            financial_recovery_cost=Decimal("200.00"),
            financial_recovery_damages=Decimal("300.00"),
            financial_recovery_interest=Decimal("50.00"),
            paying_party="Test Council",
        )
        claim.validate_total_claim_cost()


class TestValidatesCostTemplateFile:
    def test_raises_when_final_bill_has_no_cost_template_file(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.FINAL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_COST_TEMPLATE_FILE

    def test_raises_when_nil_bill_has_cost_template_file(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.NIL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.OPEN_CONCLUSION,),
                cost_template_file_id=uuid.uuid4(),
                cost_template_file_name="costs.xlsx",
            )
        assert exc_info.value.code == ClaimErrorCode.COST_TEMPLATE_FILE_NOT_ALLOWED

    def test_raises_when_payment_on_account_has_cost_template_file(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                poa_type=POAType.PROFIT_COST,
                net=None,
                gross=None,
                vat_zero_total=None,
                cost_template_file_id=uuid.uuid4(),
                cost_template_file_name="costs.xlsx",
            )
        assert exc_info.value.code == ClaimErrorCode.COST_TEMPLATE_FILE_NOT_ALLOWED

    def test_raises_when_final_bill_has_only_cost_template_file_name(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.FINAL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
                cost_template_file_id=None,
                cost_template_file_name="costs.xlsx",
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_COST_TEMPLATE_FILE


class TestValidatesFinalBillAndCounselDetails:
    def test_raises_when_final_bill_missing_final_bill_details(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.FINAL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
                cost_template_file_id=uuid.uuid4(),
                cost_template_file_name="costs.xlsx",
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_FINAL_BILL_DETAILS

    def test_raises_when_nil_bill_missing_recovery_details(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.NIL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.OPEN_CONCLUSION,),
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_FINAL_BILL_DETAILS

    def test_raises_when_nil_bill_has_counsel_details(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.NIL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.OPEN_CONCLUSION,),
                has_alternative_funding=False,
                has_recovery_costs_awarded=True,
                financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
                financial_recovery_cost=Decimal("200.00"),
                financial_recovery_damages=Decimal("300.00"),
                financial_recovery_interest=Decimal("50.00"),
                paying_party="Test Council",
                has_counsel_been_paid=True,
                number_of_counsel_instructed=NumberOfCounselInstructed.TWO,
            )
        assert exc_info.value.code == ClaimErrorCode.COUNSEL_DETAILS_NOT_ALLOWED

    def test_raises_when_final_bill_missing_counsel_details(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.FINAL_BILL,
                poa_type=None,
                net=None,
                gross=None,
                vat_zero_total=None,
                inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
                cost_template_file_id=uuid.uuid4(),
                cost_template_file_name="costs.xlsx",
                has_alternative_funding=False,
                has_recovery_costs_awarded=True,
                financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
                financial_recovery_cost=Decimal("200.00"),
                financial_recovery_damages=Decimal("300.00"),
                financial_recovery_interest=Decimal("50.00"),
                paying_party="Test Council",
            )
        assert exc_info.value.code == ClaimErrorCode.MISSING_COUNSEL_DETAILS

    def test_raises_when_payment_on_account_has_final_bill_details(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                poa_type=POAType.PROFIT_COST,
                net=None,
                gross=None,
                vat_zero_total=None,
                has_counsel_been_paid=True,
                has_alternative_funding=False,
                has_recovery_costs_awarded=True,
                financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
                financial_recovery_cost=Decimal("200.00"),
                financial_recovery_damages=Decimal("300.00"),
                financial_recovery_interest=Decimal("50.00"),
                paying_party="Test Council",
                number_of_counsel_instructed=NumberOfCounselInstructed.TWO,
            )
        assert exc_info.value.code == ClaimErrorCode.FINAL_BILL_DETAILS_NOT_ALLOWED

    def test_valid_final_bill_with_final_bill_details(self):
        claim = Claim(
            claim_type=ClaimType.FINAL_BILL,
            poa_type=None,
            net=None,
            gross=Decimal("100.00"),
            vat_zero_total=None,
            inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
            cost_template_file_id=uuid.uuid4(),
            cost_template_file_name="costs.xlsx",
            has_counsel_been_paid=True,
            has_alternative_funding=False,
            has_recovery_costs_awarded=True,
            financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
            financial_recovery_cost=Decimal("200.00"),
            financial_recovery_damages=Decimal("300.00"),
            financial_recovery_interest=Decimal("50.00"),
            paying_party="Test Council",
            number_of_counsel_instructed=NumberOfCounselInstructed.TWO,
            last_working_date=LAST_WORKING_DATE,
        )
        claim.validate_total_claim_cost()

    def test_raises_when_final_bill_missing_last_working_date(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            _final_bill_claim({"last_working_date": None})
        assert exc_info.value.code == ClaimErrorCode.MISSING_COUNSEL_DETAILS

    def test_raises_when_nil_bill_has_last_working_date(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            _nil_bill_claim({"last_working_date": LAST_WORKING_DATE})
        assert exc_info.value.code == ClaimErrorCode.COUNSEL_DETAILS_NOT_ALLOWED

    def test_raises_when_payment_on_account_has_last_working_date(self):
        with pytest.raises(ClaimValidationError) as exc_info:
            Claim(
                claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                poa_type=POAType.PROFIT_COST,
                net=Decimal("100.00"),
                gross=Decimal("120.00"),
                vat_zero_total=None,
                last_working_date=LAST_WORKING_DATE,
            )
        assert exc_info.value.code == ClaimErrorCode.COUNSEL_DETAILS_NOT_ALLOWED

    def test_raises_when_last_working_date_is_in_the_future(self):
        tomorrow = datetime.now(UTC).date() + timedelta(days=1)
        with pytest.raises(ClaimValidationError) as exc_info:
            _final_bill_claim({"last_working_date": tomorrow})
        assert exc_info.value.code == ClaimErrorCode.LAST_WORKING_DATE_IN_FUTURE

    def test_valid_when_last_working_date_is_today(self):
        today = datetime.now(UTC).date()
        claim = _final_bill_claim({"last_working_date": today})
        assert claim.last_working_date == today


class TestValidatesFinalAndNilBillTotals:
    def test_raises_when_final_bill_has_net_total(self):
        claim = _final_bill_claim({"net": Decimal("100.00")})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.NET_TOTAL_NOT_ALLOWED_FOR_BILL

    def test_raises_when_nil_bill_has_net_total(self):
        claim = _nil_bill_claim({"net": Decimal("0.00")})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.NET_TOTAL_NOT_ALLOWED_FOR_BILL

    def test_raises_when_final_bill_has_vat_zero_total(self):
        claim = _final_bill_claim({"vat_zero_total": Decimal("100.00")})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.VAT_ZERO_TOTAL_NOT_ALLOWED_FOR_BILL

    def test_raises_when_nil_bill_has_vat_zero_total(self):
        claim = _nil_bill_claim({"vat_zero_total": Decimal("0.00")})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.VAT_ZERO_TOTAL_NOT_ALLOWED_FOR_BILL

    def test_raises_when_final_bill_missing_gross_total(self):
        claim = _final_bill_claim({"gross": None})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.MISSING_GROSS_TOTAL_FOR_BILL

    def test_raises_when_nil_bill_missing_gross_total(self):
        claim = _nil_bill_claim({"gross": None})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.MISSING_GROSS_TOTAL_FOR_BILL

    def test_raises_when_final_bill_gross_is_zero(self):
        claim = _final_bill_claim({"gross": Decimal("0.00")})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.FINAL_BILL_GROSS_MUST_BE_POSITIVE

    def test_raises_when_nil_bill_gross_is_not_zero(self):
        claim = _nil_bill_claim({"gross": Decimal("100.00")})
        with pytest.raises(ClaimValidationError) as exc_info:
            claim.validate_total_claim_cost()
        assert exc_info.value.code == ClaimErrorCode.NIL_BILL_GROSS_MUST_BE_ZERO

    def test_valid_final_bill_with_positive_gross_only(self):
        _final_bill_claim().validate_total_claim_cost()

    def test_valid_nil_bill_with_zero_gross_only(self):
        _nil_bill_claim().validate_total_claim_cost()


class TestExceedsAggregateCostLimit:
    def test_exceeds_aggregate_cost_limit_when_sum_exceeds_limit(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))  # net defaults to 400.00
        existing = [
            _make_existing_claim(
                net=Decimal("700.00"),
                gross=Decimal("800.00"),
                status=ClaimStatus.PAY_IN_FULL,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is True

    def test_exceeds_aggregate_cost_limit_when_sum_within_limit(self):
        claim = _make_domain_claim(gross=Decimal("400.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("500.00"),
                gross=Decimal("500.00"),
                status=ClaimStatus.PAY_IN_FULL,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is False

    def test_exceeds_aggregate_cost_limit_when_limit_is_none(self):
        claim = _make_domain_claim(gross=Decimal("900.00"))
        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = None
        result = claim.exceeds_aggregate_cost_limit(application, [])

        assert result is False

    def test_exceeds_aggregate_cost_limit_when_gross_is_none(self):
        claim = _make_domain_claim(net=None, gross=None)
        result = claim.exceeds_aggregate_cost_limit(_make_application(limit=1000), [])

        assert result is False

    def test_exceeds_aggregate_cost_limit_when_no_existing_claims(self):
        claim = _make_domain_claim(gross=Decimal("900.00"))
        result = claim.exceeds_aggregate_cost_limit(_make_application(limit=1000), [])

        assert result is False

    def test_exceeds_aggregate_cost_limit_excludes_rejected_claims(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("500.00"),
                gross=Decimal("600.00"),
                status=ClaimStatus.REJECTED,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is False

    def test_exceeds_aggregate_cost_limit_excludes_rejected_with_amendment_claims(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("500.00"),
                gross=Decimal("600.00"),
                status=ClaimStatus.REJECTED_WITH_AMENDMENT,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is False

    def test_exceeds_aggregate_cost_limit_when_new_claim_has_only_vat_zero_total_and_sum_exceeds_limit(
        self,
    ):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=None,
            gross=None,
            vat_zero_total=Decimal("600.00"),
        )
        existing = [
            ExistingClaimSummary(
                claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                status=ClaimStatus.PAY_IN_FULL,
                poa_type=None,
                submission_date=datetime.now(UTC),
                net=None,
                gross=None,
                vat_zero_total=Decimal("500.00"),
            )
        ]
        # new vat_zero (600) + approved vat_zero (500) = 1100 > 1000
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is True

    def test_exceeds_aggregate_cost_limit_when_prior_claim_not_yet_approved(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("800.00"),
                gross=Decimal("900.00"),
                status=ClaimStatus.SUBMITTED,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is False

    def test_exceeds_aggregate_cost_limit_when_prior_claim_rejected_for_exceeding(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("1100.00"),
                gross=Decimal("1200.00"),
                status=ClaimStatus.REJECTED,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is False

    def test_exceeds_aggregate_cost_limit_uses_gross_of_approved_claims(self):
        claim = _make_domain_claim(gross=Decimal("300.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("500.00"),
                gross=Decimal("800.00"),
                status=ClaimStatus.PAY_IN_FULL,
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is True

    def test_exceeds_aggregate_cost_limit_when_non_poa_claim_type(self):
        claim = _final_bill_claim({"gross": Decimal("2000.00")})
        existing = [
            _make_existing_claim(
                gross=Decimal("900.00"), status=ClaimStatus.PAY_IN_FULL
            )
        ]
        result = claim.exceeds_aggregate_cost_limit(
            _make_application(limit=1000), existing
        )

        assert result is False


class TestAutoRejectsForMaxPoaCount:
    def test_should_auto_reject_for_max_poa_count_when_4_submitted_accepted_exist_in_window(
        self,
    ):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        existing = [
            _make_existing_profit_cost_poa(reference - timedelta(days=30)),
            _make_existing_profit_cost_poa(reference - timedelta(days=60)),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=90), status=ClaimStatus.ACCEPTED
            ),
            _make_existing_profit_cost_poa(reference - timedelta(days=120)),
        ]
        reason = _make_domain_claim().should_auto_reject_for_max_poa_count(
            existing, reference
        )

        assert reason is ClaimRejectionReason.MAX_POA_CLAIMS_EXCEEDED

    def test_should_not_auto_reject_for_max_poa_count_when_only_3_exist_in_window(self):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        existing = [
            _make_existing_profit_cost_poa(reference - timedelta(days=30)),
            _make_existing_profit_cost_poa(reference - timedelta(days=60)),
            _make_existing_profit_cost_poa(reference - timedelta(days=90)),
        ]
        reason = _make_domain_claim().should_auto_reject_for_max_poa_count(
            existing, reference
        )

        assert reason is None

    def test_should_not_auto_reject_for_max_poa_count_when_4_exist_outside_12_months(
        self,
    ):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        existing = [
            _make_existing_profit_cost_poa(reference - timedelta(days=400)),
            _make_existing_profit_cost_poa(reference - timedelta(days=400)),
            _make_existing_profit_cost_poa(reference - timedelta(days=400)),
            _make_existing_profit_cost_poa(reference - timedelta(days=400)),
        ]
        reason = _make_domain_claim().should_auto_reject_for_max_poa_count(
            existing, reference
        )

        assert reason is None

    def test_should_not_auto_reject_for_max_poa_count_when_4_exist_but_rejected(self):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        existing = [
            _make_existing_profit_cost_poa(
                reference - timedelta(days=30), status=ClaimStatus.REJECTED
            ),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=60), status=ClaimStatus.REJECTED
            ),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=90),
                status=ClaimStatus.REJECTED_WITH_AMENDMENT,
            ),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=120), status=ClaimStatus.REJECTED
            ),
        ]
        reason = _make_domain_claim().should_auto_reject_for_max_poa_count(
            existing, reference
        )

        assert reason is None

    def test_should_not_auto_reject_for_max_poa_count_when_4_exist_but_one_rejected(
        self,
    ):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        existing = [
            _make_existing_profit_cost_poa(
                reference - timedelta(days=30), status=ClaimStatus.SUBMITTED
            ),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=60), status=ClaimStatus.ACCEPTED
            ),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=90), status=ClaimStatus.SUBMITTED
            ),
            _make_existing_profit_cost_poa(
                reference - timedelta(days=120), status=ClaimStatus.REJECTED
            ),
        ]
        reason = _make_domain_claim().should_auto_reject_for_max_poa_count(
            existing, reference
        )

        assert reason is None

    def test_should_not_auto_reject_for_max_poa_count_when_claim_is_not_profit_cost(
        self,
    ):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.EXPERT_COST,
            net=Decimal("500.00"),
            gross=Decimal("500.00"),
            vat_zero_total=None,
        )
        existing = [
            _make_existing_profit_cost_poa(reference - timedelta(days=30)),
            _make_existing_profit_cost_poa(reference - timedelta(days=60)),
            _make_existing_profit_cost_poa(reference - timedelta(days=90)),
            _make_existing_profit_cost_poa(reference - timedelta(days=120)),
        ]
        reason = claim.should_auto_reject_for_max_poa_count(existing, reference)

        assert reason is None

    def test_should_not_auto_reject_for_max_poa_count_with_no_existing_claims(self):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        reason = _make_domain_claim().should_auto_reject_for_max_poa_count(
            [], reference
        )

        assert reason is None

    def test_should_auto_reject_returns_all_applicable_reasons_when_multiple_conditions_triggered(
        self,
    ):
        reference = datetime(2026, 7, 20, tzinfo=UTC)
        claim = _make_domain_claim(
            net=Decimal("1100.00"), gross=Decimal("1200.00")
        )  # triggers cost limit checks
        existing = [
            _make_existing_profit_cost_poa(reference - timedelta(days=30)),
            _make_existing_profit_cost_poa(reference - timedelta(days=60)),
            _make_existing_profit_cost_poa(reference - timedelta(days=90)),
            _make_existing_profit_cost_poa(reference - timedelta(days=120)),
        ]
        rejection = claim.should_auto_reject(
            _make_application(limit=1000), existing, reference
        )

        assert rejection.is_rejected is True
        assert ClaimRejectionReason.MAX_POA_CLAIMS_EXCEEDED in rejection.reasons
        assert (
            ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT
            in rejection.reasons
        )


class TestAutoRejectsEarlyProfitCostPoa:
    def test_should_auto_reject_early_profit_cost_poa_claim_made_during_3_month_certificate_probationary_period(
        self,
    ):
        claim = _make_domain_claim(gross=Decimal("500.00"))
        application = _make_application_with_certificate(date(2026, 5, 1))
        reference = datetime(2026, 7, 15, tzinfo=UTC)  # < 3 calendar months

        reason = claim.should_auto_reject_for_early_profit_cost_poa(
            application, reference
        )

        assert reason is ClaimRejectionReason.PROFIT_COST_POA_CLAIM_SUBMITTED_TOO_EARLY

    def test_should_not_auto_reject_early_profit_cost_poa_on_exact_3_month_boundary(
        self,
    ):
        claim = _make_domain_claim(gross=Decimal("500.00"))
        application = _make_application_with_certificate(date(2026, 5, 1))
        reference = datetime(2026, 8, 1, tzinfo=UTC)  # exactly 3 calendar months

        reason = claim.should_auto_reject_for_early_profit_cost_poa(
            application, reference
        )

        assert reason is None

    def test_should_not_auto_reject_early_profit_cost_poa_when_after_3_months(self):
        claim = _make_domain_claim(gross=Decimal("500.00"))
        application = _make_application_with_certificate(date(2026, 5, 1))
        reference = datetime(2026, 9, 1, tzinfo=UTC)

        reason = claim.should_auto_reject_for_early_profit_cost_poa(
            application, reference
        )

        assert reason is None

    def test_should_not_auto_reject_early_profit_cost_poa_when_not_profit_cost(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.EXPERT_COST,
            net=None,
            gross=None,
            vat_zero_total=Decimal("500.00"),
        )
        application = _make_application_with_certificate(date(2026, 5, 1))
        reference = datetime(2026, 5, 15, tzinfo=UTC)

        reason = claim.should_auto_reject_for_early_profit_cost_poa(
            application, reference
        )

        assert reason is None

    def test_should_auto_reject_aggregates_early_profit_cost_poa_reason(self):
        claim = _make_domain_claim(gross=Decimal("500.00"))
        application = _make_application_with_certificate(
            date(2026, 5, 1), limit=1000000
        )
        reference = datetime(2026, 5, 15, tzinfo=UTC)

        rejection = claim.should_auto_reject(application, [], reference)

        assert rejection.is_rejected is True
        assert (
            ClaimRejectionReason.PROFIT_COST_POA_CLAIM_SUBMITTED_TOO_EARLY
            in rejection.reasons
        )


class TestAutoRejectsForCostLimit:
    def test_should_auto_reject_for_limit_when_total_exceeds_limit(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("1100.00"),
            gross=Decimal("1200.00"),
            vat_zero_total=None,
        )
        claim.validate_total_claim_cost()

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        reason = claim.should_auto_reject_for_limit(application)

        assert reason is ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT

    def test_should_not_auto_reject_for_limit_when_total_not_exceeding_limit(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("800.00"),
            gross=Decimal("900.00"),
            vat_zero_total=None,
        )
        claim.validate_total_claim_cost()

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        reason = claim.should_auto_reject_for_limit(application)

        assert reason is None

    def test_should_auto_reject_for_limit_uses_gross_not_net(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("800.00"),
            gross=Decimal("1200.00"),
            vat_zero_total=None,
        )
        claim.validate_total_claim_cost()

        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        reason = claim.should_auto_reject_for_limit(application)

        assert reason is ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT

    def test_should_auto_reject_for_limit_when_vat_zero_total_exceeds_limit(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=None,
            gross=None,
            vat_zero_total=Decimal("1500.00"),
        )
        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        reason = claim.should_auto_reject_for_limit(application)

        assert reason is ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT

    def test_should_not_auto_reject_for_limit_when_vat_zero_total_within_limit(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=None,
            gross=None,
            vat_zero_total=Decimal("500.00"),
        )
        application = MagicMock(spec=Application)
        application.proceeding = MagicMock()
        application.proceeding.substantive_cost_limitation = 1000
        reason = claim.should_auto_reject_for_limit(application)

        assert reason is None

    def test_should_auto_reject_returns_per_claim_rejection_when_single_claim_exceeds_limit(
        self,
    ):
        claim = _make_domain_claim(net=Decimal("1100.00"), gross=Decimal("1200.00"))
        rejection = claim.should_auto_reject(_make_application(limit=1000), [])

        assert rejection.is_rejected is True
        assert (
            ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT
            in rejection.reasons
        )

    def test_should_auto_reject_does_not_reject_when_only_aggregate_exceeds_limit(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))  # net defaults to 400.00
        existing = [
            _make_existing_claim(
                net=Decimal("700.00"),
                gross=Decimal("800.00"),
                status=ClaimStatus.PAY_IN_FULL,
            )
        ]
        application = _make_application(limit=1000)
        rejection = claim.should_auto_reject(application, existing)

        assert rejection.is_rejected is False
        assert claim.requires_manual_review(application, existing) is True

    def test_should_auto_reject_returns_no_rejection_when_neither_check_fails(self):
        claim = _make_domain_claim(gross=Decimal("400.00"))
        existing = [
            _make_existing_claim(net=Decimal("500.00"), gross=Decimal("600.00"))
        ]
        rejection = claim.should_auto_reject(_make_application(limit=1000), existing)

        assert rejection.is_rejected is False
        assert rejection.reasons == []

    def test_should_not_auto_reject_for_limit_when_non_poa_claim_type(self):
        claim = _final_bill_claim({"gross": Decimal("2000.00")})
        reason = claim.should_auto_reject_for_limit(_make_application(limit=1000))

        assert reason is None

    def test_should_auto_reject_for_limit_takes_precedence_over_hard_poa_limit(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("60000.00"),
            gross=Decimal("60000.00"),
            vat_zero_total=None,
        )
        reason = claim.should_auto_reject_for_limit(_make_application(limit=10000))

        assert reason == ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT

    def test_should_auto_reject_for_limit_when_gross_over_hard_limit_but_net_under(
        self,
    ):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("45000.00"),
            gross=Decimal("55000.00"),
            vat_zero_total=None,
        )
        application = _make_application(limit=10000)

        reason = claim.should_auto_reject_for_limit(application)

        assert reason == ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT

    def test_should_auto_reject_takes_precedence_when_single_claim_also_over_hard_limit(
        self,
    ):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("60000.00"),
            gross=Decimal("60000.00"),
            vat_zero_total=None,
        )
        application = _make_application(limit=10000)

        rejection = claim.should_auto_reject(application, [])

        assert rejection.is_rejected is True
        assert (
            ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT
            in rejection.reasons
        )
        assert claim.requires_manual_review(application, []) is True


class TestRequiresManualReview:
    def test_requires_manual_review_when_over_hard_poa_limit(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("60000.00"),
            gross=Decimal("60000.00"),
            vat_zero_total=None,
        )

        assert claim.requires_manual_review(_make_application(limit=10000), []) is True

    def test_requires_manual_review_when_aggregate_exceeds_limit(self):
        claim = _make_domain_claim(gross=Decimal("600.00"))
        existing = [
            _make_existing_claim(
                net=Decimal("700.00"),
                gross=Decimal("800.00"),
                status=ClaimStatus.PAY_IN_FULL,
            )
        ]

        assert (
            claim.requires_manual_review(_make_application(limit=1000), existing)
            is True
        )

    def test_requires_manual_review_false_when_within_limits(self):
        claim = _make_domain_claim(gross=Decimal("400.00"))
        existing = [
            _make_existing_claim(net=Decimal("500.00"), gross=Decimal("500.00"))
        ]

        assert (
            claim.requires_manual_review(_make_application(limit=1000), existing)
            is False
        )

    def test_requires_manual_review_false_for_non_poa_claim_type(self):
        claim = _final_bill_claim({"gross": Decimal("60000.00")})

        assert claim.requires_manual_review(_make_application(limit=1000), []) is False


class TestAutoApprovalEligibility:
    def test_is_eligible_for_auto_approval_when_payment_on_account_total_is_50000(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("50000.00"),
            gross=Decimal("50000.00"),
            vat_zero_total=None,
        )
        application = _make_application_with_certificate(start=None)
        application.status = "LIVE"
        application.overall_decision = MeritsDecision.GRANTED

        assert claim.is_eligible_for_auto_approval(application) is True

    def test_is_not_eligible_for_auto_approval_when_total_exceeds_50000(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("50000.01"),
            gross=Decimal("50000.01"),
            vat_zero_total=None,
        )
        application = _make_application_with_certificate(start=None)
        application.status = "LIVE"
        application.overall_decision = MeritsDecision.GRANTED

        assert claim.is_eligible_for_auto_approval(application) is False

    def test_is_not_eligible_for_auto_approval_when_gross_exceeds_50000_even_if_net_under(
        self,
    ):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("45000.00"),
            gross=Decimal("55000.00"),
            vat_zero_total=None,
        )
        application = _make_application_with_certificate(start=None)
        application.status = "LIVE"
        application.overall_decision = MeritsDecision.GRANTED

        assert claim.is_eligible_for_auto_approval(application) is False

    def test_is_not_eligible_for_auto_approval_when_application_status_withdrawn(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("50000.00"),
            gross=Decimal("50000.00"),
            vat_zero_total=None,
        )
        application = _make_application_with_certificate(start=None)
        application.status = "WITHDRAWN"
        application.overall_decision = MeritsDecision.GRANTED

        assert claim.is_eligible_for_auto_approval(application) is False

    def test_is_not_eligible_for_auto_approval_when_merits_decision_pending(self):
        claim = Claim(
            claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
            poa_type=POAType.PROFIT_COST,
            net=Decimal("50000.00"),
            gross=Decimal("50000.00"),
            vat_zero_total=None,
        )
        application = _make_application_with_certificate(start=None)
        application.status = "LIVE"
        application.overall_decision = MeritsDecision.SUBMITTED

        assert claim.is_eligible_for_auto_approval(application) is False

    def test_is_not_eligible_for_auto_approval_when_claim_is_not_payment_on_account(
        self,
    ):
        claim = Claim(
            claim_type=ClaimType.FINAL_BILL,
            poa_type=None,
            net=Decimal("50000.00"),
            gross=Decimal("50000.00"),
            vat_zero_total=None,
            inquest_outcomes=(InquestOutcomeCode.NATURAL_CAUSES,),
            cost_template_file_id=uuid.uuid4(),
            cost_template_file_name="costs.xlsx",
            has_counsel_been_paid=True,
            has_alternative_funding=False,
            has_recovery_costs_awarded=True,
            financial_recovery_previous_pre_certificate_costs=Decimal("100.00"),
            financial_recovery_cost=Decimal("200.00"),
            financial_recovery_damages=Decimal("300.00"),
            financial_recovery_interest=Decimal("50.00"),
            paying_party="Test Council",
            number_of_counsel_instructed=NumberOfCounselInstructed.TWO,
            last_working_date=LAST_WORKING_DATE,
        )
        application = _make_application_with_certificate(start=None)
        application.status = "LIVE"
        application.overall_decision = MeritsDecision.GRANTED

        assert claim.is_eligible_for_auto_approval(application) is False


class TestValidatesNoActiveFinalBill:
    @pytest.mark.parametrize(
        "new_claim",
        [
            pytest.param(_make_domain_claim(), id="new_claim_is_poa"),
            pytest.param(_final_bill_claim(), id="new_claim_is_final_bill"),
            pytest.param(_nil_bill_claim(), id="new_claim_is_nil_bill"),
        ],
    )
    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "blocking_status", [ClaimStatus.SUBMITTED, ClaimStatus.PAY_IN_FULL]
    )
    def test_validate_no_active_final_bill_raises_when_active_final_bill_exists(
        self, new_claim, blocking_claim_type, blocking_status
    ):
        existing = [
            _make_existing_claim(claim_type=blocking_claim_type, status=blocking_status)
        ]

        with pytest.raises(ClaimValidationError) as exc_info:
            new_claim.validate_no_active_final_bill(existing)

        assert exc_info.value.code == ClaimErrorCode.ACTIVE_FINAL_BILL_EXISTS

    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "non_blocking_status",
        [ClaimStatus.REJECTED, ClaimStatus.REJECTED_WITH_AMENDMENT],
    )
    def test_validate_no_active_final_bill_does_not_raise_when_final_bill_rejected(
        self, blocking_claim_type, non_blocking_status
    ):
        existing = [
            _make_existing_claim(
                claim_type=blocking_claim_type, status=non_blocking_status
            )
        ]

        _make_domain_claim().validate_no_active_final_bill(existing)

    def test_validate_no_active_final_bill_does_not_raise_when_existing_claims_are_only_poa(
        self,
    ):
        existing = [
            _make_existing_claim(status=ClaimStatus.SUBMITTED),
            _make_existing_claim(status=ClaimStatus.PAY_IN_FULL),
        ]

        _make_domain_claim().validate_no_active_final_bill(existing)

    def test_validate_no_active_final_bill_does_not_raise_when_no_existing_claims(self):
        _make_domain_claim().validate_no_active_final_bill([])
