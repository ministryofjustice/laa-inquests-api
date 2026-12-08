import logging
from datetime import UTC, date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlmodel import Session

from app.adapters.application_repository_adapter import ApplicationRepositoryAdapter
from app.adapters.audit_trail_repository_adapter import AuditTrailRepositoryAdapter
from app.adapters.claim_repository_adapter import ClaimRepositoryAdapter
from app.adapters.history_event_repository_adapter import HistoryEventRepositoryAdapter
from app.auth.rbac import Permission
from app.db import get_session
from app.logging_utils import build_log_extra
from app.models.audit.enums import ReportType
from app.ports.application_backlog_port import ApplicationBacklogPort
from app.ports.audit_trail_report_port import AuditTrailReportPort
from app.ports.claim.ogd_costs_report_port import OgdCostsReportPort
from app.ports.claim.payment_extract_report_port import PaymentExtractReportPort
from app.ports.claim_backlog_port import ClaimBacklogPort
from app.ports.cost_limit_forecast_report_port import CostLimitForecastReportPort
from app.ports.decisions_report_port import DecisionsReportPort
from app.ports.provider_details_port import ProviderDetailsPort
from app.routers.applications import get_provider_details_port
from app.routers.dependencies.auditer_permission_checker import (
    audit_and_require_permission,
)
from app.routers.dependencies.report_audit_event_factory import (
    ReportAuditEventFactory,
)
from app.use_cases.exceptions import (
    InvalidDateRangeError,
    ProviderDetailsRetrievalError,
    ReportGenerationError,
)
from app.use_cases.generate_application_backlog_report import (
    GenerateApplicationBacklogReportUseCase,
)
from app.use_cases.generate_audit_trail_report import (
    GenerateAuditTrailReportUseCase,
)
from app.use_cases.generate_claim_backlog_report import (
    GenerateClaimBacklogReportUseCase,
)
from app.use_cases.generate_cost_limit_forecast_report import (
    GenerateCostLimitForecastReportUseCase,
)
from app.use_cases.generate_decisions_report import GenerateDecisionsReportUseCase
from app.use_cases.generate_ogd_costs_report import (
    MAX_OGD_COSTS_REPORT_RANGE_DAYS,
    GenerateOgdCostsReportUseCase,
)
from app.use_cases.generate_payment_extract_report import (
    MAX_REPORT_RANGE_DAYS,
    GeneratePaymentExtractReportUseCase,
)
from app.use_cases.generate_provider_payment_totals import (
    GenerateProviderPaymentTotalsUseCase,
)

router = APIRouter(
    prefix="/reports",
    tags=["Reports"],
)

logger = logging.getLogger(__name__)


def _route(request: Request | None) -> str | None:
    return request.url.path if request is not None else None


def _method(request: Request | None) -> str | None:
    return request.method if request is not None else None


def get_application_backlog_port(
    session: Session = Depends(get_session),
) -> ApplicationBacklogPort:
    return ApplicationRepositoryAdapter(session=session)


