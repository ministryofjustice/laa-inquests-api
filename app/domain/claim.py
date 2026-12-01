from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

from app.domain.claim_error import ClaimErrorCode, ClaimValidationError
from app.domain.claim_rejection import ClaimRejection, ClaimRejectionReason
from app.domain.claim_total import resolve_claim_total
from app.domain.constants.claim_messages import (
    ACTIVE_FINAL_BILL_EXISTS_MESSAGE,
    COST_TEMPLATE_FILE_NOT_ALLOWED_MESSAGE,
    COUNSEL_DETAILS_NOT_ALLOWED_MESSAGE,
    FINAL_BILL_DETAILS_NOT_ALLOWED_MESSAGE,
    FINAL_BILL_GROSS_MUST_BE_POSITIVE_MESSAGE,
    INQUEST_OUTCOMES_NOT_ALLOWED_MESSAGE,
    LAST_WORKING_DATE_IN_FUTURE_MESSAGE,
    MISSING_COST_TEMPLATE_FILE_MESSAGE,
    MISSING_COUNSEL_DETAILS_MESSAGE,
    MISSING_FINAL_BILL_DETAILS_MESSAGE,
    MISSING_GROSS_MESSAGE,
    MISSING_GROSS_TOTAL_FOR_BILL_MESSAGE,
    MISSING_INQUEST_OUTCOMES_MESSAGE,
    MISSING_NON_PROFIT_COST_TOTAL_MESSAGE,
    MISSING_POA_TYPE_MESSAGE,
    MISSING_TOTAL_MESSAGE,
    MIXED_VAT_MESSAGE,
    NEGATIVE_NET_MESSAGE,
    NET_GT_GROSS_MESSAGE,
    NET_TOTAL_NOT_ALLOWED_FOR_BILL_MESSAGE,
    NIL_BILL_GROSS_MUST_BE_ZERO_MESSAGE,
    POA_NOT_ALLOWED_MESSAGE,
    VAT_ZERO_TOTAL_NOT_ALLOWED_FOR_BILL_MESSAGE,
)
from app.domain.constants.claims import (
    AUTO_APPROVAL_MAX_TOTAL,
    MAX_PROFIT_COST_POA_CLAIM_COUNT,
    MIN_MONTHS_BEFORE_PROFIT_COST_POA,
)
from app.domain.date_utils import add_calendar_months
from app.models.application.enums import MeritsDecision
from app.models.application.index import Application
from app.models.claim.enums import (
    ClaimDecisionStatus,
    ClaimStatus,
    ClaimType,
    InquestOutcomeCode,
    NumberOfCounselInstructed,
    POAType,
)

INQUEST_OUTCOME_CLAIM_TYPES = frozenset({ClaimType.FINAL_BILL, ClaimType.NIL_BILL})
COST_TEMPLATE_CLAIM_TYPES = frozenset({ClaimType.FINAL_BILL})
COUNSEL_DETAIL_CLAIM_TYPES = frozenset({ClaimType.FINAL_BILL})
FINAL_BILL_CLAIM_TYPES = frozenset({ClaimType.FINAL_BILL, ClaimType.NIL_BILL})
ACTIVE_FINAL_BILL_STATUSES = frozenset({ClaimStatus.SUBMITTED, ClaimStatus.PAY_IN_FULL})


def is_claim_awaiting_assessment(status: ClaimStatus) -> bool:
    return status == ClaimStatus.SUBMITTED


def _as_utc(dt: datetime) -> datetime:
    """Treat timezone-naive datetimes as UTC for safe comparison."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


APPROVED_CLAIM_DECISIONS = frozenset(
    {ClaimDecisionStatus.GRANT, ClaimDecisionStatus.PAY_IN_FULL}
)


@dataclass(frozen=True)
class ApprovedClaimAmount:
    """A claim's latest decision and cost figures, for available-funds accounting."""

    decision: ClaimDecisionStatus | None
    gross: Decimal | None
    vat_zero_total: Decimal | None

    @property
    def is_approved(self) -> bool:
        return self.decision in APPROVED_CLAIM_DECISIONS

    @property
    def payment_amount(self) -> Decimal:
        total = resolve_claim_total(self.gross, self.vat_zero_total)
        return total if total is not None else Decimal(0)


