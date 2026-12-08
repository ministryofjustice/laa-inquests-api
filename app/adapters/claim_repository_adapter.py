import logging
import random
import uuid
from collections.abc import Iterator
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, inspect, text
from sqlalchemy.orm import aliased
from sqlmodel import Session, exists, select

from app.adapters.evidence_file_queries import claim_evidence_is_submitted
from app.config import Config
from app.domain.claim import Claim as DomainClaim
from app.domain.claim_evidence import ClaimEvidence as DomainClaimEvidence
from app.domain.constants.claims import SUBSTANTIVE_CERTIFICATE_AMOUNT
from app.domain.cost_limit_forecast_report import (
    CostLimitForecastCandidate,
    ForecastClaim,
)
from app.domain.ogd_costs_report import OgdCostsReportSourceLine
from app.domain.pay_in_full import PayInFullClaim
from app.domain.payment_extract import (
    PaymentExtractLine,
    RecoupmentSourceLine,
    poa_claim_payment_extract_lines,
)
from app.domain.payment_extract_report import (
    PaymentExtractReportSourceLine,
    PaymentLineType,
)
from app.domain.reference_rules import ReferenceRules
from app.logging_utils import build_log_extra
from app.models.application.enums import PublicBodyId
from app.models.application.index import (
    Application,
    ApplicationProceeding,
    ApplicationPublicBody,
    Client,
    Deceased,
    Proceeding,
    Provider,
)
from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimStatus,
    ClaimType,
    InquestOutcomeCode,
    InvoiceTypeCode,
    ReasonCode,
)
from app.models.claim.index import (
    Claim,
    ClaimCostTemplate,
    ClaimDecision,
    ClaimDecisionAmount,
    ClaimInquestOutcome,
    ClaimPaymentExtract,
    DecisionReason,
)
from app.models.claim.index import (
    ClaimEvidence as ClaimEvidenceModel,
)
from app.ports.claim.create_claim_decision_amount_port import (
    CreateClaimDecisionAmountPort,
)
from app.ports.claim.create_claim_decision_port import CreateClaimDecisionPort
from app.ports.claim.create_claim_port import CreateClaimPort
from app.ports.claim.create_decision_reason_port import CreateDecisionReasonPort
from app.ports.claim.create_payment_extract_port import CreatePaymentExtractPort
from app.ports.claim.delete_claim_evidence_port import DeleteClaimEvidencePort
from app.ports.claim.get_claim_by_id_port import GetClaimByIdPort
from app.ports.claim.get_claim_decision_amount_port import (
    GetClaimDecisionAmountPort,
)
from app.ports.claim.get_claim_decision_port import GetClaimDecisionPort
from app.ports.claim.get_claim_evidence_port import GetClaimEvidencePort
from app.ports.claim.get_claims_for_application_port import GetClaimsForApplicationPort
from app.ports.claim.get_payment_extracts_for_claim_port import (
    GetPaymentExtractsForClaimPort,
)
from app.ports.claim.list_auto_approved_poa_claims_port import (
    ListAutoApprovedPoaClaimsPort,
)
from app.ports.claim.ogd_costs_report_port import OgdCostsReportPort
from app.ports.claim.payment_extract_report_port import PaymentExtractReportPort
from app.ports.claim.provider_payment_totals_port import (
    ProviderPaymentTotal,
    ProviderPaymentTotalsPort,
)
from app.ports.claim.update_claim_status_port import (
    UpdateClaimStatusPort,
)
from app.ports.claim.upload_claim_evidence_port import UploadClaimEvidencePort
from app.ports.claim_backlog_port import ClaimBacklogPort
from app.ports.cost_limit_forecast_report_port import CostLimitForecastReportPort

logger = logging.getLogger(__name__)

PAYMENT_EXTRACT_REPORT_BATCH_SIZE = 1000
OGD_COSTS_REPORT_BATCH_SIZE = 1000
COST_LIMIT_FORECAST_REPORT_BATCH_SIZE = 1000

