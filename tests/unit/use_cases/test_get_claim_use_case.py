import uuid
from datetime import date
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from app.domain.caller import CaseworkerCaller, ProviderCaller
from app.domain.claim_evidence import ClaimEvidence as DomainClaimEvidence
from app.domain.constants.claims import SUBSTANTIVE_CERTIFICATE_AMOUNT
from app.models.application.enums import MeritsDecision
from app.models.application.index import Application
from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimType,
    ReasonCode,
)
from app.models.claim.index import (
    ClaimCostTemplate,
    ClaimDecision,
    ClaimDecisionAmount,
    DecisionReason,
)
from app.ports.application_lookup_port import ApplicationLookupPort
from app.ports.claim.get_claim_by_id_port import GetClaimByIdPort
from app.ports.claim.get_claim_decision_amount_port import (
    GetClaimDecisionAmountPort,
)
from app.ports.claim.get_claim_decision_port import GetClaimDecisionPort
from app.ports.claim.get_claim_evidence_port import GetClaimEvidencePort
from app.use_cases.exceptions import ApplicationNotFoundError, ClaimNotFoundError
from app.use_cases.get_claim import GetClaimUseCase
from tests.unit.factories import (
    create_base_application,
    create_base_application_proceeding,
    create_base_claim,
    create_base_poa_claim,
    create_base_proceeding,
    create_base_provider,
)

PROVIDER = ProviderCaller(office_codes=frozenset({"0U651L"}))


def _application(
    application_id: int = 1,
    substantive_cost_limitation: int = 10000,
    office_id: str = "0U651L",
) -> Application:
    return create_base_application(
        application_id=application_id,
        provider=create_base_provider(office_id=office_id),
        proceeding=create_base_application_proceeding(
            merits_decision=MeritsDecision.GRANTED,
            proceeding=create_base_proceeding(
                substantive_cost_limitation=substantive_cost_limitation
            ),
        ),
    )


def _build_use_case(
    claim=None,
    application=None,
    decision=None,
    claim_evidence=None,
    decision_amount=None,
):
    claim_port = MagicMock(spec=GetClaimByIdPort)
    claim_port.get_claim_by_reference.return_value = claim

    decision_port = MagicMock(spec=GetClaimDecisionPort)
    decision_port.get_claim_decision_by_claim_id.return_value = decision

    lookup_port = MagicMock(spec=ApplicationLookupPort)
    lookup_port.get_application_by_laa_reference.return_value = application

    evidence_port = MagicMock(spec=GetClaimEvidencePort)
    evidence_port.get_claim_evidence_by_id.return_value = claim_evidence

    decision_amount_port = MagicMock(spec=GetClaimDecisionAmountPort)
    decision_amount_port.get_claim_decision_amount_by_decision_id.return_value = (
        decision_amount
    )

    return GetClaimUseCase(
        get_claim_by_id_port=claim_port,
        get_claim_evidence_port=evidence_port,
        get_claim_decision_amount_port=decision_amount_port,
        get_claim_decision_port=decision_port,
        application_lookup_port=lookup_port,
    )


