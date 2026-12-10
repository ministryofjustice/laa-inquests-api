import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlmodel import select

from app import api
from app.auth.rbac import Permission, Role, get_current_user_permissions
from app.models.application.enums import MeritsDecision
from app.models.application.index import Application
from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimStatus,
    ClaimType,
    NumberOfCounselInstructed,
    POAType,
)
from app.models.claim.index import (
    Claim,
    ClaimCostTemplate,
    ClaimDecision,
    ClaimDecisionAmount,
    ClaimEvidence,
    ClaimInquestOutcome,
    DecisionReason,
)
from app.models.history.enums import ActorType, HistoryEventReference
from app.models.history.index import HistoryEvent
from app.models.notifications.enums import NotificationType
from tests.factories import (
    create_application,
    create_claim,
    create_claim_decision,
    create_claim_evidence,
)
from tests.helpers.application_lookup import get_application_id
from tests.helpers.claim_payloads import (
    make_final_bill_claim_body,
    make_nil_bill_claim_body,
    make_poa_claim_request_body,
)


def _seed_approved_claim(
    session,
    laa_reference: int,
    decision: ClaimDecisionStatus,
    gross: Decimal | None = None,
    vat_zero: Decimal | None = None,
) -> Claim:
    claim = create_claim(
        session,
        application_id=get_application_id(session, laa_reference),
        status_id=ClaimStatus.PAY_IN_FULL,
        claim_type_id=ClaimType.PAYMENT_ON_ACCOUNT,
        total_profit_cost_net=None,
        total_profit_cost_gross=gross,
        total_profit_cost_vat_zero=vat_zero,
        total_funds_remaining_after_claim=Decimal(0),
    )
    create_claim_decision(session, claim_id=claim.claim_id, decision=decision)
    return claim


def _seed_claim_with_type_and_status(
    session,
    laa_reference: str,
    claim_type: ClaimType,
    status: ClaimStatus,
) -> Claim:
    return create_claim(
        session,
        application_id=get_application_id(session, laa_reference),
        status_id=status,
        claim_type_id=claim_type,
        total_profit_cost_net=None,
        total_profit_cost_gross=Decimal("100.00"),
        total_profit_cost_vat_zero=None,
        total_funds_remaining_after_claim=Decimal(0),
    )