_OriginalExtract = aliased(ClaimPaymentExtract, name="original_extract")
_OriginalClaim = aliased(Claim, name="original_claim")


class ClaimRepositoryAdapter(
    CreateClaimPort,
    ClaimBacklogPort,
    GetClaimsForApplicationPort,
    GetClaimByIdPort,
    GetClaimDecisionPort,
    GetClaimDecisionAmountPort,
    CreateClaimDecisionPort,
    CreateClaimDecisionAmountPort,
    CreateDecisionReasonPort,
    CreatePaymentExtractPort,
    GetPaymentExtractsForClaimPort,
    UpdateClaimStatusPort,
    UploadClaimEvidencePort,
    GetClaimEvidencePort,
    DeleteClaimEvidencePort,
    ListAutoApprovedPoaClaimsPort,
    PaymentExtractReportPort,
    ProviderPaymentTotalsPort,
    OgdCostsReportPort,
    CostLimitForecastReportPort,
):
    GENERATE_CLAIM_REFERENCE_ATTEMPTS = 10

    def __init__(
        self,
        session: Session,
        banned_words_file_path: str = Config.BANNED_WORDS_FILE_PATH,
    ) -> None:
        self.session = session
        self.reference_rules = ReferenceRules.from_file(banned_words_file_path)

    def create_claim(
        self,
        application_id: int,
        claim: DomainClaim,
        claimant_id: str | None,
        total_funds_remaining_after_claim: Decimal = Decimal(
            SUBSTANTIVE_CERTIFICATE_AMOUNT
        ),
    ) -> Claim:
        new_claim = Claim(
            application_id=application_id,
            claim_reference=self._get_claim_reference(),
            claim_type_id=claim.claim_type,
            total_profit_cost_net=claim.net,
            total_profit_cost_gross=claim.gross,
            total_profit_cost_vat_zero=claim.vat_zero_total,
            total_funds_remaining_after_claim=total_funds_remaining_after_claim,
            poa_type_id=claim.poa_type,
            claimant_id=claimant_id,
            has_counsel_been_paid=claim.has_counsel_been_paid,
            has_alternative_funding=claim.has_alternative_funding,
            has_recovery_costs_awarded=claim.has_recovery_costs_awarded,
            financial_recovery_previous_pre_certificate_costs=(
                claim.financial_recovery_previous_pre_certificate_costs
            ),
            financial_recovery_cost=claim.financial_recovery_cost,
            financial_recovery_damages=claim.financial_recovery_damages,
            financial_recovery_interest=claim.financial_recovery_interest,
            paying_party=claim.paying_party,
            number_of_counsel_instructed=claim.number_of_counsel_instructed,
            last_working_date=claim.last_working_date,
        )
        self.session.add(new_claim)
        self.session.flush()
        self.session.refresh(new_claim)
        logger.info(
            "Claim created in repository",
            extra=build_log_extra(
                event="claim_repository_create_completed",
                application_id=application_id,
                claim_id=new_claim.claim_id,
                claim_reference=new_claim.claim_reference,
            ),
        )
        return new_claim

    def link_evidence_to_claim(
        self,
        claim_id: int,
        evidence_ids: list[uuid.UUID],
    ) -> None:
        for evidence_id in evidence_ids:
            evidence = self.session.get(ClaimEvidenceModel, evidence_id)
            if evidence is not None:
                evidence.claim_id = claim_id
                self.session.add(evidence)
        self.session.flush()
        logger.info(
            "Claim evidence linked in repository",
            extra=build_log_extra(
                event="claim_repository_evidence_link_completed",
                claim_id=claim_id,
                evidence_count=len(evidence_ids),
            ),
        )

    def link_inquest_outcomes_to_claim(
        self,
        claim_id: int,
        inquest_outcomes: list[InquestOutcomeCode],
    ) -> None:
        for inquest_outcome in inquest_outcomes:
            self.session.add(
                ClaimInquestOutcome(
                    claim_id=claim_id,
                    inquest_outcome_id=inquest_outcome,
                )
            )
        self.session.flush()
        logger.info(
            "Claim inquest outcomes linked in repository",
            extra=build_log_extra(
                event="claim_repository_inquest_outcome_link_completed",
                claim_id=claim_id,
                inquest_outcome_count=len(inquest_outcomes),
            ),
        )

    def link_cost_template_to_claim(
        self,
        claim_id: int,
        file_id: uuid.UUID,
        file_name: str,
    ) -> None:
        self.session.add(
            ClaimCostTemplate(
                claim_id=claim_id,
                claim_cost_template_file_id=file_id,
                claim_cost_template_file_name=file_name,
            )
        )
        self.session.flush()
        logger.info(
            "Claim cost template linked in repository",
            extra=build_log_extra(
                event="claim_repository_cost_template_link_completed",
                claim_id=claim_id,
            ),
        )

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def get_claims_by_application_id(self, application_id: int) -> list[Claim]:
        statement = select(Claim).where(Claim.application_id == application_id)
        return list(self.session.exec(statement).all())

    def get_claim_by_id(self, claim_id: int) -> Claim | None:
        return self.session.get(Claim, claim_id)

    def get_claim_by_reference(
        self, claim_reference: str, *, for_assessment: bool = False
    ) -> Claim | None:
        statement = select(Claim).where(Claim.claim_reference == claim_reference)
        if for_assessment:
            statement = statement.with_for_update().execution_options(
                populate_existing=True
            )
        return self.session.exec(statement).first()

    def _get_claim_reference(self, attempt: int = 0) -> str:
        if attempt >= self.GENERATE_CLAIM_REFERENCE_ATTEMPTS:
            logger.error(
                "Claim reference generation failed",
                extra=build_log_extra(
                    event="claim_reference_generation_failed",
                    attempt=attempt,
                ),
            )
            raise RuntimeError(
                "Maximum attempts reached for generating claim reference"
            )
        claim_reference = self._generate_claim_reference()
        if self.reference_rules.contains_banned_word(
            claim_reference.replace("-", "")
        ) or self.session.scalar(
            select(exists().where(Claim.claim_reference == claim_reference))
        ):
            logger.warning(
                "Claim reference generation retry",
                extra=build_log_extra(
                    event="claim_reference_generation_retry",
                    attempt=attempt,
                ),
            )
            return self._get_claim_reference(attempt + 1)
        return claim_reference

    def _generate_claim_reference(self) -> str:
        """Generates a claim reference in the format 'INQC-XXXX-XXXX'."""
        return f"INQC-{self._random_chars()}-{self._random_chars()}"

    def _random_chars(self) -> str:
        return "".join(
            random.choice(self.reference_rules.allowed_characters)  # nosec B311
            for _ in range(4)
        )

    def get_payment_extracts_by_claim_id(
        self, claim_id: int
    ) -> list[ClaimPaymentExtract] | list[RecoupmentSourceLine]:
        if self.uses_provider_payment_totals():
            claim = self.session.get(Claim, claim_id)
            decision = self.session.exec(
                select(ClaimDecision)
                .where(
                    ClaimDecision.claim_id == claim_id,
                    ClaimDecision.decision == ClaimDecisionStatus.PAY_IN_FULL,
                )
                .order_by(ClaimDecision.claim_decision_id.desc())
                .limit(1)
            ).one()
            amounts = self.session.exec(
                select(ClaimDecisionAmount).where(
                    ClaimDecisionAmount.claim_decision_id == decision.claim_decision_id
                )
            ).one()
            approved = PayInFullClaim(
                claim_type_id=claim.claim_type_id,
                poa_type_id=claim.poa_type_id,
                profit_cost_net=amounts.profit_cost_net,
                profit_cost_gross=amounts.profit_cost_gross,
                profit_cost_vat_zero=amounts.profit_cost_vat_zero,
                disbursement_net=amounts.disbursement_net,
                disbursement_gross=amounts.disbursement_gross,
                disbursement_vat_zero=amounts.disbursement_vat_zero,
            )
            return [
                RecoupmentSourceLine(None, line.invoice_amount, line.tax_code)
                for line in poa_claim_payment_extract_lines(
                    claim, approved, include_invoice_number=False
                )
            ]
        statement = (
            select(ClaimPaymentExtract)
            .where(ClaimPaymentExtract.claim_id == claim_id)
            .order_by(ClaimPaymentExtract.sequence_number.asc())
        )
        return list(self.session.exec(statement).all())

    def uses_provider_payment_totals(self) -> bool:
        return any(
            column["name"] == "provider_id"
            for column in inspect(self.session.connection()).get_columns(
                "claim_payment_extract"
            )
        )

    def get_provider_payment_totals(
        self, from_date: date, before_date: date
    ) -> list[ProviderPaymentTotal]:
        rows = self.session.execute(
            text("""
                SELECT provider_id, invoice_date, invoice_type, tax_code,
                       invoice_amount AS amount
                FROM claim_payment_extract
                WHERE invoice_date >= :start AND invoice_date < :end
                ORDER BY provider_id, invoice_date, invoice_type, tax_code
            """),
            {"start": from_date, "end": before_date},
        ).mappings()
        return [ProviderPaymentTotal(**row) for row in rows]

    def get_payment_extract_firm_codes(
        self, created_from: datetime, created_before: datetime
    ) -> list[str]:
        statement = self._payment_extract_report_statement(
            Provider.firm_code,
            created_from=created_from,
            created_before=created_before,
        ).distinct()
        return list(self.session.exec(statement).all())

    def get_payment_extract_line_types(
        self, created_from: datetime, created_before: datetime
    ) -> list[PaymentLineType]:
        statement = self._payment_extract_report_statement(
            ClaimPaymentExtract.invoice_type,
            Claim.poa_type_id,
            _OriginalClaim.poa_type_id.label("original_poa_type"),
            created_from=created_from,
            created_before=created_before,
        ).distinct()
        return [
            PaymentLineType(
                invoice_type=invoice_type,
                poa_type=poa_type,
                original_poa_type=original_poa_type,
            )
            for invoice_type, poa_type, original_poa_type in self.session.exec(
                statement
            )
        ]

    def iter_payment_extract_report_lines(
        self, created_from: datetime, created_before: datetime
    ) -> Iterator[PaymentExtractReportSourceLine]:
        statement = (
            self._payment_extract_report_statement(
                ClaimPaymentExtract.invoice_number,
                ClaimPaymentExtract.invoice_amount,
                ClaimPaymentExtract.invoice_date,
                ClaimPaymentExtract.tax_code,
                ClaimPaymentExtract.invoice_type,
                Claim.poa_type_id,
                _OriginalClaim.poa_type_id.label("original_poa_type"),
                Provider.firm_code,
                Provider.office_id,
                Application.laa_reference,
                Client.client_first_name,
                Client.client_last_name,
                created_from=created_from,
                created_before=created_before,
            )
            .order_by(
                ClaimPaymentExtract.created_at,
                ClaimPaymentExtract.claim_id,
                ClaimPaymentExtract.sequence_number,
            )
            .execution_options(yield_per=PAYMENT_EXTRACT_REPORT_BATCH_SIZE)
        )
        for (
            invoice_number,
            invoice_amount,
            invoice_date,
            tax_code,
            invoice_type,
            poa_type,
            original_poa_type,
            firm_code,
            office_id,
            laa_reference,
            client_first_name,
            client_last_name,
        ) in self.session.exec(statement):
            yield PaymentExtractReportSourceLine(
                invoice_number=invoice_number,
                invoice_amount=invoice_amount,
                invoice_date=invoice_date,
                tax_code=tax_code,
                line_type=PaymentLineType(
                    invoice_type=invoice_type,
                    poa_type=poa_type,
                    original_poa_type=original_poa_type,
                ),
                firm_code=firm_code,
                office_id=office_id,
                laa_reference=laa_reference,
                client_first_name=client_first_name,
                client_last_name=client_last_name,
            )

    def _payment_extract_report_statement(
        self, *columns: Any, created_from: datetime, created_before: datetime
    ):
        return (
            select(*columns)
            .select_from(ClaimPaymentExtract)
            .join(Claim, ClaimPaymentExtract.claim_id == Claim.claim_id)
            .join(Application, Claim.application_id == Application.application_id)
            .join(Provider, Application.provider_id == Provider.provider_id)
            .outerjoin(Client, Application.client_id == Client.client_id)
            .outerjoin(
                _OriginalExtract,
                and_(
                    ClaimPaymentExtract.invoice_type == InvoiceTypeCode.RECOUPED,
                    _OriginalExtract.invoice_number.concat("-R")
                    == ClaimPaymentExtract.invoice_number,
                ),
            )
            .outerjoin(
                _OriginalClaim, _OriginalExtract.claim_id == _OriginalClaim.claim_id
            )
            .where(
                ClaimPaymentExtract.created_at >= created_from,
                ClaimPaymentExtract.created_at < created_before,
            )
        )

    def get_ogd_public_bodies_by_application(
        self, decided_from: datetime, decided_before: datetime
    ) -> dict[int, list[PublicBodyId]]:
        application_ids = self._ogd_costs_statement(
            Application.application_id,
            decided_from=decided_from,
            decided_before=decided_before,
        ).distinct()
        statement = select(
            ApplicationPublicBody.application_id, ApplicationPublicBody.public_body_id
        ).where(ApplicationPublicBody.application_id.in_(application_ids))

        public_bodies: dict[int, list[PublicBodyId]] = {}
        for application_id, public_body_id in self.session.exec(statement):
            public_bodies.setdefault(application_id, []).append(public_body_id)
        return public_bodies

    def iter_ogd_costs_report_lines(
        self, decided_from: datetime, decided_before: datetime
    ) -> Iterator[OgdCostsReportSourceLine]:
        statement = (
            self._ogd_costs_statement(
                Application.application_id,
                ClaimDecision.created_at,
                ClaimDecision.decision,
                ClaimPaymentExtract.invoice_type,
                Claim.claim_type_id,
                Application.laa_reference,
                ClaimPaymentExtract.invoice_number,
                ClaimPaymentExtract.invoice_amount,
                ClaimPaymentExtract.tax_code,
                Deceased.deceased_first_name,
                Deceased.deceased_last_name,
                Deceased.deceased_date_of_death,
                decided_from=decided_from,
                decided_before=decided_before,
            )
            .order_by(
                ClaimDecision.created_at,
                Claim.claim_id,
                ClaimPaymentExtract.sequence_number,
            )
            .execution_options(yield_per=OGD_COSTS_REPORT_BATCH_SIZE)
        )
        for (
            application_id,
            claim_decision_date,
            claim_decision,
            invoice_type,
            claim_type,
            laa_reference,
            invoice_number,
            invoice_amount,
            tax_code,
            deceased_first_name,
            deceased_last_name,
            deceased_date_of_death,
        ) in self.session.exec(statement):
            yield OgdCostsReportSourceLine(
                application_id=application_id,
                claim_decision_date=claim_decision_date,
                claim_decision=claim_decision,
                invoice_type=invoice_type,
                claim_type=claim_type,
                laa_reference=laa_reference,
                invoice_number=invoice_number,
                invoice_amount=invoice_amount,
                tax_code=tax_code,
                deceased_first_name=deceased_first_name,
                deceased_last_name=deceased_last_name,
                deceased_date_of_death=deceased_date_of_death,
            )

    def iter_forecast_candidates(self) -> Iterator[CostLimitForecastCandidate]:
        effective_date = ApplicationProceeding.certificate_start_date
        has_effective_date = effective_date.is_not(None)
        application_ids = select(ApplicationProceeding.application_id).where(
            has_effective_date
        )

        claims_by_application: dict[int, list[ForecastClaim]] = {}
        claim_rows = self.session.exec(
            select(
                Claim.application_id,
                Claim.claim_type_id,
                Claim.status_id,
                Claim.total_profit_cost_gross,
                Claim.total_profit_cost_vat_zero,
            ).where(Claim.application_id.in_(application_ids))
        )
        for application_id, claim_type, status, gross, vat_zero_total in claim_rows:
            claims_by_application.setdefault(application_id, []).append(
                ForecastClaim(
                    claim_type=claim_type,
                    status=status,
                    gross=gross,
                    vat_zero_total=vat_zero_total,
                )
            )

        bodies_by_application: dict[int, list[PublicBodyId]] = {}
        body_rows = self.session.exec(
            select(
                ApplicationPublicBody.application_id,
                ApplicationPublicBody.public_body_id,
            ).where(ApplicationPublicBody.application_id.in_(application_ids))
        )
        for application_id, public_body_id in body_rows:
            bodies_by_application.setdefault(application_id, []).append(public_body_id)

        statement = (
            select(
                Application.application_id,
                Application.laa_reference,
                Application.status,
                ApplicationProceeding.merits_decision,
                ApplicationProceeding.certificate_end_date,
                Proceeding.substantive_cost_limitation,
                effective_date,
            )
            .select_from(Application)
            .join(
                ApplicationProceeding,
                ApplicationProceeding.application_id == Application.application_id,
            )
            .join(
                Proceeding,
                Proceeding.proceeding_id == ApplicationProceeding.proceeding_id,
            )
            .where(has_effective_date)
            .order_by(effective_date, Application.laa_reference)
            .execution_options(yield_per=COST_LIMIT_FORECAST_REPORT_BATCH_SIZE)
        )
        for (
            application_id,
            laa_reference,
            application_status,
            merits_decision,
            certificate_end_date,
            cost_limit,
            certificate_effective_date,
        ) in self.session.exec(statement):
            yield CostLimitForecastCandidate(
                application_id=application_id,
                laa_reference=laa_reference,
                application_status=application_status,
                merits_decision=merits_decision,
                certificate_end_date=certificate_end_date,
                cost_limit=cost_limit,
                certificate_effective_date=certificate_effective_date,
                claims=tuple(claims_by_application.get(application_id, ())),
                public_bodies=tuple(bodies_by_application.get(application_id, ())),
            )

    def _ogd_costs_statement(
        self, *columns: Any, decided_from: datetime, decided_before: datetime
    ):
        return (
            select(*columns)
            .select_from(ClaimPaymentExtract)
            .join(Claim, ClaimPaymentExtract.claim_id == Claim.claim_id)
            .join(
                ClaimDecision,
                and_(
                    ClaimDecision.claim_id == Claim.claim_id,
                    ClaimDecision.decision == ClaimDecisionStatus.PAY_IN_FULL,
                ),
            )
            .join(Application, Claim.application_id == Application.application_id)
            .join(Deceased, Application.deceased_id == Deceased.deceased_id)
            .where(
                ClaimDecision.created_at >= decided_from,
                ClaimDecision.created_at < decided_before,
            )
        )

    def list_auto_approved_poa_claims(
        self, start: datetime, end: datetime
    ) -> list[Claim]:
        statement = select(Claim).where(
            Claim.claim_type_id == ClaimType.PAYMENT_ON_ACCOUNT,
            Claim.status_id == ClaimStatus.PAY_IN_FULL,
            Claim.submission_date >= start,
            Claim.submission_date < end,
        )
        return list(self.session.exec(statement).all())

    def get_claim_decision_by_claim_id(self, claim_id: int) -> ClaimDecision | None:
        statement = (
            select(ClaimDecision)
            .where(ClaimDecision.claim_id == claim_id)
            .order_by(ClaimDecision.claim_decision_id.desc())
        )
        return self.session.exec(statement).first()

    def get_claim_decision_amount_by_decision_id(
        self, claim_decision_id: int
    ) -> ClaimDecisionAmount | None:
        statement = select(ClaimDecisionAmount).where(
            ClaimDecisionAmount.claim_decision_id == claim_decision_id
        )
        return self.session.exec(statement).first()

    def get_open_claims(self) -> list[Claim]:
        statement = (
            select(Claim)
            .join(Application, Claim.application_id == Application.application_id)
            .where(Claim.status_id == ClaimStatus.SUBMITTED)
            .order_by(Claim.submission_date.asc())
        )
        return list(self.session.exec(statement).all())

    def create_claim_decision(
        self,
        claim_id: int,
        decision_status: ClaimDecisionStatus,
    ) -> ClaimDecision:
        decision = ClaimDecision(
            claim_id=claim_id,
            decision=decision_status,
        )
        self.session.add(decision)
        self.session.flush()
        self.session.refresh(decision)
        logger.info(
            "Claim decision created in repository",
            extra=build_log_extra(
                event="claim_repository_decision_create_completed",
                claim_id=claim_id,
                decision_status=decision_status,
            ),
        )
        return decision

    def create_claim_decision_amount(
        self,
        claim_decision_id: int,
        profit_cost_net: Decimal | None = None,
        profit_cost_gross: Decimal | None = None,
        profit_cost_vat_zero: Decimal | None = None,
        disbursement_net: Decimal | None = None,
        disbursement_gross: Decimal | None = None,
        disbursement_vat_zero: Decimal | None = None,
    ) -> ClaimDecisionAmount:
        amount = ClaimDecisionAmount(
            claim_decision_id=claim_decision_id,
            profit_cost_net=profit_cost_net,
            profit_cost_gross=profit_cost_gross,
            profit_cost_vat_zero=profit_cost_vat_zero,
            disbursement_net=disbursement_net,
            disbursement_gross=disbursement_gross,
            disbursement_vat_zero=disbursement_vat_zero,
        )
        self.session.add(amount)
        self.session.flush()
        self.session.refresh(amount)
        logger.info(
            "Claim decision amount created in repository",
            extra=build_log_extra(
                event="claim_repository_decision_amount_create_completed",
                claim_decision_id=claim_decision_id,
            ),
        )
        return amount

    def create_payment_extract(
        self,
        claim_id: int,
        lines: list[PaymentExtractLine],
    ) -> list[ClaimPaymentExtract]:
        if not lines:
            return []
        if self.uses_provider_payment_totals():
            provider_id = self.session.exec(
                select(Provider.provider_id)
                .join(Application, Application.provider_id == Provider.provider_id)
                .join(Claim, Claim.application_id == Application.application_id)
                .where(Claim.claim_id == claim_id)
            ).one()
            self.session.execute(
                text("""
                    INSERT INTO claim_payment_extract
                        (provider_id, invoice_date, invoice_type, tax_code, invoice_amount)
                    VALUES (:provider_id, :invoice_date, :invoice_type, :tax_code, :amount)
                    ON CONFLICT (provider_id, invoice_date, invoice_type, tax_code)
                    DO UPDATE SET invoice_amount =
                        claim_payment_extract.invoice_amount + EXCLUDED.invoice_amount
                """),
                [
                    {
                        "provider_id": provider_id,
                        "invoice_date": line.invoice_date,
                        "invoice_type": line.invoice_type.name,
                        "tax_code": line.tax_code.name,
                        "amount": line.invoice_amount,
                    }
                    for line in lines
                ],
            )
            return []
        payment_extracts: list[ClaimPaymentExtract] = []
        for line in lines:
            payment_extract = ClaimPaymentExtract(
                claim_id=claim_id,
                sequence_number=line.sequence_number,
                invoice_number=line.invoice_number,
                invoice_amount=line.invoice_amount,
                invoice_date=line.invoice_date,
                invoice_type=line.invoice_type,
                tax_code=line.tax_code,
            )
            self.session.add(payment_extract)
            self.session.flush()
            self.session.refresh(payment_extract)
            logger.info(
                "Claim payment extract created in repository",
                extra=build_log_extra(
                    event="claim_repository_payment_extract_create_completed",
                    claim_id=claim_id,
                    invoice_number=line.invoice_number,
                ),
            )
            payment_extracts.append(payment_extract)
        return payment_extracts

    def create_decision_reason(
        self,
        claim_decision_id: int,
        reason_code: ReasonCode,
        justification: str | None = None,
    ) -> DecisionReason:
        reason = DecisionReason(
            claim_decision_id=claim_decision_id,
            reason_code=reason_code,
            justification=justification,
        )
        self.session.add(reason)
        self.session.flush()
        self.session.refresh(reason)
        logger.info(
            "Claim decision reason created in repository",
            extra=build_log_extra(
                event="claim_repository_decision_reason_create_completed",
                claim_decision_id=claim_decision_id,
                reason_code=reason_code,
            ),
        )
        return reason

    # --- UpdateClaimStatusPort ---

    def update_claim_status(
        self,
        claim_id: int,
        status: ClaimStatus,
    ) -> None:
        claim = self.session.get(Claim, claim_id)
        claim.status_id = status
        self.session.add(claim)
        self.session.flush()
        logger.info(
            "Claim status updated in repository",
            extra=build_log_extra(
                event="claim_repository_status_update_completed",
                claim_id=claim_id,
                status=status,
            ),
        )

    def save_uploaded_claim_evidence(
        self,
        claim_evidence: DomainClaimEvidence,
    ) -> uuid.UUID:
        claim_evidence_model = ClaimEvidenceModel(
            sds_file_name=claim_evidence.sds_file_name,
            file_name=claim_evidence.file_name,
            office_id=claim_evidence.office_id,
            file_size=claim_evidence.file_size,
        )
        self.session.add(claim_evidence_model)
        self.session.flush()
        claim_evidence_id = claim_evidence_model.claim_evidence_id
        self.session.commit()
        logger.info(
            "Claim evidence persisted",
            extra=build_log_extra(
                event="claim_repository_evidence_create_completed",
                claim_evidence_id=str(claim_evidence_id),
            ),
        )
        return claim_evidence_id

    def get_claim_evidence_by_id(
        self,
        claim_evidence_id: uuid.UUID,
    ) -> DomainClaimEvidence | None:
        claim_evidence_model = self.session.get(ClaimEvidenceModel, claim_evidence_id)
        if claim_evidence_model is None:
            return None
        is_submitted = self.session.exec(
            select(claim_evidence_is_submitted()).where(
                ClaimEvidenceModel.claim_evidence_id == claim_evidence_id
            )
        ).one()
        return DomainClaimEvidence(
            sds_file_name=claim_evidence_model.sds_file_name,
            file_name=claim_evidence_model.file_name,
            office_id=claim_evidence_model.office_id,
            file_size=claim_evidence_model.file_size,
            is_submitted=bool(is_submitted),
        )

    def delete_claim_evidence_by_id(
        self,
        claim_evidence_id: uuid.UUID,
    ) -> bool:
        claim_evidence_model = self.session.get(ClaimEvidenceModel, claim_evidence_id)
        if claim_evidence_model is None:
            logger.info(
                "Claim evidence delete requested for missing id",
                extra=build_log_extra(
                    event="claim_repository_evidence_delete_not_found",
                    claim_evidence_id=str(claim_evidence_id),
                ),
            )
            return False
        self.session.delete(claim_evidence_model)
        self.session.flush()
        self.session.commit()
        logger.info(
            "Claim evidence deleted in repository",
            extra=build_log_extra(
                event="claim_repository_evidence_delete_completed",
                claim_evidence_id=str(claim_evidence_id),
            ),
        )
        return True