class TestGetClaimBaseProperties:
    def test_returns_response_for_valid_application_and_claim(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(), application=_application()
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_reference == "INQC-0000-0001"
        assert result.claim_type_id == ClaimType.PAYMENT_ON_ACCOUNT
        assert result.total_profit_cost_net == Decimal("1000.00")

    def test_maps_substantive_cost_limitation_from_application(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(),
            application=_application(substantive_cost_limitation=25000),
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.substantive_cost_limitation == 25000

    def test_returns_stored_total_funds_remaining_from_claim(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(
                total_funds_remaining_after_claim=Decimal("8800.00")
            ),
            application=_application(),
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.total_funds_remaining_after_claim == Decimal("8800.00")

    def test_total_funds_remaining_defaults_to_certificate_amount_when_not_set(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(),
            application=_application(),
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.total_funds_remaining_after_claim == Decimal(
            SUBSTANTIVE_CERTIFICATE_AMOUNT
        )

    def test_returns_last_working_date_when_returning_final_bill_claim(self):
        use_case = _build_use_case(
            claim=create_base_claim(
                claim_id=1,
                application_id=1,
                claim_reference="INQC-0000-0001",
                last_working_date=date(2024, 6, 1),
            ),
            application=_application(),
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.last_working_date == date(2024, 6, 1)

    def test_returns_none_for_last_working_date_when_last_working_date_is_unset(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(
                claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
            ),
            application=_application(),
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.last_working_date is None


class TestGetClaimDecision:
    def test_includes_claim_decision_when_present(self):
        decision = ClaimDecision(
            claim_decision_id=7,
            claim_id=1,
            decision=ClaimDecisionStatus.REJECT,
            decision_reasons=[
                DecisionReason(
                    decision_reason_id=1,
                    claim_decision_id=7,
                    reason_code=ReasonCode.MAX_POA_CLAIMS_EXCEEDED,
                    justification="Too many",
                )
            ],
        )
        use_case = _build_use_case(
            claim=create_base_poa_claim(), application=_application(), decision=decision
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_decision is not None
        assert result.claim_decision.claim_decision_id == 7
        assert result.claim_decision.decision == ClaimDecisionStatus.REJECT
        assert result.claim_decision.decision_reasons[0].reason_code == (
            ReasonCode.MAX_POA_CLAIMS_EXCEEDED
        )
        assert result.claim_decision.decision_reasons[0].justification == "Too many"

    def test_includes_decision_amount_when_the_decision_has_one(self):
        decision = ClaimDecision(
            claim_decision_id=7, claim_id=1, decision=ClaimDecisionStatus.PAY_IN_FULL
        )
        amount = ClaimDecisionAmount(
            claim_decision_id=7,
            profit_cost_net=Decimal("1000.00"),
            profit_cost_gross=Decimal("1200.00"),
            disbursement_net=Decimal("100.00"),
            disbursement_gross=Decimal("120.00"),
        )
        use_case = _build_use_case(
            claim=create_base_poa_claim(),
            application=_application(),
            decision=decision,
            decision_amount=amount,
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_decision.decision_amount is not None
        assert result.claim_decision.decision_amount.profit_cost_net == Decimal(
            "1000.00"
        )
        assert result.claim_decision.decision_amount.profit_cost_gross == Decimal(
            "1200.00"
        )
        assert result.claim_decision.decision_amount.disbursement_net == Decimal(
            "100.00"
        )
        assert result.claim_decision.decision_amount.disbursement_gross == Decimal(
            "120.00"
        )

    def test_decision_amount_is_none_when_the_decision_has_none(self):
        decision = ClaimDecision(
            claim_decision_id=7, claim_id=1, decision=ClaimDecisionStatus.REJECT
        )
        use_case = _build_use_case(
            claim=create_base_poa_claim(), application=_application(), decision=decision
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_decision is not None
        assert result.claim_decision.decision_amount is None

    def test_does_not_look_up_a_decision_amount_when_there_is_no_decision(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(), application=_application()
        )

        use_case.execute("1", "INQC-0000-0001", PROVIDER)

        use_case.get_claim_decision_amount_port.get_claim_decision_amount_by_decision_id.assert_not_called()

    def test_claim_decision_is_none_when_absent(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(), application=_application(), decision=None
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_decision is None


class TestGetClaimCostTemplate:
    def test_cost_template_file_is_populated_when_present(self):
        file_id = uuid.uuid4()
        claim = create_base_poa_claim()
        claim.claim_cost_template = ClaimCostTemplate(
            claim_id=claim.claim_id,
            claim_cost_template_file_id=file_id,
            claim_cost_template_file_name="final_bill_costs.xlsx",
        )
        use_case = _build_use_case(claim=claim, application=_application())

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_cost_template_file is not None
        assert result.claim_cost_template_file.claim_cost_template_file_id == file_id
        assert (
            result.claim_cost_template_file.claim_cost_template_file_name
            == "final_bill_costs.xlsx"
        )

    def test_cost_template_file_includes_file_size_from_stored_evidence(self):
        file_id = uuid.uuid4()
        claim = create_base_poa_claim()
        claim.claim_cost_template = ClaimCostTemplate(
            claim_id=1,
            claim_cost_template_file_id=file_id,
            claim_cost_template_file_name="final_bill_costs.xlsx",
        )
        use_case = _build_use_case(
            claim=claim,
            application=_application(),
            claim_evidence=DomainClaimEvidence(
                sds_file_name="template_abc123.xlsx",
                file_name="final_bill_costs.xlsx",
                office_id="0U651L",
                file_size=20480,
            ),
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_cost_template_file.file_size == 20480

    def test_cost_template_file_size_is_none_when_evidence_not_found(self):
        claim = create_base_poa_claim()
        claim.claim_cost_template = ClaimCostTemplate(
            claim_id=1,
            claim_cost_template_file_id=uuid.uuid4(),
            claim_cost_template_file_name="final_bill_costs.xlsx",
        )
        use_case = _build_use_case(claim=claim, application=_application())

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_cost_template_file.file_size is None

    def test_cost_template_file_is_none_when_absent(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(), application=_application()
        )

        result = use_case.execute("1", "INQC-0000-0001", PROVIDER)

        assert result.claim_cost_template_file is None


class TestGetClaimNotFound:
    def test_raises_application_not_found_when_application_missing(self):
        use_case = _build_use_case(claim=create_base_poa_claim(), application=None)

        with pytest.raises(ApplicationNotFoundError):
            use_case.execute("999999", "INQC-0000-0001", PROVIDER)

    def test_raises_claim_not_found_when_claim_missing(self):
        use_case = _build_use_case(claim=None, application=_application())

        with pytest.raises(ClaimNotFoundError):
            use_case.execute("1", "INQC-9999-9999", PROVIDER)

    def test_raises_claim_not_found_when_claim_belongs_to_another_application(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(claim_id=1, application_id=1),
            application=_application(application_id=2),
        )

        with pytest.raises(ClaimNotFoundError):
            use_case.execute("2", "INQC-0000-0001", PROVIDER)


class TestGetClaimOfficeIdCheck:
    def test_raises_application_not_found_when_application_office_id_not_in_providers_office_codes(
        self,
    ):
        use_case = _build_use_case(
            claim=create_base_poa_claim(),
            application=_application(office_id="not-providers-office"),
        )

        with pytest.raises(ApplicationNotFoundError):
            use_case.execute("1", "INQC-0000-0001", PROVIDER)

        use_case.get_claim_by_id_port.get_claim_by_reference.assert_not_called()

    def test_returns_claim_for_any_office_for_caseworker(self):
        use_case = _build_use_case(
            claim=create_base_poa_claim(),
            application=_application(office_id="any-office"),
        )

        result = use_case.execute("1", "INQC-0000-0001", CaseworkerCaller())

        assert result.claim_reference == "INQC-0000-0001"