class TestCreateClaimBaseBehaviour:
    def test_404_create_claim_when_application_belongs_to_another_firm(
        self, session, client
    ):
        other_application = create_application(
            session,
            provider_overrides={
                "firm_code": "ZZ999Z",
                "office_id": "002",
                "email_address": "other@example.com",
            },
        )

        response = client.post(
            f"/applications/{other_application.laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 404
        assert response.json()["detail"] == "Application not found"

    def test_201_create_claim_response_contains_only_claim_id_when_not_rejected(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert re.match(r"^INQC-[A-Z0-9]{4}-[A-Z0-9]{4}$", claim["claimReference"])
        assert set(claim.keys()) == {"claimReference"}

    def test_201_create_claim_sends_submission_confirmation_email_to_provider(
        self, session, client, mock_gov_notify
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        mock_gov_notify.send_claim_submit_confirmation_email.assert_called_once()

        call_kwargs = (
            mock_gov_notify.send_claim_submit_confirmation_email.call_args.kwargs
        )
        claim = call_kwargs["claim"]
        application = call_kwargs["application"]
        recipient_email = call_kwargs["recipient_email"]
        assert claim.application_id == application.application_id
        assert application.laa_reference == laa_reference
        assert recipient_email == application.provider.email_address

    def test_201_create_claim_creates_submission_confirmation_comms_history_event(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201

        history_event = session.exec(
            select(HistoryEvent).where(
                (HistoryEvent.application_id == application.application_id)
                & (
                    HistoryEvent.event_reference
                    == HistoryEventReference.CLAIM_SUBMISSION_CONFIRMATION
                )
            )
        ).one()

        assert (
            history_event.event_reference
            == HistoryEventReference.CLAIM_SUBMISSION_CONFIRMATION
        )
        assert history_event.actor == ActorType.SYSTEM
        assert history_event.actor_type == ActorType.SYSTEM
        assert history_event.event_data == {
            "recipient": application.provider.email_address,
            "channel": NotificationType.EMAIL,
        }
        assert history_event.application_id == application.application_id

    def test_201_create_claim_creates_claim_submitted_history_event(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        request_body = make_poa_claim_request_body()

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=request_body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201

        history_event = session.exec(
            select(HistoryEvent).where(
                (HistoryEvent.application_id == application.application_id)
                & (
                    HistoryEvent.event_reference
                    == HistoryEventReference.CLAIM_SUBMITTED
                )
            )
        ).one()

        assert history_event.event_reference == HistoryEventReference.CLAIM_SUBMITTED
        assert history_event.actor == request_body["claimantId"]
        assert history_event.actor_type == ActorType.PROVIDER
        stored_claim = session.exec(
            select(Claim).where(Claim.application_id == application.application_id)
        ).one()
        assert history_event.event_data == {
            "claim_type": request_body["claimType"],
            "claim_reference": stored_claim.claim_reference,
        }
        assert history_event.application_id == application.application_id


class TestCreateClaimFundsAndPersistence:
    def test_201_create_claim_auto_approves_payment_on_account_when_eligible(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim is not None
        assert stored_claim.status_id == "PAY_IN_FULL"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "PAY_IN_FULL"

    def test_201_create_claim_auto_approval_persists_profit_cost_decision_amount(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"poaTypeId": "PROFIT_COST", "totalProfitCostNet": 1000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == claim_id)
        ).one()
        decision_amount = session.exec(
            select(ClaimDecisionAmount).where(
                ClaimDecisionAmount.claim_decision_id == decision.claim_decision_id
            )
        ).one()

        assert decision_amount.profit_cost_net == Decimal("1000.00")
        assert decision_amount.profit_cost_gross == Decimal("1200.00")
        assert decision_amount.profit_cost_vat_zero is None
        assert decision_amount.disbursement_net is None
        assert decision_amount.disbursement_gross is None
        assert decision_amount.disbursement_vat_zero is None

    def test_201_create_claim_auto_approval_persists_disbursement_decision_amount(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": POAType.EXPERT_COST.value,
                    "totalProfitCostNet": 1000,
                    "totalProfitCostGross": 1200,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored_claim = session.get(Claim, claim_id)
        assert stored_claim.status_id == ClaimStatus.PAY_IN_FULL

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == claim_id)
        ).one()
        decision_amount = session.exec(
            select(ClaimDecisionAmount).where(
                ClaimDecisionAmount.claim_decision_id == decision.claim_decision_id
            )
        ).one()

        assert decision_amount.disbursement_net == Decimal("1000.00")
        assert decision_amount.disbursement_gross == Decimal("1200.00")
        assert decision_amount.disbursement_vat_zero == Decimal("0.00")
        assert decision_amount.profit_cost_net is None
        assert decision_amount.profit_cost_gross is None
        assert decision_amount.profit_cost_vat_zero is None

    def test_201_create_claim_stores_provisional_total_funds_remaining_for_approved_claim(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored_claim = session.get(Claim, claim_id)
        assert stored_claim.status_id == "PAY_IN_FULL"
        assert stored_claim.total_funds_remaining_after_claim == Decimal("8800.00")

    def test_201_create_claim_deducts_new_claim_amount_from_total_funds_available_when_not_approved(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "claimantId": "claimant@provider.com",
                    "totalProfitCostNet": None,
                    "inquestOutcomes": ["NATURAL_CAUSES"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                    "hasCounselBeenPaid": True,
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                    "numberOfCounselInstructed": "2",
                    "lastWorkingDate": "2024-06-01",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored_claim = session.get(Claim, claim_id)
        assert stored_claim.status_id != "PAY_IN_FULL"
        # 10000 limit - 1200 new claim requested gross = 8800
        assert stored_claim.total_funds_remaining_after_claim == Decimal("8800.00")

    def test_201_create_claim_deducts_cumulative_approved_and_new_claim_amount(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference
        _seed_approved_claim(
            session,
            laa_reference,
            ClaimDecisionStatus.GRANT,
            gross=Decimal("2000.00"),
        )
        _seed_approved_claim(
            session,
            laa_reference,
            ClaimDecisionStatus.PAY_IN_FULL,
            vat_zero=Decimal("1500.00"),
        )

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 800, "totalProfitCostGross": 1000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]

        # 10000 limit - (2000 + 1500 approved) - 1000 new claim requested = 5500
        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim_reference)
        ).one()
        assert stored_claim.total_funds_remaining_after_claim == Decimal("5500.00")

        get_response = client.get(
            f"/applications/{laa_reference}/claims/{claim_reference}",
            headers={"Authorization": f"Bearer {Role.CLAIMS_CASEWORKER.value}"},
        )
        assert get_response.status_code == 200
        assert get_response.json()["totalFundsRemainingAfterClaim"] == "5500.00"

    def test_201_created_claim_returns_total_funds_remaining_on_get_by_id(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        create_response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )
        claim_reference = create_response.json()["claimReference"]

        get_response = client.get(
            f"/applications/{laa_reference}/claims/{claim_reference}",
            headers={"Authorization": f"Bearer {Role.CLAIMS_CASEWORKER.value}"},
        )

        assert get_response.status_code == 200
        assert get_response.json()["totalFundsRemainingAfterClaim"] == "8800.00"

    def test_201_created_final_bill_returns_last_working_date_on_get(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        create_response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body(),
            headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
        )

        assert create_response.status_code == 201
        claim_reference = create_response.json()["claimReference"]
        get_response = client.get(
            f"/applications/{laa_reference}/claims/{claim_reference}",
            headers={"Authorization": f"Bearer {Role.CLAIMS_CASEWORKER.value}"},
        )

        assert get_response.status_code == 200
        assert get_response.json()["lastWorkingDate"] == "2024-06-01"

    def test_422_create_final_bill_with_invalid_last_working_date(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body(
                {"lastWorkingDate": "2024-02-30"}
            ),  # because Feb doesn't have 30 days
            headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
        )

        assert response.status_code == 422

    def test_422_create_final_bill_without_last_working_date(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference
        body = make_final_bill_claim_body()
        del body["lastWorkingDate"]

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=body,
            headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_COUNSEL_DETAILS"

    @pytest.mark.parametrize(
        "make_body",
        [make_poa_claim_request_body, make_nil_bill_claim_body],
        ids=["payment_on_account", "nil_bill"],
    )
    def test_422_create_non_final_bill_with_last_working_date(
        self, session, client, make_body
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_body({"lastWorkingDate": "2024-06-01"}),
            headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "COUNSEL_DETAILS_NOT_ALLOWED"

    def test_422_create_final_bill_with_future_last_working_date(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference
        tomorrow = datetime.now(UTC).date() + timedelta(days=1)

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body({"lastWorkingDate": tomorrow.isoformat()}),
            headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "LAST_WORKING_DATE_IN_FUTURE"

    def test_201_create_final_bill_with_last_working_date_today(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference
        today = datetime.now(UTC).date().isoformat()

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body({"lastWorkingDate": today}),
            headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
        )

        assert response.status_code == 201

    def test_201_create_claim_without_optional_fields(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "claimantId": "claimant@provider.com",
                    "totalProfitCostNet": None,
                    "inquestOutcomes": ["NATURAL_CAUSES"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                    "hasCounselBeenPaid": True,
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                    "numberOfCounselInstructed": "2",
                    "lastWorkingDate": "2024-06-01",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}

    def test_201_create_claim_persists_claim_to_database(self, session, client):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        claim_reference = response.json()["claimReference"]
        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim_reference)
        ).one()
        assert stored_claim is not None
        assert stored_claim.application_id == application.application_id

    def test_201_create_claim_links_provided_evidence_ids_to_claim(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference
        evidence = create_claim_evidence(
            session,
            sds_file_name="stored.pdf",
            file_name="original.pdf",
            office_id="0U651L",
        )

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"claimEvidenceIds": [str(evidence.claim_evidence_id)]}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )
        stored_evidence = session.get(ClaimEvidence, evidence.claim_evidence_id)
        assert stored_evidence.claim_id == claim_id


class TestCreateClaimValidation:
    def test_422_create_claim_with_empty_evidence_ids_returns_error(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body({"claimEvidenceIds": []}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_CLAIM_EVIDENCE"

    def test_422_payment_on_account_without_poa_type_id(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body({"poaTypeId": None}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "MISSING_POA_TYPE_FOR_PAYMENT_ON_ACCOUNT"
        )

    def test_422_non_payment_on_account_with_poa_type_id(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"claimType": "FINAL_BILL", "poaTypeId": "PROFIT_COST"}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "POA_TYPE_NOT_ALLOWED_FOR_NON_PAYMENT_ON_ACCOUNT"
        )

    def test_201_create_final_bill_claim_persists_inquest_outcome_links(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "totalProfitCostNet": None,
                    "inquestOutcomes": ["NARRATIVE_CONCLUSION", "NATURAL_CAUSES"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                    "hasCounselBeenPaid": True,
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                    "numberOfCounselInstructed": "2",
                    "lastWorkingDate": "2024-06-01",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored = session.exec(
            select(ClaimInquestOutcome).where(ClaimInquestOutcome.claim_id == claim_id)
        ).all()
        assert {row.inquest_outcome_id.name for row in stored} == {
            "NARRATIVE_CONCLUSION",
            "NATURAL_CAUSES",
        }

    def test_201_create_nil_bill_claim_persists_inquest_outcome_links(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        body = make_poa_claim_request_body(
            {
                "claimType": "NIL_BILL",
                "poaTypeId": None,
                "totalProfitCostNet": None,
                "totalProfitCostGross": 0,
                "inquestOutcomes": ["OPEN_CONCLUSION"],
                "hasAlternativeFunding": False,
                "hasRecoveryCostsAwarded": True,
                "financialRecoveryPreviousPreCertificateCosts": 100.00,
                "financialRecoveryCost": 200.00,
                "financialRecoveryDamages": 300.00,
                "financialRecoveryInterest": 50.00,
                "payingParty": "Test Council",
            }
        )
        del body["claimEvidenceIds"]

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored_claim = session.get(Claim, claim_id)
        assert stored_claim.claim_type_id == ClaimType.NIL_BILL

        stored = session.exec(
            select(ClaimInquestOutcome).where(ClaimInquestOutcome.claim_id == claim_id)
        ).all()
        assert {row.inquest_outcome_id.name for row in stored} == {"OPEN_CONCLUSION"}

    def test_422_final_bill_claim_without_inquest_outcomes(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "inquestOutcomes": [],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_INQUEST_OUTCOMES"

    def test_422_payment_on_account_claim_with_inquest_outcomes(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body({"inquestOutcomes": ["NATURAL_CAUSES"]}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "INQUEST_OUTCOMES_NOT_ALLOWED"

    def test_422_create_claim_with_invalid_inquest_outcome_name(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "inquestOutcomes": ["NOT_A_REAL_OUTCOME"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422

    def test_201_create_final_bill_claim_persists_cost_template_file(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference
        file_id = uuid.uuid4()

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "totalProfitCostNet": None,
                    "inquestOutcomes": ["NATURAL_CAUSES"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(file_id),
                        "claimCostTemplateFileName": "final_bill_costs.xlsx",
                    },
                    "hasCounselBeenPaid": True,
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                    "numberOfCounselInstructed": "2",
                    "lastWorkingDate": "2024-06-01",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored = session.exec(
            select(ClaimCostTemplate).where(ClaimCostTemplate.claim_id == claim_id)
        ).all()
        assert len(stored) == 1
        assert stored[0].claim_cost_template_file_id == file_id
        assert stored[0].claim_cost_template_file_name == "final_bill_costs.xlsx"

    def test_422_nil_bill_claim_with_cost_template_file(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        body = make_poa_claim_request_body(
            {
                "claimType": "NIL_BILL",
                "poaTypeId": None,
                "inquestOutcomes": ["OPEN_CONCLUSION"],
                "claimCostTemplateFile": {
                    "claimCostTemplateFileId": str(uuid.uuid4()),
                    "claimCostTemplateFileName": "nil_bill_costs.xls",
                },
                "hasAlternativeFunding": False,
                "hasRecoveryCostsAwarded": True,
                "financialRecoveryPreviousPreCertificateCosts": 100.00,
                "financialRecoveryCost": 200.00,
                "financialRecoveryDamages": 300.00,
                "financialRecoveryInterest": 50.00,
                "payingParty": "Test Council",
            }
        )
        del body["claimEvidenceIds"]

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"] == "COST_TEMPLATE_FILE_NOT_ALLOWED"
        )

    def test_422_nil_bill_claim_with_claim_evidence(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "NIL_BILL",
                    "poaTypeId": None,
                    "claimEvidenceIds": [],
                    "inquestOutcomes": ["OPEN_CONCLUSION"],
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "CLAIM_EVIDENCE_NOT_ALLOWED"

    def test_422_nil_bill_claim_with_counsel_details(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        body = make_poa_claim_request_body(
            {
                "claimType": "NIL_BILL",
                "poaTypeId": None,
                "inquestOutcomes": ["OPEN_CONCLUSION"],
                "hasAlternativeFunding": False,
                "hasRecoveryCostsAwarded": True,
                "financialRecoveryPreviousPreCertificateCosts": 100.00,
                "financialRecoveryCost": 200.00,
                "financialRecoveryDamages": 300.00,
                "financialRecoveryInterest": 50.00,
                "payingParty": "Test Council",
                "hasCounselBeenPaid": True,
                "numberOfCounselInstructed": "2",
                "lastWorkingDate": "2024-06-01",
            }
        )
        del body["claimEvidenceIds"]

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "COUNSEL_DETAILS_NOT_ALLOWED"

    def test_422_final_bill_claim_without_cost_template_file(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "inquestOutcomes": ["NATURAL_CAUSES"],
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_COST_TEMPLATE_FILE"

    def test_422_payment_on_account_claim_with_cost_template_file(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    }
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"] == "COST_TEMPLATE_FILE_NOT_ALLOWED"
        )

    def test_422_profit_cost_with_no_cost_fields(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": None,
                    "totalProfitCostGross": None,
                    "totalProfitCostVatZero": None,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_TOTAL_CLAIM_COST"

    def test_201_create_final_bill_claim_persists_final_bill_details(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "totalProfitCostNet": None,
                    "inquestOutcomes": ["NATURAL_CAUSES"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                    "hasCounselBeenPaid": True,
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                    "numberOfCounselInstructed": "2",
                    "lastWorkingDate": "2024-06-01",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim_reference = response.json()["claimReference"]
        claim_id = (
            session.exec(select(Claim).where(Claim.claim_reference == claim_reference))
            .one()
            .claim_id
        )

        stored = session.get(Claim, claim_id)
        assert stored.has_counsel_been_paid is True
        assert stored.has_alternative_funding is False
        assert stored.has_recovery_costs_awarded is True
        assert stored.financial_recovery_previous_pre_certificate_costs == Decimal(
            "100.00"
        )
        assert stored.financial_recovery_cost == Decimal("200.00")
        assert stored.financial_recovery_damages == Decimal("300.00")
        assert stored.financial_recovery_interest == Decimal("50.00")
        assert stored.paying_party == "Test Council"
        assert stored.number_of_counsel_instructed == NumberOfCounselInstructed.TWO

    def test_422_final_bill_claim_without_final_bill_details(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "claimType": "FINAL_BILL",
                    "poaTypeId": None,
                    "inquestOutcomes": ["NATURAL_CAUSES"],
                    "claimCostTemplateFile": {
                        "claimCostTemplateFileId": str(uuid.uuid4()),
                        "claimCostTemplateFileName": "claim_cost_template.xlsx",
                    },
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_FINAL_BILL_DETAILS"

    def test_422_payment_on_account_claim_with_final_bill_details(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "hasAlternativeFunding": False,
                    "hasRecoveryCostsAwarded": True,
                    "financialRecoveryPreviousPreCertificateCosts": 100.00,
                    "financialRecoveryCost": 200.00,
                    "financialRecoveryDamages": 300.00,
                    "financialRecoveryInterest": 50.00,
                    "payingParty": "Test Council",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"] == "FINAL_BILL_DETAILS_NOT_ALLOWED"
        )

    def test_422_payment_on_account_claim_with_counsel_details(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "hasCounselBeenPaid": True,
                    "numberOfCounselInstructed": "2",
                    "lastWorkingDate": "2024-06-01",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "COUNSEL_DETAILS_NOT_ALLOWED"

    def test_422_final_bill_claim_with_net_total(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body({"totalProfitCostNet": 100}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"] == "NET_TOTAL_NOT_ALLOWED_FOR_BILL"
        )

    def test_422_nil_bill_claim_with_net_total(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_nil_bill_claim_body({"totalProfitCostNet": 0}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"] == "NET_TOTAL_NOT_ALLOWED_FOR_BILL"
        )

    def test_422_final_bill_claim_with_vat_zero_total(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body({"totalProfitCostVatZero": 100}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "VAT_ZERO_TOTAL_NOT_ALLOWED_FOR_BILL"
        )

    def test_422_final_bill_claim_without_gross_total(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body({"totalProfitCostGross": None}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_GROSS_TOTAL_FOR_BILL"

    def test_422_final_bill_claim_with_zero_gross_total(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body({"totalProfitCostGross": 0}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "FINAL_BILL_GROSS_MUST_BE_POSITIVE"
        )

    def test_422_nil_bill_claim_with_non_zero_gross_total(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_nil_bill_claim_body({"totalProfitCostGross": 100}),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "NIL_BILL_GROSS_MUST_BE_ZERO"

    def test_201_final_bill_claim_with_positive_gross_only(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        stored_claim = session.exec(
            select(Claim).where(
                Claim.claim_reference == response.json()["claimReference"]
            )
        ).one()
        assert stored_claim.total_profit_cost_net is None
        assert stored_claim.total_profit_cost_gross == Decimal("1200.00")

    def test_201_nil_bill_claim_with_zero_gross_only(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_nil_bill_claim_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        stored_claim = session.exec(
            select(Claim).where(
                Claim.claim_reference == response.json()["claimReference"]
            )
        ).one()
        assert stored_claim.total_profit_cost_net is None
        assert stored_claim.total_profit_cost_gross == Decimal("0.00")

    def test_422_profit_cost_with_net_higher_than_gross(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 1200, "totalProfitCostGross": 1000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "NET_TOTAL_HIGHER_THAN_GROSS_TOTAL"
        )

    def test_201_profit_cost_with_vat_zero_only(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": None,
                    "totalProfitCostGross": None,
                    "totalProfitCostVatZero": 500,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201

    def test_422_profit_cost_mixing_vat_zero_and_net(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 1000, "totalProfitCostVatZero": 500}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "PROFIT_COST_MIXED_VAT"

    @pytest.mark.parametrize(
        ("submitted", "expected"),
        [
            # only a 0% VAT total, with and without a mis-entered 0.00 gross
            ((None, None, "150.00"), ("0.00", "150.00", "150.00")),
            ((None, "0.00", "150.00"), ("0.00", "150.00", "150.00")),
            (("0.00", "0.00", "150.00"), ("0.00", "150.00", "150.00")),
            # a supplied gross is stored as given
            ((None, "150.00", "100.00"), ("0.00", "150.00", "100.00")),
            (("1000.00", "1320.00", "120.00"), ("1000.00", "1320.00", "120.00")),
            (("1000.00", "1200.00", None), ("1000.00", "1200.00", "0.00")),
            ((None, "500.00", None), ("0.00", "500.00", "0.00")),
        ],
    )
    def test_201_non_profit_cost_stores_gross_as_total(
        self, session, client, submitted, expected
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference
        net, gross, vat_zero = submitted

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": "EXPERT_COST",
                    "totalProfitCostNet": net,
                    "totalProfitCostGross": gross,
                    "totalProfitCostVatZero": vat_zero,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert (
            Decimal(str(stored_claim.total_profit_cost_net)),
            Decimal(str(stored_claim.total_profit_cost_gross)),
            Decimal(str(stored_claim.total_profit_cost_vat_zero)),
        ) == tuple(Decimal(value) for value in expected)

    @pytest.mark.parametrize("vat_zero", [None, "120.00"])
    def test_422_non_profit_cost_with_net_and_no_gross(self, session, client, vat_zero):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": "NON_EXPERT_DISBURSEMENT",
                    "totalProfitCostNet": "1000.00",
                    "totalProfitCostGross": None,
                    "totalProfitCostVatZero": vat_zero,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "MISSING_GROSS_TOTAL_WHEN_NET_ENTERED"
        )

    def test_201_vat_zero_only_disbursement_over_cost_limit_is_auto_rejected(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 10000
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        application_proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": "EXPERT_COST",
                    "totalProfitCostNet": None,
                    "totalProfitCostGross": None,
                    "totalProfitCostVatZero": "15000.00",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        assert response.json()["rejectionReasons"] == [
            "CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT"
        ]

    def test_201_vat_zero_only_disbursement_over_50000_is_held_for_manual_review(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 100000
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        application_proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": "EXPERT_COST",
                    "totalProfitCostNet": None,
                    "totalProfitCostGross": None,
                    "totalProfitCostVatZero": "60000.00",
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        stored_claim = session.exec(
            select(Claim).where(
                Claim.claim_reference == response.json()["claimReference"]
            )
        ).one()
        assert stored_claim.status_id == ClaimStatus.SUBMITTED

    def test_422_non_profit_cost_with_no_cost_fields(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": "EXPERT_COST",
                    "totalProfitCostNet": None,
                    "totalProfitCostGross": None,
                    "totalProfitCostVatZero": None,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "MISSING_NON_PROFIT_COST_TOTAL"
        assert (
            response.json()["detail"]["message"]
            == "Please complete the total value of your claim to continue"
        )

    def test_422_non_profit_cost_with_net_higher_than_gross(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "poaTypeId": "NON_EXPERT_DISBURSEMENT",
                    "totalProfitCostNet": "120.00",
                    "totalProfitCostGross": "100.00",
                    "totalProfitCostVatZero": None,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert (
            response.json()["detail"]["errorCode"]
            == "NET_TOTAL_HIGHER_THAN_GROSS_TOTAL"
        )
        assert (
            response.json()["detail"]["message"]
            == "Net total cannot be higher than the gross total value"
        )

    def test_create_claim_with_missing_claimant_id_returns_422(
        self, session, client, mock_gov_notify
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference

        request_body = make_poa_claim_request_body()
        request_body["claimantId"] = None

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=request_body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        mock_gov_notify.send_claim_submit_confirmation_email.assert_not_called()

    def test_403_create_claim_when_provider_has_office_id_not_matching_application(
        self, session, client
    ):
        other_application = create_application(
            session,
            provider_overrides={
                "firm_code": "0A123B",
                "office_id": "00AABB",
                "email_address": "other@example.com",
            },
        )

        response = client.post(
            f"/applications/{other_application.laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 403
        assert response.json()["detail"]["errorCode"] == "PROVIDER_OFFICE_ID_MISMATCH"


class TestCreateClaimAutoDecisionRules:
    def test_201_create_claim_when_existing_claims_push_application_total_over_limit(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 6000, "totalProfitCostGross": 6000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 5000, "totalProfitCostGross": 6000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201

    def test_201_create_claim_auto_reject_returns_reason_and_updates_decision_status(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        for _ in range(4):
            seed_response = client.post(
                f"/applications/{laa_reference}/claim",
                json=make_poa_claim_request_body(
                    {
                        "totalProfitCostNet": 1,
                        "totalProfitCostGross": 1,
                    }
                ),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
                },
            )
            assert seed_response.status_code == 201

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 1,
                    "totalProfitCostGross": 1,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference", "rejectionReasons"}
        assert claim["rejectionReasons"] == ["MAX_POA_CLAIMS_EXCEEDED"]

        claim_id = (
            session.exec(
                select(Claim).where(Claim.claim_reference == claim["claimReference"])
            )
            .one()
            .claim_id
        )
        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "REJECT"

        decision_reasons = session.exec(
            select(DecisionReason).where(
                DecisionReason.claim_decision_id == decision.claim_decision_id
            )
        ).all()
        assert len(decision_reasons) == 1
        assert decision_reasons[0].reason_code == "MAX_POA_CLAIMS_EXCEEDED"

    def test_201_create_claim_does_not_count_rejected_profit_cost_poa_towards_max_limit(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        seeded_claim_references = []
        for _ in range(4):
            seed_response = client.post(
                f"/applications/{laa_reference}/claim",
                json=make_poa_claim_request_body(
                    {
                        "totalProfitCostNet": 1,
                        "totalProfitCostGross": 1,
                    }
                ),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
                },
            )
            assert seed_response.status_code == 201
            seeded_claim_references.append(seed_response.json()["claimReference"])

        claim_to_reject = session.exec(
            select(Claim).where(Claim.claim_reference == seeded_claim_references[0])
        ).one()
        claim_to_reject.status_id = "REJECTED"
        session.add(claim_to_reject)
        session.commit()

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 1,
                    "totalProfitCostGross": 1,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}
        assert "rejectionReasons" not in claim

        claim_id = (
            session.exec(
                select(Claim).where(Claim.claim_reference == claim["claimReference"])
            )
            .one()
            .claim_id
        )
        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "PAY_IN_FULL"

    def test_201_create_claim_that_passes_rejection_rules_auto_approves(
        self, session, client
    ):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 1,
                    "totalProfitCostGross": 1,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}
        assert "rejectionReasons" not in claim

        claim_id = (
            session.exec(
                select(Claim).where(Claim.claim_reference == claim["claimReference"])
            )
            .one()
            .claim_id
        )
        stored_claim = session.get(Claim, claim_id)
        assert stored_claim is not None
        assert stored_claim.status_id == "PAY_IN_FULL"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "PAY_IN_FULL"

    def test_201_create_claim_does_not_auto_approve_when_amount_exceeds_50000(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 999999
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 50000.01,
                    "totalProfitCostGross": 50000.01,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim is not None
        assert stored_claim.status_id == "SUBMITTED"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is None

    def test_201_create_claim_does_not_auto_approve_when_application_status_is_withdrawn(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 999999
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        application.status = "WITHDRAWN"
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.add(application)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 50000,
                    "totalProfitCostGross": 50000,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim is not None
        assert stored_claim.status_id == "SUBMITTED"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is None

    def test_422_create_claim_when_application_not_granted(self, session, client):
        application = session.exec(select(Application)).first()
        application.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(application.proceeding)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 1000,
                    "totalProfitCostGross": 1200,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "APPLICATION_NOT_GRANTED"

        stored_claims = session.exec(
            select(Claim).where(Claim.application_id == application.application_id)
        ).all()
        assert stored_claims == []

    def test_201_create_claim_auto_reject_returns_multiple_reasons_for_rejection_when_applicable(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        application.proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application.proceeding)
        session.commit()

        for _ in range(4):
            seed_response = client.post(
                f"/applications/{laa_reference}/claim",
                json=make_poa_claim_request_body(
                    {
                        "totalProfitCostNet": 1,
                        "totalProfitCostGross": 1,
                    }
                ),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
                },
            )
            assert seed_response.status_code == 201
            assert set(seed_response.json().keys()) == {"claimReference"}

        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 5
        application_proceeding.certificate_start_date = datetime.now(tz=UTC).date()
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {
                    "totalProfitCostNet": 10,
                    "totalProfitCostGross": 10,
                }
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference", "rejectionReasons"}

        expected_reasons = {
            "MAX_POA_CLAIMS_EXCEEDED",
            "CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT",
            "PROFIT_COST_POA_CLAIM_SUBMITTED_TOO_EARLY",
        }
        assert set(claim["rejectionReasons"]) == expected_reasons
        assert len(claim["rejectionReasons"]) == 3

        history_response = client.get(
            f"/applications/{laa_reference}/history",
            headers={"Authorization": f"Bearer {Role.APPLICATIONS_CASEWORKER.value}"},
        )
        assert history_response.status_code == 200
        auto_rejection_events = [
            event
            for event in history_response.json()
            if event["eventReference"] == HistoryEventReference.POA_AUTO_REJECTED
            and event["eventData"]["claimReference"] == claim["claimReference"]
        ]
        assert len(auto_rejection_events) == 1
        assert (
            set(auto_rejection_events[0]["eventData"]["rejectionReasons"])
            == expected_reasons
        )

        claim_id = (
            session.exec(
                select(Claim).where(Claim.claim_reference == claim["claimReference"])
            )
            .one()
            .claim_id
        )
        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "REJECT"

        decision_reasons = session.exec(
            select(DecisionReason).where(
                DecisionReason.claim_decision_id == decision.claim_decision_id
            )
        ).all()
        assert len(decision_reasons) == 3
        assert {r.reason_code for r in decision_reasons} == expected_reasons

    def test_201_create_claim_auto_approves_subsequent_claim_after_one_is_rejected(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        application.proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application.proceeding)
        session.commit()

        rejected_response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 12000, "totalProfitCostGross": 12000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )
        assert rejected_response.status_code == 201
        rejected_claim = rejected_response.json()
        assert (
            "CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT" in rejected_claim["rejectionReasons"]
        )
        rejected_stored = session.exec(
            select(Claim).where(
                Claim.claim_reference == rejected_claim["claimReference"]
            )
        ).one()
        assert rejected_stored.status_id == "REJECTED"

        approved_response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 5000, "totalProfitCostGross": 5000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert approved_response.status_code == 201
        approved_claim = approved_response.json()
        assert set(approved_claim.keys()) == {"claimReference"}

        approved_stored = session.exec(
            select(Claim).where(
                Claim.claim_reference == approved_claim["claimReference"]
            )
        ).one()
        assert approved_stored.status_id == "PAY_IN_FULL"

    def test_201_create_claim_holds_for_manual_review_when_cumulative_approved_claims_exceed_limit(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        application.proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application.proceeding)
        session.commit()

        for gross in (7000, 2000):
            approved = client.post(
                f"/applications/{laa_reference}/claim",
                json=make_poa_claim_request_body(
                    {"totalProfitCostNet": gross, "totalProfitCostGross": gross}
                ),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
                },
            )
            assert approved.status_code == 201
            assert set(approved.json().keys()) == {"claimReference"}

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 2000, "totalProfitCostGross": 2000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim is not None
        assert stored_claim.status_id == "SUBMITTED"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is None

    def test_201_create_claim_rejects_when_single_poa_exceeds_cost_limit_even_over_50000(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 10000
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        application_proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 60000, "totalProfitCostGross": 60000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference", "rejectionReasons"}
        assert claim["rejectionReasons"] == ["CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT"]

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim is not None
        assert stored_claim.status_id == "REJECTED"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "REJECT"

    def test_201_create_claim_holds_for_manual_review_when_poa_over_50000_within_cost_limit(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 100000
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        application_proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        response = client.post(
            f"/applications/{application.laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 60000, "totalProfitCostGross": 60000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference"}

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim is not None
        assert stored_claim.status_id == "SUBMITTED"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is None

    def test_201_create_claim_still_rejects_profit_cost_poa_over_50000_when_max_poa_count_exceeded(
        self, session, client
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        application_proceeding = application.proceeding
        application_proceeding.proceeding.substantive_cost_limitation = 100000
        application_proceeding.certificate_start_date = datetime(2000, 1, 1, tzinfo=UTC)
        application_proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(application_proceeding.proceeding)
        session.add(application_proceeding)
        session.commit()

        for _ in range(4):
            seed_response = client.post(
                f"/applications/{laa_reference}/claim",
                json=make_poa_claim_request_body(
                    {"totalProfitCostNet": 1, "totalProfitCostGross": 1}
                ),
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
                },
            )
            assert seed_response.status_code == 201

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(
                {"totalProfitCostNet": 60000, "totalProfitCostGross": 60000}
            ),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201
        claim = response.json()
        assert set(claim.keys()) == {"claimReference", "rejectionReasons"}
        assert claim["rejectionReasons"] == ["MAX_POA_CLAIMS_EXCEEDED"]

        stored_claim = session.exec(
            select(Claim).where(Claim.claim_reference == claim["claimReference"])
        ).one()
        assert stored_claim.status_id == "REJECTED"

        decision = session.exec(
            select(ClaimDecision).where(ClaimDecision.claim_id == stored_claim.claim_id)
        ).first()
        assert decision is not None
        assert decision.decision == "REJECT"


class TestCreateClaimActiveFinalBillRestriction:
    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "blocking_status", [ClaimStatus.SUBMITTED, ClaimStatus.PAY_IN_FULL]
    )
    def test_422_create_poa_claim_when_active_final_bill_exists(
        self, session, client, blocking_claim_type, blocking_status
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        _seed_claim_with_type_and_status(
            session, laa_reference, blocking_claim_type, blocking_status
        )

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "ACTIVE_FINAL_BILL_EXISTS"

        stored_claims = session.exec(
            select(Claim).where(Claim.application_id == application.application_id)
        ).all()
        assert len(stored_claims) == 1

    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "blocking_status", [ClaimStatus.SUBMITTED, ClaimStatus.PAY_IN_FULL]
    )
    def test_422_create_final_bill_claim_when_active_final_bill_exists(
        self, session, client, blocking_claim_type, blocking_status
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        _seed_claim_with_type_and_status(
            session, laa_reference, blocking_claim_type, blocking_status
        )

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_final_bill_claim_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 422
        assert response.json()["detail"]["errorCode"] == "ACTIVE_FINAL_BILL_EXISTS"

    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    @pytest.mark.parametrize(
        "non_blocking_status",
        [ClaimStatus.REJECTED, ClaimStatus.REJECTED_WITH_AMENDMENT],
    )
    def test_201_create_claim_when_existing_final_bill_is_rejected(
        self, session, client, blocking_claim_type, non_blocking_status
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        _seed_claim_with_type_and_status(
            session, laa_reference, blocking_claim_type, non_blocking_status
        )

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201

    @pytest.mark.parametrize(
        "blocking_claim_type", [ClaimType.FINAL_BILL, ClaimType.NIL_BILL]
    )
    def test_201_create_claim_after_active_final_bill_is_rejected(
        self, session, client, blocking_claim_type
    ):
        application = session.exec(select(Application)).first()
        laa_reference = application.laa_reference
        blocking_claim = _seed_claim_with_type_and_status(
            session, laa_reference, blocking_claim_type, ClaimStatus.SUBMITTED
        )

        blocked_response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )
        assert blocked_response.status_code == 422

        reject_response = client.patch(
            f"/applications/{laa_reference}/claims/"
            f"{blocking_claim.claim_reference}/reject",
            json={"justification": "Claim rejected following manual assessment."},
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.CLAIMS_CASEWORKER.value}",
            },
        )
        assert reject_response.status_code == 204

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )

        assert response.status_code == 201


class TestCreateClaimRbac:
    def test_201_create_claim_with_provider_claims_user_app_role(self, session, client):
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )
        assert response.status_code == 201

    def test_201_create_claim_with_permission_override(self, session, client):
        def get_current_user_permissions_override():
            return {Permission.CLAIM_CREATE}

        api.dependency_overrides[get_current_user_permissions] = (
            get_current_user_permissions_override
        )
        laa_reference = session.exec(select(Application)).first().laa_reference

        response = client.post(
            f"/applications/{laa_reference}/claim",
            json=make_poa_claim_request_body(),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}",
            },
        )
        assert response.status_code == 201


def test_422_create_claim_with_unsafe_cost_template_file_name(session, client):
    laa_reference = session.exec(select(Application)).first().laa_reference

    response = client.post(
        f"/applications/{laa_reference}/claim",
        json=make_poa_claim_request_body(
            {
                "claimCostTemplateFile": {
                    "claimCostTemplateFileId": str(uuid.uuid4()),
                    "claimCostTemplateFileName": "<img src=x onerror=alert(1)>.xlsx",
                },
            }
        ),
        headers={"Authorization": f"Bearer {Role.PROVIDER_CLAIMS_USER.value}"},
    )

    assert response.status_code == 422