def calculate_available_funds(
    substantive_cost_limitation: Decimal | int | None,
    claim_amounts: list[ApprovedClaimAmount],
) -> Decimal:
    """Available funds remaining = substantive cost limitation minus the total
    payment amount of claims that have been successfully approved (GRANT or
    PAY_IN_FULL). Each approved claim's payment amount is its gross figure, or
    its VAT-zero figure when no gross is present."""
    limit = Decimal(str(substantive_cost_limitation or 0))
    total_approved = sum(
        (amount.payment_amount for amount in claim_amounts if amount.is_approved),
        Decimal(0),
    )
    return limit - total_approved


@dataclass(frozen=True)
class ExistingClaimSummary:
    claim_type: ClaimType
    status: ClaimStatus
    poa_type: POAType | None
    submission_date: datetime
    net: Decimal | None
    gross: Decimal | None
    vat_zero_total: Decimal | None


@dataclass(frozen=True)
class Claim:
    claim_type: ClaimType
    poa_type: POAType | None
    net: Decimal | None
    gross: Decimal | None
    vat_zero_total: Decimal | None
    inquest_outcomes: tuple[InquestOutcomeCode, ...] = ()
    cost_template_file_id: uuid.UUID | None = None
    cost_template_file_name: str | None = None
    has_counsel_been_paid: bool | None = None
    has_alternative_funding: bool | None = None
    has_recovery_costs_awarded: bool | None = None
    financial_recovery_previous_pre_certificate_costs: Decimal | None = None
    financial_recovery_cost: Decimal | None = None
    financial_recovery_damages: Decimal | None = None
    financial_recovery_interest: Decimal | None = None
    paying_party: str | None = None
    number_of_counsel_instructed: NumberOfCounselInstructed | None = None
    last_working_date: date | None = None

    def __post_init__(self) -> None:
        self._validate_claim_type_poa_combination()
        self._validate_inquest_outcomes()
        self._validate_cost_template_file()
        self._validate_recovery_details()
        self._validate_counsel_details()

    def validate_total_claim_cost(self) -> None:
        if self.claim_type in INQUEST_OUTCOME_CLAIM_TYPES:
            self._validate_bill_totals()
            return

        self._validate_totals_consistency()

        if (
            self.claim_type == ClaimType.PAYMENT_ON_ACCOUNT
            and self.poa_type is not None
            and self.poa_type != POAType.PROFIT_COST
        ):
            self._validate_non_profit_cost_has_at_least_one_total()
            self._validate_non_profit_cost_gross_present_when_net_entered()
            self._normalize_non_profit_cost_totals()

        if self.poa_type == POAType.PROFIT_COST:
            self._validate_profit_cost()

    def validate_no_active_final_bill(
        self, existing_claims: list[ExistingClaimSummary]
    ) -> None:
        has_active_final_bill = any(
            c.claim_type in FINAL_BILL_CLAIM_TYPES
            and c.status in ACTIVE_FINAL_BILL_STATUSES
            for c in existing_claims
        )
        if has_active_final_bill:
            raise ClaimValidationError(
                ClaimErrorCode.ACTIVE_FINAL_BILL_EXISTS,
                ACTIVE_FINAL_BILL_EXISTS_MESSAGE,
            )

    def is_eligible_for_auto_approval(self, application: Application) -> bool:
        if self.claim_type != ClaimType.PAYMENT_ON_ACCOUNT:
            return False

        if resolve_claim_total(self.gross, self.vat_zero_total) is None:
            return False

        if self._exceeds_hard_poa_limit():
            return False

        if application.status == "WITHDRAWN":
            return False

        return application.overall_decision == MeritsDecision.GRANTED

    def should_auto_reject_for_max_poa_count(
        self,
        existing_claims: list[ExistingClaimSummary],
        reference_date: datetime | None = None,
    ) -> ClaimRejectionReason | None:
        if self.poa_type != POAType.PROFIT_COST:
            return None

        cutoff = (reference_date or datetime.now(UTC)) - timedelta(days=365)
        active_poas = [
            c
            for c in existing_claims
            if c.poa_type == POAType.PROFIT_COST
            and c.status
            not in (ClaimStatus.REJECTED, ClaimStatus.REJECTED_WITH_AMENDMENT)
            and _as_utc(c.submission_date) >= cutoff
        ]
        exceeds = len(active_poas) >= MAX_PROFIT_COST_POA_CLAIM_COUNT
        return ClaimRejectionReason.MAX_POA_CLAIMS_EXCEEDED if exceeds else None

    def should_auto_reject_for_limit(
        self, application: Application
    ) -> ClaimRejectionReason | None:
        if self.claim_type != ClaimType.PAYMENT_ON_ACCOUNT:
            return None

        total = resolve_claim_total(self.gross, self.vat_zero_total)
        if total is None:
            return None

        limit = self._get_substantive_cost_limit(application)
        if limit is None:
            return None

        exceeds_limit = total > limit
        return (
            ClaimRejectionReason.CLAIM_EXCEEDS_SUBSTANTIVE_COST_LIMIT
            if exceeds_limit
            else None
        )

    def exceeds_aggregate_cost_limit(
        self,
        application: Application,
        existing_claims: list[ExistingClaimSummary],
    ) -> bool:
        if self.claim_type != ClaimType.PAYMENT_ON_ACCOUNT:
            return False

        new_claim_cost = resolve_claim_total(self.gross, self.vat_zero_total)
        if new_claim_cost is None:
            return False

        limit = self._get_substantive_cost_limit(application)
        if limit is None:
            return False

        approved_claims = [
            c for c in existing_claims if c.status == ClaimStatus.PAY_IN_FULL
        ]
        existing_total = sum(
            (resolve_claim_total(c.gross, c.vat_zero_total) or Decimal(0))
            for c in approved_claims
        )
        total = existing_total + new_claim_cost
        return total > limit

    def requires_manual_review(
        self,
        application: Application,
        existing_claims: list[ExistingClaimSummary],
    ) -> bool:
        """POA claims over the hard limit or aggregating over the case cost limit
        are held for a caseworker rather than auto-rejected or auto-approved."""
        if self.claim_type != ClaimType.PAYMENT_ON_ACCOUNT:
            return False
        return self._exceeds_hard_poa_limit() or self.exceeds_aggregate_cost_limit(
            application, existing_claims
        )

    def _exceeds_hard_poa_limit(self) -> bool:
        if self.claim_type != ClaimType.PAYMENT_ON_ACCOUNT:
            return False
        total = resolve_claim_total(self.gross, self.vat_zero_total)
        return total is not None and total > AUTO_APPROVAL_MAX_TOTAL

    def should_auto_reject(
        self,
        application: Application,
        existing_claims: list[ExistingClaimSummary],
        reference_date: datetime | None = None,
    ) -> ClaimRejection:
        reasons = []

        max_poa_reason = self.should_auto_reject_for_max_poa_count(
            existing_claims, reference_date
        )
        if max_poa_reason:
            reasons.append(max_poa_reason)

        limit_reason = self.should_auto_reject_for_limit(application)
        if limit_reason:
            reasons.append(limit_reason)

        early_poa_reason = self.should_auto_reject_for_early_profit_cost_poa(
            application, reference_date
        )
        if early_poa_reason:
            reasons.append(early_poa_reason)

        return ClaimRejection(reasons=reasons)

    def should_auto_reject_for_early_profit_cost_poa(
        self,
        application: Application,
        reference_date: datetime | None = None,
    ) -> ClaimRejectionReason | None:
        if self.poa_type != POAType.PROFIT_COST:
            return None

        certificate_start_date = application.proceeding.certificate_start_date
        if certificate_start_date is None:
            return None

        submission_date = (reference_date or datetime.now(UTC)).date()
        earliest_allowed = add_calendar_months(
            certificate_start_date, MIN_MONTHS_BEFORE_PROFIT_COST_POA
        )
        return (
            ClaimRejectionReason.PROFIT_COST_POA_CLAIM_SUBMITTED_TOO_EARLY
            if submission_date < earliest_allowed
            else None
        )

    def _get_substantive_cost_limit(self, application: Application) -> Decimal | None:
        raw_limit = application.proceeding.substantive_cost_limitation
        if raw_limit is None:
            return None
        return Decimal(str(raw_limit))

    def _normalize_non_profit_cost_totals(self) -> None:
        gross = resolve_claim_total(self.gross, self.vat_zero_total)
        object.__setattr__(
            self,
            "net",
            self.net if self.net is not None else Decimal("0.00"),
        )
        object.__setattr__(
            self,
            "gross",
            gross if gross is not None else Decimal("0.00"),
        )
        object.__setattr__(
            self,
            "vat_zero_total",
            self.vat_zero_total if self.vat_zero_total is not None else Decimal("0.00"),
        )

    def _validate_non_profit_cost_has_at_least_one_total(self) -> None:
        if self.net is None and self.gross is None and self.vat_zero_total is None:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_NON_PROFIT_COST_TOTAL,
                MISSING_NON_PROFIT_COST_TOTAL_MESSAGE,
            )

    def _validate_non_profit_cost_gross_present_when_net_entered(self) -> None:
        if self.net is not None and self.gross is None:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_GROSS_TOTAL_WHEN_NET_ENTERED,
                MISSING_GROSS_MESSAGE,
            )

    def _validate_claim_type_poa_combination(self) -> None:
        if self.claim_type == ClaimType.PAYMENT_ON_ACCOUNT and self.poa_type is None:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_POA_TYPE_FOR_PAYMENT_ON_ACCOUNT,
                MISSING_POA_TYPE_MESSAGE,
            )

        if (
            self.claim_type != ClaimType.PAYMENT_ON_ACCOUNT
            and self.poa_type is not None
        ):
            raise ClaimValidationError(
                ClaimErrorCode.POA_TYPE_NOT_ALLOWED_FOR_NON_PAYMENT_ON_ACCOUNT,
                POA_NOT_ALLOWED_MESSAGE,
            )

    def _validate_inquest_outcomes(self) -> None:
        requires_inquest_outcomes = self.claim_type in INQUEST_OUTCOME_CLAIM_TYPES

        if requires_inquest_outcomes and not self.inquest_outcomes:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_INQUEST_OUTCOMES,
                MISSING_INQUEST_OUTCOMES_MESSAGE,
            )

        if not requires_inquest_outcomes and self.inquest_outcomes:
            raise ClaimValidationError(
                ClaimErrorCode.INQUEST_OUTCOMES_NOT_ALLOWED,
                INQUEST_OUTCOMES_NOT_ALLOWED_MESSAGE,
            )

    def _validate_cost_template_file(self) -> None:
        requires_cost_template_file = self.claim_type in COST_TEMPLATE_CLAIM_TYPES
        has_cost_template_file = (
            self.cost_template_file_id is not None
            and self.cost_template_file_name is not None
        )

        if requires_cost_template_file and not has_cost_template_file:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_COST_TEMPLATE_FILE,
                MISSING_COST_TEMPLATE_FILE_MESSAGE,
            )

        if not requires_cost_template_file and has_cost_template_file:
            raise ClaimValidationError(
                ClaimErrorCode.COST_TEMPLATE_FILE_NOT_ALLOWED,
                COST_TEMPLATE_FILE_NOT_ALLOWED_MESSAGE,
            )

    def _validate_recovery_details(self) -> None:
        requires_recovery_details = self.claim_type in INQUEST_OUTCOME_CLAIM_TYPES
        recovery_detail_values = (
            self.has_alternative_funding,
            self.has_recovery_costs_awarded,
            self.financial_recovery_previous_pre_certificate_costs,
            self.financial_recovery_cost,
            self.financial_recovery_damages,
            self.financial_recovery_interest,
            self.paying_party,
        )
        has_any_recovery_detail = any(
            value is not None for value in recovery_detail_values
        )
        has_all_recovery_details = all(
            value is not None for value in recovery_detail_values
        )

        if requires_recovery_details and not has_all_recovery_details:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_FINAL_BILL_DETAILS,
                MISSING_FINAL_BILL_DETAILS_MESSAGE,
            )

        if not requires_recovery_details and has_any_recovery_detail:
            raise ClaimValidationError(
                ClaimErrorCode.FINAL_BILL_DETAILS_NOT_ALLOWED,
                FINAL_BILL_DETAILS_NOT_ALLOWED_MESSAGE,
            )

    def _validate_counsel_details(self) -> None:
        requires_counsel_details = self.claim_type in COUNSEL_DETAIL_CLAIM_TYPES
        counsel_detail_values = (
            self.has_counsel_been_paid,
            self.number_of_counsel_instructed,
            self.last_working_date,
        )
        has_any_counsel_detail = any(
            value is not None for value in counsel_detail_values
        )
        has_all_counsel_details = all(
            value is not None for value in counsel_detail_values
        )

        if requires_counsel_details and not has_all_counsel_details:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_COUNSEL_DETAILS,
                MISSING_COUNSEL_DETAILS_MESSAGE,
            )

        if not requires_counsel_details and has_any_counsel_detail:
            raise ClaimValidationError(
                ClaimErrorCode.COUNSEL_DETAILS_NOT_ALLOWED,
                COUNSEL_DETAILS_NOT_ALLOWED_MESSAGE,
            )

        if (
            self.last_working_date is not None
            and self.last_working_date > datetime.now(UTC).date()
        ):
            raise ClaimValidationError(
                ClaimErrorCode.LAST_WORKING_DATE_IN_FUTURE,
                LAST_WORKING_DATE_IN_FUTURE_MESSAGE,
            )

    def _validate_profit_cost(self) -> None:
        has_vat_zero = self.vat_zero_total is not None
        has_net = self.net is not None
        has_gross = self.gross is not None

        if has_vat_zero and (has_net or has_gross):
            raise ClaimValidationError(
                ClaimErrorCode.PROFIT_COST_MIXED_VAT,
                MIXED_VAT_MESSAGE,
            )

        if not has_vat_zero and not (has_net and has_gross):
            if has_net and not has_gross:
                raise ClaimValidationError(
                    ClaimErrorCode.MISSING_GROSS_TOTAL_WHEN_NET_ENTERED,
                    MISSING_GROSS_MESSAGE,
                )
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_TOTAL_CLAIM_COST,
                MISSING_TOTAL_MESSAGE,
            )

    def _validate_bill_totals(self) -> None:
        if self.net is not None:
            raise ClaimValidationError(
                ClaimErrorCode.NET_TOTAL_NOT_ALLOWED_FOR_BILL,
                NET_TOTAL_NOT_ALLOWED_FOR_BILL_MESSAGE,
            )

        if self.vat_zero_total is not None:
            raise ClaimValidationError(
                ClaimErrorCode.VAT_ZERO_TOTAL_NOT_ALLOWED_FOR_BILL,
                VAT_ZERO_TOTAL_NOT_ALLOWED_FOR_BILL_MESSAGE,
            )

        if self.gross is None:
            raise ClaimValidationError(
                ClaimErrorCode.MISSING_GROSS_TOTAL_FOR_BILL,
                MISSING_GROSS_TOTAL_FOR_BILL_MESSAGE,
            )

        if self.claim_type == ClaimType.NIL_BILL and self.gross != 0:
            raise ClaimValidationError(
                ClaimErrorCode.NIL_BILL_GROSS_MUST_BE_ZERO,
                NIL_BILL_GROSS_MUST_BE_ZERO_MESSAGE,
            )

        if self.claim_type == ClaimType.FINAL_BILL and self.gross <= 0:
            raise ClaimValidationError(
                ClaimErrorCode.FINAL_BILL_GROSS_MUST_BE_POSITIVE,
                FINAL_BILL_GROSS_MUST_BE_POSITIVE_MESSAGE,
            )

    def _validate_totals_consistency(self) -> None:
        has_net = self.net is not None
        has_gross = self.gross is not None

        if has_net and self.net < 0:
            raise ClaimValidationError(
                ClaimErrorCode.NEGATIVE_NET_COST,
                NEGATIVE_NET_MESSAGE,
            )

        if has_net and has_gross and self.net > self.gross:
            raise ClaimValidationError(
                ClaimErrorCode.NET_TOTAL_HIGHER_THAN_GROSS_TOTAL,
                NET_GT_GROSS_MESSAGE,
            )