def get_generate_application_backlog_report_use_case(
    application_backlog_port: ApplicationBacklogPort = Depends(
        get_application_backlog_port
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> GenerateApplicationBacklogReportUseCase:
    return GenerateApplicationBacklogReportUseCase(
        application_backlog_port=application_backlog_port,
        provider_details_port=provider_details_port,
    )


def get_claim_backlog_port(
    session: Session = Depends(get_session),
) -> ClaimBacklogPort:
    return ClaimRepositoryAdapter(session=session)


def get_generate_claim_backlog_report_use_case(
    claim_backlog_port: ClaimBacklogPort = Depends(get_claim_backlog_port),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> GenerateClaimBacklogReportUseCase:
    return GenerateClaimBacklogReportUseCase(
        claim_backlog_port=claim_backlog_port,
        provider_details_port=provider_details_port,
    )


def get_payment_extract_report_port(
    session: Session = Depends(get_session),
) -> PaymentExtractReportPort:
    return ClaimRepositoryAdapter(session=session)


def get_generate_provider_payment_totals_use_case(
    session: Session = Depends(get_session),
) -> GenerateProviderPaymentTotalsUseCase:
    return GenerateProviderPaymentTotalsUseCase(ClaimRepositoryAdapter(session))


def get_generate_payment_extract_report_use_case(
    payment_extract_report_port: PaymentExtractReportPort = Depends(
        get_payment_extract_report_port
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> GeneratePaymentExtractReportUseCase:
    return GeneratePaymentExtractReportUseCase(
        payment_extract_report_port=payment_extract_report_port,
        provider_details_port=provider_details_port,
    )


def get_audit_trail_report_port(
    session: Session = Depends(get_session),
) -> AuditTrailReportPort:
    return AuditTrailRepositoryAdapter(session=session)


def get_generate_audit_trail_report_use_case(
    audit_trail_report_port: AuditTrailReportPort = Depends(
        get_audit_trail_report_port
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> GenerateAuditTrailReportUseCase:
    return GenerateAuditTrailReportUseCase(
        audit_trail_report_port=audit_trail_report_port,
        provider_details_port=provider_details_port,
    )


def get_decisions_report_port(
    session: Session = Depends(get_session),
) -> DecisionsReportPort:
    return HistoryEventRepositoryAdapter(session=session)


def get_generate_decisions_report_use_case(
    decisions_report_port: DecisionsReportPort = Depends(get_decisions_report_port),
) -> GenerateDecisionsReportUseCase:
    return GenerateDecisionsReportUseCase(decisions_report_port=decisions_report_port)


def get_ogd_costs_report_port(
    session: Session = Depends(get_session),
) -> OgdCostsReportPort:
    return ClaimRepositoryAdapter(session=session)


def get_generate_ogd_costs_report_use_case(
    ogd_costs_report_port: OgdCostsReportPort = Depends(get_ogd_costs_report_port),
) -> GenerateOgdCostsReportUseCase:
    return GenerateOgdCostsReportUseCase(ogd_costs_report_port=ogd_costs_report_port)


def get_cost_limit_forecast_report_port(
    session: Session = Depends(get_session),
) -> CostLimitForecastReportPort:
    return ClaimRepositoryAdapter(session=session)


def get_generate_cost_limit_forecast_report_use_case(
    report_port: CostLimitForecastReportPort = Depends(
        get_cost_limit_forecast_report_port
    ),
) -> GenerateCostLimitForecastReportUseCase:
    return GenerateCostLimitForecastReportUseCase(report_port=report_port)


@router.get(
    "/applications/backlog",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.REPORTS_APPLICATION_WORKFLOW_READ,
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.APPLICATIONS_BACKLOG
                ),
            )
        ),
    ],
)
def get_application_backlog_report(
    use_case: GenerateApplicationBacklogReportUseCase = Depends(
        get_generate_application_backlog_report_use_case
    ),
    request: Request = None,
) -> StreamingResponse:
    """Generate a CSV report of all open application cases pending assessment or decision."""
    try:
        csv_content = use_case.execute()
    except (ReportGenerationError, ProviderDetailsRetrievalError) as exc:
        logger.error(
            "Application backlog report generation failed",
            extra=build_log_extra(
                event="application_backlog_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate application backlog report: {exc}",
        )

    filename = (
        f"{datetime.now(UTC).strftime('%Y-%m-%d-%H%M%S')} - "
        "Report - IDDS Applications Backlog - OFFICIAL-SENSITIVE - LAA Use Only.csv"
    )

    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/claims/backlog",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.REPORTS_CLAIM_WORKFLOW_READ,
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.CLAIMS_BACKLOG
                ),
            )
        ),
    ],
)
def get_claim_backlog_report(
    use_case: GenerateClaimBacklogReportUseCase = Depends(
        get_generate_claim_backlog_report_use_case
    ),
    request: Request = None,
) -> StreamingResponse:
    """Generate a CSV report of all open claims pending assessment or decision."""
    try:
        csv_content = use_case.execute()
    except (ReportGenerationError, ProviderDetailsRetrievalError) as exc:
        logger.error(
            "Claim backlog report generation failed",
            extra=build_log_extra(
                event="claim_backlog_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail=f"Failed to generate claim backlog report: {exc}",
        )

    filename = f"{datetime.now(UTC).strftime('%Y-%m-%d-%H%M%S')} - Report - IDDS Claims Backlog - OFFICIAL-SENSITIVE - LAA Use Only.csv"

    return StreamingResponse(
        iter([csv_content]),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get(
    "/payment-extract",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.REPORTS_PAYMENT_READ,
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.PAYMENT_EXTRACT
                ),
            )
        ),
    ],
)
def get_payment_extract_report(
    from_date: Annotated[date, Query(alias="from")],
    to_date: Annotated[date, Query(alias="to")],
    use_case: GeneratePaymentExtractReportUseCase = Depends(
        get_generate_payment_extract_report_use_case
    ),
    request: Request = None,
    totals_use_case: GenerateProviderPaymentTotalsUseCase = Depends(
        get_generate_provider_payment_totals_use_case
    ),
) -> Response:
    """Download payment extracts, or provider totals after the rollup migration."""

    try:
        totals = totals_use_case.execute(from_date, to_date, MAX_REPORT_RANGE_DAYS)
        if totals is not None:
            return _provider_totals_download(totals)
        chunks = use_case.execute(from_date, to_date)
    except InvalidDateRangeError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid date range: {exc}",
        )
    except (
        ReportGenerationError,
        ProviderDetailsRetrievalError,
        SQLAlchemyError,
    ) as exc:
        logger.error(
            "Payment extract report generation failed",
            extra=build_log_extra(
                event="payment_extract_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to generate payment extract report",
        )
    filename = f"{datetime.now(UTC).strftime('%Y-%m-%d-%H%M%S')} - Report - IDDS Financial Payments - OFFICIAL-SENSITIVE - LAA Use Only.csv"
    return StreamingResponse(
        chunks,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _provider_totals_download(content: str) -> Response:
    return Response(
        content=content,
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename=provider-payment-totals-report-only.csv",
        },
    )


@router.get(
    "/audit-trail",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.REPORTS_AUDIT_TRAIL_READ,
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.AUDIT_TRAIL
                ),
            )
        ),
    ],
)
def get_audit_trail_report(
    from_date: Annotated[date, Query(alias="from")],
    to_date: Annotated[date, Query(alias="to")],
    use_case: GenerateAuditTrailReportUseCase = Depends(
        get_generate_audit_trail_report_use_case
    ),
    request: Request = None,
) -> Response:
    """Generate a CSV of auditable user and system activity between two dates (inclusive)."""

    try:
        csv_content = use_case.execute(from_date, to_date)
    except InvalidDateRangeError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid date range: {exc}",
        )
    except (
        ReportGenerationError,
        ProviderDetailsRetrievalError,
        SQLAlchemyError,
    ) as exc:
        logger.error(
            "Audit trail report generation failed",
            extra=build_log_extra(
                event="audit_trail_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to generate audit trail report",
        )
    filename = f"{datetime.now(UTC).strftime('%Y-%m-%d-%H%M%S')} - Report - IDDS User Audit Trail - OFFICIAL-SENSITIVE - LAA Use Only.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get(
    "/decisions",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=[
                    Permission.REPORTS_APPLICATION_WORKFLOW_READ,
                    Permission.REPORTS_CLAIM_WORKFLOW_READ,
                ],
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.DECISIONS
                ),
            )
        ),
    ],
)
def get_decisions_report(
    from_date: Annotated[date, Query(alias="from")],
    to_date: Annotated[date, Query(alias="to")],
    use_case: GenerateDecisionsReportUseCase = Depends(
        get_generate_decisions_report_use_case
    ),
    request: Request = None,
) -> Response:
    """Return a CSV of all application and claim decisions made between two dates (inclusive, UTC)."""
    try:
        csv_content = use_case.execute(from_date, to_date)
    except InvalidDateRangeError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid date range: {exc}",
        )
    except (ReportGenerationError, SQLAlchemyError) as exc:
        logger.error(
            "Decisions report generation failed",
            extra=build_log_extra(
                event="decisions_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to generate decisions report",
        )
    filename = f"{datetime.now(UTC).strftime('%Y-%m-%d')} - Report - IDDS Claim and Applications Processing - OFFICIAL-SENSITIVE - LAA Use Only.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get(
    "/ogd-costs",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.REPORTS_COSTS_READ,
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.OGD_COSTS
                ),
            )
        ),
    ],
)
def get_ogd_costs_report(
    from_date: Annotated[date, Query(alias="from")],
    to_date: Annotated[date, Query(alias="to")],
    use_case: GenerateOgdCostsReportUseCase = Depends(
        get_generate_ogd_costs_report_use_case
    ),
    request: Request = None,
    totals_use_case: GenerateProviderPaymentTotalsUseCase = Depends(
        get_generate_provider_payment_totals_use_case
    ),
) -> Response:
    """Download OGD costs, or provider totals after the rollup migration."""
    try:
        totals = totals_use_case.execute(
            from_date, to_date, MAX_OGD_COSTS_REPORT_RANGE_DAYS
        )
        if totals is not None:
            return _provider_totals_download(totals)
        csv_content = use_case.execute(from_date, to_date)
    except InvalidDateRangeError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"Invalid date range: {exc}",
        )
    except (ReportGenerationError, SQLAlchemyError) as exc:
        logger.error(
            "OGD costs report generation failed",
            extra=build_log_extra(
                event="ogd_costs_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to generate OGD costs report",
        )
    filename = f"{datetime.now(UTC).strftime('%Y-%m-%d')} - Report - IDDS OGD Costs - OFFICIAL-SENSITIVE - LAA Use Only.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get(
    "/cost-limit-forecast",
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.REPORTS_COSTS_READ,
                audit_event_factory=ReportAuditEventFactory(
                    report_type=ReportType.COST_LIMIT_FORECAST
                ),
            )
        ),
    ],
)
def get_cost_limit_forecast_report(
    use_case: GenerateCostLimitForecastReportUseCase = Depends(
        get_generate_cost_limit_forecast_report_use_case
    ),
    request: Request = None,
) -> Response:
    """Return a CSV of all live certificates with an outstanding cost limit balance."""
    try:
        csv_content = use_case.execute()
    except (ReportGenerationError, SQLAlchemyError) as exc:
        logger.error(
            "Cost limit forecast report generation failed",
            extra=build_log_extra(
                event="cost_limit_forecast_report_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                error_type=type(exc).__name__,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to generate cost limit forecast report",
        )
    filename = f"{datetime.now(UTC).strftime('%Y-%m-%d-%H%M%S')} - Report - IDDS Cost estimation and Forecasting - OFFICIAL-SENSITIVE - LAA Use Only.csv"
    return Response(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )
