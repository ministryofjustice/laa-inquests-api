import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Optional

from pydantic import BaseModel, ConfigDict, computed_field, field_validator
from pydantic import Field as PydanticField
from pydantic.alias_generators import to_camel
from sqlalchemy import Boolean, Column, Date, Index, Numeric, UniqueConstraint
from sqlmodel import Enum, Field, Relationship, SQLModel

from app.domain.claim_total import resolve_claim_total
from app.domain.constants.claims import SUBSTANTIVE_CERTIFICATE_AMOUNT
from app.domain.file_name import MAX_FILE_NAME_LENGTH, is_valid_upload_file_name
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
from app.models.validated_types import EmailAddress, OrganisationName, RejectionReason


class ClaimBase(SQLModel):
    application_id: int = Field(foreign_key="application.application_id")
    claim_reference: str = Field(unique=True, min_length=14, max_length=14)
    claim_type_id: ClaimType = Field(sa_column=Column(Enum(ClaimType)))
    status_id: ClaimStatus = Field(
        default=ClaimStatus.SUBMITTED, sa_column=Column(Enum(ClaimStatus))
    )
    submission_date: datetime = Field(default_factory=lambda: datetime.now(UTC))
    total_profit_cost_net: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    total_profit_cost_gross: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    total_profit_cost_vat_zero: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    total_funds_remaining_after_claim: Decimal = Field(
        default=Decimal(SUBSTANTIVE_CERTIFICATE_AMOUNT),
        sa_column=Column(
            Numeric(10, 2),
            nullable=False,
            server_default=str(SUBSTANTIVE_CERTIFICATE_AMOUNT),
        ),
    )
    claimant_id: str | None = None
    poa_type_id: POAType | None = Field(
        default=None, sa_column=Column(Enum(POAType), nullable=True)
    )
    has_counsel_been_paid: bool | None = Field(
        default=None, sa_column=Column(Boolean, nullable=True)
    )
    has_alternative_funding: bool | None = Field(
        default=None, sa_column=Column(Boolean, nullable=True)
    )
    has_recovery_costs_awarded: bool | None = Field(
        default=None, sa_column=Column(Boolean, nullable=True)
    )
    financial_recovery_previous_pre_certificate_costs: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    financial_recovery_cost: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    financial_recovery_damages: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    financial_recovery_interest: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    paying_party: str | None = None
    number_of_counsel_instructed: NumberOfCounselInstructed | None = Field(
        default=None,
        sa_column=Column(
            Enum(
                NumberOfCounselInstructed,
                values_callable=lambda enum: [member.value for member in enum],
            ),
            nullable=True,
        ),
    )
    last_working_date: date | None = Field(
        default=None, sa_column=Column(Date, nullable=True)
    )


class Claim(ClaimBase, table=True):
    __table_args__ = (
        Index("ix_claim_application_id", "application_id"),
        Index("ix_claim_status_id_submission_date", "status_id", "submission_date"),
        Index(
            "ix_claim_type_id_status_id_submission_date",
            "claim_type_id",
            "status_id",
            "submission_date",
        ),
    )
    claim_id: int | None = Field(default=None, primary_key=True)
    application: Application | None = Relationship(
        sa_relationship_kwargs={"uselist": False}
    )
    claim_evidence: list["ClaimEvidence"] = Relationship(back_populates="claim")
    claim_inquest_outcomes: list["ClaimInquestOutcome"] = Relationship(
        back_populates="claim",
        sa_relationship_kwargs={"cascade": "all, delete-orphan"},
    )
    claim_cost_template: Optional["ClaimCostTemplate"] = Relationship(
        back_populates="claim",
        sa_relationship_kwargs={"uselist": False, "cascade": "all, delete-orphan"},
    )

    @property
    def inquest_outcomes(self) -> list[InquestOutcomeCode]:
        return [link.inquest_outcome_id for link in self.claim_inquest_outcomes]


class ClaimCostTemplate(SQLModel, table=True):
    __tablename__ = "claim_cost_template"
    claim_cost_template_id: int | None = Field(default=None, primary_key=True)
    claim_id: int = Field(foreign_key="claim.claim_id", unique=True)
    claim_cost_template_file_id: uuid.UUID
    claim_cost_template_file_name: str
    claim: "Claim" = Relationship(back_populates="claim_cost_template")


class ClaimInquestOutcome(SQLModel, table=True):
    __tablename__ = "claim_inquest_outcome"
    claim_inquest_outcome_id: int | None = Field(default=None, primary_key=True)
    claim_id: int = Field(foreign_key="claim.claim_id")
    inquest_outcome_id: InquestOutcomeCode = Field(
        sa_column=Column(Enum(InquestOutcomeCode), nullable=False)
    )
    claim: "Claim" = Relationship(back_populates="claim_inquest_outcomes")


class ClaimDecision(SQLModel, table=True):
    __tablename__ = "claim_decision"
    __table_args__ = (Index("ix_claim_decision_claim_id", "claim_id"),)

    claim_decision_id: int | None = Field(default=None, primary_key=True)
    claim_id: int = Field(foreign_key="claim.claim_id")
    decision: ClaimDecisionStatus = Field(
        sa_column=Column(Enum(ClaimDecisionStatus), nullable=False)
    )
    created_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC), index=True
    )
    decision_reasons: list["DecisionReason"] = Relationship(
        back_populates="claim_decision"
    )


class DecisionReason(SQLModel, table=True):
    __tablename__ = "decision_reason"

    decision_reason_id: int | None = Field(default=None, primary_key=True)
    claim_decision_id: int = Field(foreign_key="claim_decision.claim_decision_id")
    reason_code: ReasonCode = Field(sa_column=Column(Enum(ReasonCode), nullable=False))
    justification: str | None = Field(default=None)
    claim_decision: ClaimDecision = Relationship(back_populates="decision_reasons")


class ClaimDecisionAmount(SQLModel, table=True):
    __tablename__ = "claim_decision_amount"

    claim_decision_amount_id: int | None = Field(default=None, primary_key=True)
    claim_decision_id: int = Field(
        foreign_key="claim_decision.claim_decision_id", unique=True
    )
    profit_cost_net: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    profit_cost_gross: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    profit_cost_vat_zero: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    disbursement_net: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    disbursement_gross: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )
    disbursement_vat_zero: Decimal | None = Field(
        default=None, sa_column=Column(Numeric(10, 2), nullable=True)
    )


class ClaimPaymentExtract(SQLModel, table=True):
    __tablename__ = "claim_payment_extract"
    __table_args__ = (
        UniqueConstraint("claim_id", "sequence_number"),
        UniqueConstraint("invoice_number"),
    )

    claim_payment_extract_id: int | None = Field(default=None, primary_key=True)
    claim_id: int = Field(foreign_key="claim.claim_id")
    sequence_number: int
    invoice_number: str
    invoice_amount: Decimal = Field(sa_column=Column(Numeric(10, 2), nullable=False))
    invoice_date: date = Field(sa_column=Column(Date, nullable=False))
    invoice_type: InvoiceTypeCode = Field(
        sa_column=Column(Enum(InvoiceTypeCode), nullable=False)
    )
    tax_code: TaxCode = Field(sa_column=Column(Enum(TaxCode), nullable=False))
    created_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC), index=True
    )


class ClaimEvidence(SQLModel, table=True):
    __tablename__ = "claim_evidence"
    claim_evidence_id: uuid.UUID = Field(
        default_factory=uuid.uuid4,
        primary_key=True,
        unique=True,
    )
    sds_file_name: str
    file_name: str
    office_id: str
    file_size: int | None = Field(default=None)
    created_at: datetime | None = Field(
        default_factory=lambda: datetime.now(UTC), index=True
    )
    claim_id: int | None = Field(default=None, foreign_key="claim.claim_id")
    claim: Optional["Claim"] = Relationship(back_populates="claim_evidence")


# REQUEST BODY -- Create
class ClaimCostTemplateFile(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
    claim_cost_template_file_id: uuid.UUID = PydanticField(
        examples=["3fa85f64-5717-4562-b3fc-2c963f66afa6"]
    )
    claim_cost_template_file_name: str = PydanticField(
        max_length=MAX_FILE_NAME_LENGTH, examples=["claim_cost_template.xlsx"]
    )

    @field_validator("claim_cost_template_file_name")
    @classmethod
    def validate_file_name(cls, value: str) -> str:
        if not is_valid_upload_file_name(value):
            raise ValueError("Invalid file name")
        return value


class ClaimCreate(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
    claim_type: ClaimType = PydanticField(
        examples=["PAYMENT_ON_ACCOUNT", "FINAL_BILL", "NIL_BILL"]
    )
    total_profit_cost_net: Decimal | None = PydanticField(
        default=None, examples=["1000.00"]
    )
    total_profit_cost_gross: Decimal | None = PydanticField(
        default=None, examples=["1200.00"]
    )
    total_profit_cost_vat_zero: Decimal | None = PydanticField(
        default=None, examples=["500.00"]
    )
    poa_type_id: POAType | None = PydanticField(default=None, examples=["PROFIT_COST"])
    claimant_id: EmailAddress = PydanticField(examples=["claimant-123@provider.co.uk"])
    claim_evidence_ids: list[uuid.UUID] | None = PydanticField(
        default=None,
        examples=[["3fa85f64-5717-4562-b3fc-2c963f66afa6"]],
    )
    inquest_outcomes: list[InquestOutcomeCode] = PydanticField(
        default_factory=list,
        examples=[["ACCIDENT_OR_MISADVENTURE"]],
    )
    claim_cost_template_file: ClaimCostTemplateFile | None = PydanticField(default=None)
    has_counsel_been_paid: bool | None = PydanticField(default=None, examples=[True])
    has_alternative_funding: bool | None = PydanticField(default=None, examples=[False])
    has_recovery_costs_awarded: bool | None = PydanticField(
        default=None, examples=[True]
    )
    financial_recovery_previous_pre_certificate_costs: Decimal | None = PydanticField(
        default=None, examples=["100.00"]
    )
    financial_recovery_cost: Decimal | None = PydanticField(
        default=None, examples=["200.00"]
    )
    financial_recovery_damages: Decimal | None = PydanticField(
        default=None, examples=["300.00"]
    )
    financial_recovery_interest: Decimal | None = PydanticField(
        default=None, examples=["50.00"]
    )
    paying_party: OrganisationName | None = PydanticField(
        default=None, examples=["Some Council"]
    )
    number_of_counsel_instructed: NumberOfCounselInstructed | None = PydanticField(
        default=None, examples=["2"]
    )
    last_working_date: date | None = PydanticField(
        default=None, examples=[date(2024, 6, 1)]
    )

    @field_validator("inquest_outcomes", mode="before")
    @classmethod
    def _parse_inquest_outcomes(cls, value: object) -> list[InquestOutcomeCode]:
        if not value:
            return []
        if not isinstance(value, list):
            raise TypeError("inquest_outcomes must be a list")
        parsed: list[InquestOutcomeCode] = []
        for item in value:
            if isinstance(item, InquestOutcomeCode):
                parsed.append(item)
            elif isinstance(item, str) and item in InquestOutcomeCode.__members__:
                parsed.append(InquestOutcomeCode[item])
            else:
                raise ValueError(f"Invalid inquest outcome: {item!r}")
        return parsed


# REQUEST BODY -- Reject
class RejectClaimRequest(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
    justification: RejectionReason = PydanticField(
        examples=["Rejected following manual review."]
    )


# REQUEST BODY -- Pay in full
class PayInFullClaimRequest(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )
    profit_cost_net: Decimal | None = PydanticField(default=None, examples=["1000.00"])
    profit_cost_gross: Decimal | None = PydanticField(
        default=None, examples=["1200.00"]
    )
    profit_cost_vat_zero: Decimal | None = PydanticField(
        default=None, examples=["500.00"]
    )
    disbursement_net: Decimal | None = PydanticField(default=None, examples=["100.00"])
    disbursement_gross: Decimal | None = PydanticField(
        default=None, examples=["120.00"]
    )
    disbursement_vat_zero: Decimal | None = PydanticField(
        default=None, examples=["50.00"]
    )

    @field_validator(
        "profit_cost_net",
        "profit_cost_gross",
        "profit_cost_vat_zero",
        "disbursement_net",
        "disbursement_gross",
        "disbursement_vat_zero",
    )
    @classmethod
    def _validate_two_decimal_places(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value.is_finite():
            exponent = value.as_tuple().exponent
            if isinstance(exponent, int) and exponent < -2:
                raise ValueError("must have no more than 2 decimal places")
        return value


# RESPONSE BODY
class ClaimResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    claim_reference: str
    rejection_reasons: list[ReasonCode] | None = None


class ClaimApplicationResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    laa_reference: str


class ClaimSummaryBase(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    claim_reference: str
    claim_type_id: ClaimType
    submission_date: datetime
    total_profit_cost_net: Decimal | None = None
    total_profit_cost_gross: Decimal | None = None
    total_profit_cost_vat_zero: Decimal | None = None
    total_funds_remaining_after_claim: Decimal
    poa_type_id: POAType | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def total_amount(self) -> Decimal | None:
        return resolve_claim_total(
            self.total_profit_cost_gross, self.total_profit_cost_vat_zero
        )


class ClaimSummaryResponse(ClaimSummaryBase):
    status_id: ClaimStatus
    claim_decision_status: ClaimDecisionStatus | None = None


class ClaimEvidenceResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    claim_evidence_id: uuid.UUID
    file_name: str
    file_size: int | None = None


class DecisionReasonResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    reason_code: ReasonCode
    justification: str | None = None


class ClaimDecisionAmountResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    profit_cost_net: Decimal | None = None
    profit_cost_gross: Decimal | None = None
    profit_cost_vat_zero: Decimal | None = None
    disbursement_net: Decimal | None = None
    disbursement_gross: Decimal | None = None
    disbursement_vat_zero: Decimal | None = None


class ClaimDecisionResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    claim_decision_id: int
    decision: ClaimDecisionStatus
    decision_reasons: list[DecisionReasonResponse] = []
    decision_amount: ClaimDecisionAmountResponse | None = None


class CostTemplateFileResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        from_attributes=True,
        populate_by_name=True,
    )
    claim_cost_template_file_id: uuid.UUID
    claim_cost_template_file_name: str
    file_size: int | None = None


class ClaimByIdResponse(ClaimSummaryBase):
    substantive_cost_limitation: int | None = None
    claim_evidence: list[ClaimEvidenceResponse] = []
    claim_decision: ClaimDecisionResponse | None = None
    inquest_outcomes: list[InquestOutcomeCode] = []
    claim_cost_template_file: CostTemplateFileResponse | None = None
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


class UploadClaimEvidenceResponse(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
    )
    claim_evidence_id: uuid.UUID
    claim_evidence_file_name: str


@dataclass
class ClaimEvidenceResult:
    file_name: str
    content: Iterator[bytes]
