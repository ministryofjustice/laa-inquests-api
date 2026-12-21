import logging
import uuid
from collections.abc import Sequence
from mimetypes import guess_type
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
)
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse, StreamingResponse
from sqlmodel import Session

from app.adapters.application_repository_adapter import ApplicationRepositoryAdapter
from app.adapters.gov_notify import GovNotifyAdapter
from app.adapters.history_event_repository_adapter import HistoryEventRepositoryAdapter
from app.adapters.pdf_generator_adapter import PdfGeneratorAdapter
from app.adapters.provider_details_adapter import ProviderDetailsAdapter
from app.auth.rbac import Permission, require_permission_from
from app.config import Config
from app.db import get_session
from app.domain.caller import Caller
from app.domain.claim_error import ClaimErrorCode
from app.domain.constants.claim_messages import PROVIDER_OFFICE_ID_MISMATCH_MESSAGE
from app.logging_utils import build_log_extra
from app.models.application.certificate import ApplicationCertificateResponse
from app.models.application.enums import MeritsDecision
from app.models.application.index import (
    Application,
    ApplicationCreate,
    ApplicationResponse,
    ApplicationSearchResponse,
    CoronersLetterResult,
    GrantApplicationUpdate,
    ProviderOfficeResponse,
    PublicBody,
    PublicBodyResponse,
    RefuseApplicationUpdate,
    UpdateApplicationPublicBodiesRequest,
    UploadCoronersLetterResponse,
)
from app.models.audit.enums import ApplicationPageType
from app.models.claim.index import (
    ClaimByIdResponse,
    ClaimCreate,
    ClaimResponse,
    ClaimSummaryResponse,
    PayInFullClaimRequest,
    RejectClaimRequest,
)
from app.models.history.index import CreateNoteRequest, HistoryEventResponse
from app.models.validated_types import (
    ClaimReference,
    FirmCode,
    LaaReference,
    OfficeCode,
    SearchReference,
)
from app.ports.application_lookup_port import ApplicationLookupPort
from app.ports.claim.create_claim_decision_amount_port import (
    CreateClaimDecisionAmountPort,
)
from app.ports.claim.create_claim_decision_port import CreateClaimDecisionPort
from app.ports.claim.create_claim_port import CreateClaimPort
from app.ports.claim.create_decision_reason_port import CreateDecisionReasonPort
from app.ports.claim.create_payment_extract_port import CreatePaymentExtractPort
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
from app.ports.claim.update_claim_status_port import (
    UpdateClaimStatusPort,
)
from app.ports.create_application_port import CreateApplicationPort
from app.ports.create_history_event_port import CreateHistoryEventPort
from app.ports.delete_coroners_letter_port import DeleteCoronersLetterPort
from app.ports.duplicate_applications_port import DuplicateApplicationsPort
from app.ports.get_application_history_port import GetApplicationHistoryPort
from app.ports.get_application_port import GetApplicationPort
from app.ports.get_coroners_letter_port import GetCoronersLetterPort
from app.ports.get_potential_duplicate_applications_port import (
    GetPotentialDuplicateApplicationsPort,
)
from app.ports.gov_notify_port import GovNotifyPort
from app.ports.list_applications_port import ListApplicationsPort
from app.ports.list_public_bodies_port import ListPublicBodiesPort
from app.ports.pdf_generation_port import PdfGenerationPort
from app.ports.provider_details_port import ProviderDetailsPort
from app.ports.sds_port import SdsPort
from app.ports.search_application_port import SearchApplicationPort
from app.ports.update_application_public_bodies_port import ApplicationPublicBodiesPort
from app.ports.update_decision_port import ApplicationDecisionPort
from app.ports.upload_coroners_letter_port import UploadCoronersLetterPort
from app.routers.content_disposition import content_disposition
from app.routers.dependencies import (
    get_caller,
    get_claim_db_adapter,
    get_current_provider_firm_code,
    get_current_provider_office_codes,
    get_sds_port,
)
from app.routers.dependencies.auditer_permission_checker import (
    audit_and_require_permission,
)
from app.routers.dependencies.view_application_pages_audit_event_factory import (
    ViewApplicationPagesAuditEventFactory,
)
from app.use_cases.create_application import CreateApplicationUseCase
from app.use_cases.create_certificate_context import CreateCertificateContextUseCase
from app.use_cases.create_claim import CreateClaimCommand, CreateClaimUseCase
from app.use_cases.create_note import CreateNoteUseCase
from app.use_cases.delete_coroners_letter import DeleteCoronersLetterUseCase
from app.use_cases.exceptions import (
    ApplicationAssessmentConflictError,
    ApplicationNotFoundError,
    ApplicationNotGrantedError,
    ClaimAssessmentConflictError,
    ClaimNotFoundError,
    ClientAddressNotAvailableError,
    CoronersLetterDeleteError,
    CoronersLetterNotFoundError,
    CoronersLetterRetrievalError,
    CoronersLetterUploadError,
    CoronersLetterVirusDetectedError,
    InvalidClaimError,
    InvalidCoronersLetterDocumentIdError,
    InvalidFileNameError,
    ProviderDetailsRetrievalError,
    ProviderOfficeMismatchError,
    ProviderOfficeNotFoundError,
)
from app.use_cases.get_application import GetApplicationUseCase
from app.use_cases.get_application_history import GetApplicationHistoryUseCase
from app.use_cases.get_claim import GetClaimUseCase
from app.use_cases.grant_decision import GrantDecisionUseCase
from app.use_cases.identify_duplicate_applications import (
    IdentifyDuplicateApplicationsUseCase,
)
from app.use_cases.list_application_claims import ListApplicationClaimsUseCase
from app.use_cases.list_applications import ListApplicationsUseCase
from app.use_cases.list_provider_offices import ListProviderOfficesUseCase
from app.use_cases.list_public_bodies import ListPublicBodiesUseCase
from app.use_cases.pay_in_full_claim import (
    PayInFullClaimCommand,
    PayInFullClaimUseCase,
)
from app.use_cases.refuse_decision import RefuseDecisionUseCase
from app.use_cases.reject_claim import RejectClaimCommand, RejectClaimUseCase
from app.use_cases.retrieve_certificate import RetrieveCertificateUseCase
from app.use_cases.retrieve_coroners_letter import RetrieveCoronersLetterUseCase
from app.use_cases.search_application import SearchApplicationUseCase
from app.use_cases.send_grant_email import SendGrantEmailUseCase
from app.use_cases.send_grant_letter import SendGrantLetterUseCase
from app.use_cases.update_public_bodies import UpdatePublicBodiesUseCase
from app.use_cases.upload_coroners_letter import UploadCoronersLetterUseCase

router = APIRouter(
    prefix="/applications",
    tags=["Applications"],
    responses={404: {"description": "Not found"}},
)

logger = logging.getLogger(__name__)


def _route(request: Request | None) -> str | None:
    return request.url.path if request is not None else None


def _method(request: Request | None) -> str | None:
    return request.method if request is not None else None


def get_provider_details_port() -> ProviderDetailsPort:
    return ProviderDetailsAdapter(
        base_url=Config.PROVIDER_API_BASE_URL, api_key=Config.PROVIDER_API_KEY
    )


def get_gov_notify_port() -> GovNotifyPort:
    return GovNotifyAdapter(provider_details_port=get_provider_details_port())


def get_pdf_generation_port() -> PdfGenerationPort:
    return PdfGeneratorAdapter()


def get_application_db_adapter(
    session: Session = Depends(get_session),
) -> ApplicationRepositoryAdapter:
    return ApplicationRepositoryAdapter(session=session)


def get_history_event_adapter(
    session: Session = Depends(get_session),
) -> HistoryEventRepositoryAdapter:
    return HistoryEventRepositoryAdapter(session=session)


def get_get_application_use_case(
    get_application_port: GetApplicationPort = Depends(get_application_db_adapter),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
    get_potential_duplicate_applications_port: GetPotentialDuplicateApplicationsPort = Depends(
        get_application_db_adapter
    ),
) -> GetApplicationUseCase:
    return GetApplicationUseCase(
        get_application_port=get_application_port,
        provider_details_port=provider_details_port,
        get_potential_duplicate_applications_port=get_potential_duplicate_applications_port,
    )


def get_identify_duplicate_applications_use_case(
    duplicate_applications_port: DuplicateApplicationsPort = Depends(
        get_application_db_adapter
    ),
) -> IdentifyDuplicateApplicationsUseCase:
    return IdentifyDuplicateApplicationsUseCase(
        duplicate_applications_port=duplicate_applications_port
    )


def get_create_application_use_case(
    create_application_port: CreateApplicationPort = Depends(
        get_application_db_adapter
    ),
    get_coroners_letter_port: GetCoronersLetterPort = Depends(
        get_application_db_adapter
    ),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
    gov_notify_port: GovNotifyPort = Depends(get_gov_notify_port),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
    identify_duplicate_applications_use_case: IdentifyDuplicateApplicationsUseCase = Depends(
        get_identify_duplicate_applications_use_case
    ),
) -> CreateApplicationUseCase:
    return CreateApplicationUseCase(
        create_application_port=create_application_port,
        get_coroners_letter_port=get_coroners_letter_port,
        create_history_event_port=create_history_event_port,
        gov_notify_port=gov_notify_port,
        provider_details_port=provider_details_port,
        identify_duplicate_applications_use_case=identify_duplicate_applications_use_case,
    )


def get_application_history_use_case(
    get_application_history_port: GetApplicationHistoryPort = Depends(
        get_history_event_adapter
    ),
    get_application_port: GetApplicationPort = Depends(get_application_db_adapter),
) -> GetApplicationHistoryUseCase:
    return GetApplicationHistoryUseCase(
        get_application_history_port=get_application_history_port,
        get_application_port=get_application_port,
    )


def get_create_note_use_case(
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
) -> CreateNoteUseCase:
    return CreateNoteUseCase(
        application_lookup_port=application_lookup_port,
        create_history_event_port=create_history_event_port,
    )


def get_list_applications_use_case(
    list_applications_port: ListApplicationsPort = Depends(get_application_db_adapter),
) -> ListApplicationsUseCase:
    return ListApplicationsUseCase(list_applications_port=list_applications_port)


def get_list_public_bodies_use_case(
    list_public_bodies_port: ListPublicBodiesPort = Depends(get_application_db_adapter),
) -> ListPublicBodiesUseCase:
    return ListPublicBodiesUseCase(list_public_bodies_port=list_public_bodies_port)


def get_update_application_public_bodies_use_case(
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
    update_public_bodies_port: ApplicationPublicBodiesPort = Depends(
        get_application_db_adapter
    ),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
) -> UpdatePublicBodiesUseCase:
    return UpdatePublicBodiesUseCase(
        application_lookup_port=application_lookup_port,
        update_public_bodies_port=update_public_bodies_port,
        create_history_event_port=create_history_event_port,
    )


def get_list_application_claims_use_case(
    get_claims_for_application_port: GetClaimsForApplicationPort = Depends(
        get_claim_db_adapter
    ),
    get_claim_decision_port: GetClaimDecisionPort = Depends(get_claim_db_adapter),
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
) -> ListApplicationClaimsUseCase:
    return ListApplicationClaimsUseCase(
        get_claims_for_application_port=get_claims_for_application_port,
        get_claim_decision_port=get_claim_decision_port,
        application_lookup_port=application_lookup_port,
    )


def get_get_claim_use_case(
    get_claim_by_id_port: GetClaimByIdPort = Depends(get_claim_db_adapter),
    get_claim_decision_port: GetClaimDecisionPort = Depends(get_claim_db_adapter),
    get_claim_evidence_port: GetClaimEvidencePort = Depends(get_claim_db_adapter),
    get_claim_decision_amount_port: GetClaimDecisionAmountPort = Depends(
        get_claim_db_adapter
    ),
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
) -> GetClaimUseCase:
    return GetClaimUseCase(
        get_claim_by_id_port=get_claim_by_id_port,
        get_claim_decision_port=get_claim_decision_port,
        get_claim_evidence_port=get_claim_evidence_port,
        get_claim_decision_amount_port=get_claim_decision_amount_port,
        application_lookup_port=application_lookup_port,
    )


def get_create_claim_use_case(
    create_claim_port: CreateClaimPort = Depends(get_claim_db_adapter),
    create_claim_decision_port: CreateClaimDecisionPort = Depends(get_claim_db_adapter),
    create_claim_decision_amount_port: CreateClaimDecisionAmountPort = Depends(
        get_claim_db_adapter
    ),
    create_decision_reason_port: CreateDecisionReasonPort = Depends(
        get_claim_db_adapter
    ),
    update_claim_status_port: UpdateClaimStatusPort = Depends(get_claim_db_adapter),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
    get_claims_for_application_port: GetClaimsForApplicationPort = Depends(
        get_claim_db_adapter
    ),
    get_claim_decision_port: GetClaimDecisionPort = Depends(get_claim_db_adapter),
    gov_notify_port: GovNotifyPort = Depends(get_gov_notify_port),
    create_payment_extract_port: CreatePaymentExtractPort = Depends(
        get_claim_db_adapter
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> CreateClaimUseCase:
    return CreateClaimUseCase(
        create_claim_port=create_claim_port,
        application_lookup_port=application_lookup_port,
        get_claims_for_application_port=get_claims_for_application_port,
        create_history_event_port=create_history_event_port,
        gov_notify_port=gov_notify_port,
        create_claim_decision_port=create_claim_decision_port,
        create_claim_decision_amount_port=create_claim_decision_amount_port,
        create_decision_reason_port=create_decision_reason_port,
        update_claim_status_port=update_claim_status_port,
        get_claim_decision_port=get_claim_decision_port,
        create_payment_extract_port=create_payment_extract_port,
        provider_details_port=provider_details_port,
    )


def get_reject_claim_use_case(
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
    get_claim_by_id_port: GetClaimByIdPort = Depends(get_claim_db_adapter),
    create_claim_decision_port: CreateClaimDecisionPort = Depends(get_claim_db_adapter),
    create_decision_reason_port: CreateDecisionReasonPort = Depends(
        get_claim_db_adapter
    ),
    update_claim_status_port: UpdateClaimStatusPort = Depends(get_claim_db_adapter),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
    gov_notify_port: GovNotifyPort = Depends(get_gov_notify_port),
) -> RejectClaimUseCase:
    return RejectClaimUseCase(
        application_lookup_port=application_lookup_port,
        get_claim_by_id_port=get_claim_by_id_port,
        create_claim_decision_port=create_claim_decision_port,
        create_decision_reason_port=create_decision_reason_port,
        update_claim_status_port=update_claim_status_port,
        create_history_event_port=create_history_event_port,
        provider_details_port=provider_details_port,
        gov_notify_port=gov_notify_port,
    )


def get_pay_in_full_claim_use_case(
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
    get_claim_by_id_port: GetClaimByIdPort = Depends(get_claim_db_adapter),
    create_claim_decision_port: CreateClaimDecisionPort = Depends(get_claim_db_adapter),
    create_claim_decision_amount_port: CreateClaimDecisionAmountPort = Depends(
        get_claim_db_adapter
    ),
    update_claim_status_port: UpdateClaimStatusPort = Depends(get_claim_db_adapter),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
    gov_notify_port: GovNotifyPort = Depends(get_gov_notify_port),
    get_claims_for_application_port: GetClaimsForApplicationPort = Depends(
        get_claim_db_adapter
    ),
    get_payment_extracts_for_claim_port: GetPaymentExtractsForClaimPort = Depends(
        get_claim_db_adapter
    ),
    create_payment_extract_port: CreatePaymentExtractPort = Depends(
        get_claim_db_adapter
    ),
) -> PayInFullClaimUseCase:
    return PayInFullClaimUseCase(
        application_lookup_port=application_lookup_port,
        get_claim_by_id_port=get_claim_by_id_port,
        create_claim_decision_port=create_claim_decision_port,
        create_claim_decision_amount_port=create_claim_decision_amount_port,
        update_claim_status_port=update_claim_status_port,
        create_history_event_port=create_history_event_port,
        provider_details_port=provider_details_port,
        gov_notify_port=gov_notify_port,
        get_claims_for_application_port=get_claims_for_application_port,
        get_payment_extracts_for_claim_port=get_payment_extracts_for_claim_port,
        create_payment_extract_port=create_payment_extract_port,
    )


def get_search_application_use_case(
    search_application_port: SearchApplicationPort = Depends(
        get_application_db_adapter
    ),
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> SearchApplicationUseCase:
    return SearchApplicationUseCase(
        search_application_port=search_application_port,
        provider_details_port=provider_details_port,
    )


def get_list_provider_offices_use_case(
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> ListProviderOfficesUseCase:
    return ListProviderOfficesUseCase(provider_details_port=provider_details_port)


def get_make_merits_decision_use_case(
    update_decision_port: ApplicationDecisionPort = Depends(get_application_db_adapter),
    gov_notify_port: GovNotifyPort = Depends(get_gov_notify_port),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
) -> RefuseDecisionUseCase:
    return RefuseDecisionUseCase(
        application_decision_port=update_decision_port,
        gov_notify_port=gov_notify_port,
        create_history_event_port=create_history_event_port,
    )


def get_create_certificate_context_use_case(
    provider_details_port: ProviderDetailsPort = Depends(get_provider_details_port),
) -> CreateCertificateContextUseCase:
    return CreateCertificateContextUseCase(
        provider_details_port=provider_details_port,
    )


def get_retrieve_certificate_use_case(
    get_application_port: GetApplicationPort = Depends(get_application_db_adapter),
    create_certificate_context_use_case: CreateCertificateContextUseCase = Depends(
        get_create_certificate_context_use_case
    ),
) -> RetrieveCertificateUseCase:
    return RetrieveCertificateUseCase(
        get_application_port=get_application_port,
        create_certificate_context_use_case=create_certificate_context_use_case,
    )


def get_grant_decision_use_case(
    update_decision_port: ApplicationDecisionPort = Depends(get_application_db_adapter),
    gov_notify_port: GovNotifyPort = Depends(get_gov_notify_port),
    pdf_generation_port: PdfGenerationPort = Depends(get_pdf_generation_port),
    create_history_event_port: CreateHistoryEventPort = Depends(
        get_history_event_adapter
    ),
    create_certificate_context_use_case=Depends(
        get_create_certificate_context_use_case
    ),
) -> GrantDecisionUseCase:
    send_grant_email_use_case = SendGrantEmailUseCase(
        pdf_generation_port=pdf_generation_port,
        gov_notify_port=gov_notify_port,
    )
    send_grant_letter_use_case = SendGrantLetterUseCase(
        pdf_generation_port=pdf_generation_port,
        gov_notify_port=gov_notify_port,
    )
    return GrantDecisionUseCase(
        application_decision_port=update_decision_port,
        create_certificate_context_use_case=create_certificate_context_use_case,
        send_grant_email_use_case=send_grant_email_use_case,
        send_grant_letter_use_case=send_grant_letter_use_case,
        create_history_event_port=create_history_event_port,
    )


def get_upload_coroners_letter_use_case(
    sds_port: SdsPort = Depends(get_sds_port),
    upload_coroners_letter_port: UploadCoronersLetterPort = Depends(
        get_application_db_adapter
    ),
) -> UploadCoronersLetterUseCase:
    return UploadCoronersLetterUseCase(
        sds_port=sds_port,
        upload_coroners_letter_port=upload_coroners_letter_port,
    )


def get_delete_coroners_letter_use_case(
    get_coroners_letter_port: GetCoronersLetterPort = Depends(
        get_application_db_adapter
    ),
    delete_coroners_letter_port: DeleteCoronersLetterPort = Depends(
        get_application_db_adapter
    ),
    sds_port: SdsPort = Depends(get_sds_port),
) -> DeleteCoronersLetterUseCase:
    return DeleteCoronersLetterUseCase(
        get_coroners_letter_port=get_coroners_letter_port,
        delete_coroners_letter_port=delete_coroners_letter_port,
        sds_port=sds_port,
    )


@router.post(
    "/",
    response_model=ApplicationResponse,
    status_code=201,
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_CREATE))],
)
def create_application(
    request: ApplicationCreate,
    firm_code: Annotated[str, Depends(get_current_provider_firm_code)],
    user_office_codes: Annotated[
        frozenset[str], Depends(get_current_provider_office_codes)
    ],
    use_case: CreateApplicationUseCase = Depends(get_create_application_use_case),
) -> Application:
    """Creates a new application with proceedings and public bodies."""
    try:
        application = use_case.execute(request, firm_code, user_office_codes)
        return application
    except CoronersLetterNotFoundError:
        raise HTTPException(status_code=404, detail="Coroners letter not found")
    except ProviderOfficeMismatchError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except ProviderOfficeNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ProviderDetailsRetrievalError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post(
    "/upload-coroners-letter",
    response_model=UploadCoronersLetterResponse,
    status_code=201,
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_CREATE))],
)
async def upload_coroners_letter(
    user_office_codes: Annotated[
        frozenset[str], Depends(get_current_provider_office_codes)
    ],
    office_id: Annotated[
        OfficeCode,
        Form(
            description="Office uploading the letter; must be one of the user's office codes.",
        ),
    ],
    file: UploadFile = File(...),
    use_case: UploadCoronersLetterUseCase = Depends(
        get_upload_coroners_letter_use_case
    ),
    request: Request = None,
) -> UploadCoronersLetterResponse:
    """Upload a coroner's letter to document storage and return its file ID.

    The multipart body must include `office_id` alongside `file`, and the letter is
    stored against that office. Returns 403 if the office is not one of the user's
    office codes. Returns 422 if the file name is longer than 255 characters or uses
    anything other than letters a-z/A-Z, numbers, spaces and the characters `.!()_-`.
    """
    contents = await file.read()
    file_name = file.filename
    try:
        coroners_letter_id = use_case.execute(
            contents,
            file_name,
            office_id,
            user_office_codes,
        )
    except ProviderOfficeMismatchError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except InvalidFileNameError:
        raise HTTPException(status_code=422, detail="Invalid file name")
    except CoronersLetterVirusDetectedError:
        logger.warning(
            "Coroners letter upload failed virus check",
            extra=build_log_extra(
                event="coroners_letter_uploaded_failed",
                route=_route(request),
                method=_method(request),
                status_code=422,
                file_name=file_name,
            ),
        )
        raise HTTPException(status_code=422, detail="Uploaded file failed virus check")
    except CoronersLetterUploadError:
        logger.warning(
            "Coroners letter upload failed",
            extra=build_log_extra(
                event="coroners_letter_uploaded_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                file_name=file_name,
            ),
        )
        # `from None` keeps the upload error, which contains the file name, out of Sentry.
        raise HTTPException(
            status_code=500, detail="Failed to upload coroners letter"
        ) from None

    return UploadCoronersLetterResponse(
        coroners_letter_id=coroners_letter_id, coroners_letter_file_name=file_name
    )


@router.post(
    "/{laa_reference}/claim",
    response_model=ClaimResponse,
    status_code=201,
    dependencies=[Depends(require_permission_from(Permission.CLAIM_CREATE))],
)
def create_claim(
    laa_reference: LaaReference,
    request: ClaimCreate,
    firm_code: Annotated[str, Depends(get_current_provider_firm_code)],
    office_codes: Annotated[frozenset[str], Depends(get_current_provider_office_codes)],
    use_case: CreateClaimUseCase = Depends(get_create_claim_use_case),
) -> ClaimResponse:
    """Creates a new claim against an application."""
    try:
        command = CreateClaimCommand(
            laa_reference=laa_reference,
            firm_code=firm_code,
            office_codes=office_codes,
            claim_type=request.claim_type,
            poa_type=request.poa_type_id,
            net=request.total_profit_cost_net,
            gross=request.total_profit_cost_gross,
            vat_zero_total=request.total_profit_cost_vat_zero,
            claimant_id=request.claimant_id,
            claim_evidence_ids=request.claim_evidence_ids,
            inquest_outcomes=request.inquest_outcomes,
            cost_template_file_id=(
                request.claim_cost_template_file.claim_cost_template_file_id
                if request.claim_cost_template_file is not None
                else None
            ),
            cost_template_file_name=(
                request.claim_cost_template_file.claim_cost_template_file_name
                if request.claim_cost_template_file is not None
                else None
            ),
            has_counsel_been_paid=request.has_counsel_been_paid,
            has_alternative_funding=request.has_alternative_funding,
            has_recovery_costs_awarded=request.has_recovery_costs_awarded,
            financial_recovery_previous_pre_certificate_costs=(
                request.financial_recovery_previous_pre_certificate_costs
            ),
            financial_recovery_cost=request.financial_recovery_cost,
            financial_recovery_damages=request.financial_recovery_damages,
            financial_recovery_interest=request.financial_recovery_interest,
            paying_party=request.paying_party,
            number_of_counsel_instructed=request.number_of_counsel_instructed,
            last_working_date=request.last_working_date,
        )
        result = use_case.execute(command)
        response = ClaimResponse(claim_reference=result.claim.claim_reference)
        if result.rejection_reasons is not None:
            response = response.model_copy(
                update={"rejection_reasons": result.rejection_reasons}
            )
            payload = response.model_dump(by_alias=True)
        else:
            payload = response.model_dump(
                by_alias=True,
                exclude={"rejection_reasons"},
            )
        return JSONResponse(content=jsonable_encoder(payload), status_code=201)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ProviderOfficeMismatchError:
        raise HTTPException(
            status_code=403,
            detail={
                "errorCode": ClaimErrorCode.PROVIDER_OFFICE_ID_MISMATCH,
                "message": PROVIDER_OFFICE_ID_MISMATCH_MESSAGE,
            },
        )
    except InvalidClaimError as e:
        raise HTTPException(
            status_code=422, detail={"errorCode": e.code, "message": e.message}
        )


@router.post(
    "/{laa_reference}/note",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.CASE_NOTE_CREATE))],
)
def create_note(
    laa_reference: LaaReference,
    request: CreateNoteRequest,
    use_case: CreateNoteUseCase = Depends(get_create_note_use_case),
) -> Response:
    """Add a caseworker note to an application's history."""
    try:
        use_case.execute(laa_reference, request.note_text)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")

    return Response(status_code=204)


@router.get(
    "/",
    response_model=list[Application],
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_READ))],
)
async def read_all_applications(
    use_case: ListApplicationsUseCase = Depends(get_list_applications_use_case),
) -> Sequence[Application]:
    """Read all the applications currently in the database."""
    applications = use_case.execute()
    return applications


@router.get(
    "/public-bodies",
    response_model=list[PublicBodyResponse],
    dependencies=[
        Depends(
            require_permission_from(
                [Permission.APPLICATION_CREATE, Permission.APPLICATION_MANAGE]
            )
        )
    ],
)
def list_public_bodies(
    use_case: ListPublicBodiesUseCase = Depends(get_list_public_bodies_use_case),
) -> list[PublicBody]:
    public_bodies = use_case.execute()
    return public_bodies


@router.get(
    "/search",
    response_model=list[ApplicationSearchResponse],
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_SEARCH))],
)
async def search_application(
    laa_reference: SearchReference,
    firm_code: Annotated[str, Depends(get_current_provider_firm_code)],
    office_codes: Annotated[frozenset[str], Depends(get_current_provider_office_codes)],
    merits_decision: MeritsDecision | None = None,
    request: Request = None,
    use_case: SearchApplicationUseCase = Depends(get_search_application_use_case),
) -> list[ApplicationSearchResponse]:
    """Search for an application by exact LAA reference number."""
    try:
        results = use_case.execute(
            laa_reference, firm_code, office_codes, merits_decision
        )
        return results
    except ProviderDetailsRetrievalError:
        logger.warning(
            "Application search failed",
            extra=build_log_extra(
                event="application_search_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                laa_reference=laa_reference,
                firm_code=firm_code,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve firm name from provider details service",
        )


@router.get(
    "/provider-offices/{firm_id}",
    response_model=list[ProviderOfficeResponse],
    dependencies=[Depends(require_permission_from(Permission.PROVIDER_OFFICES_READ))],
)
async def list_provider_offices(
    firm_id: FirmCode,
    office_codes: Annotated[frozenset[str], Depends(get_current_provider_office_codes)],
    use_case: ListProviderOfficesUseCase = Depends(get_list_provider_offices_use_case),
    request: Request = None,
) -> list[dict]:
    try:
        provider_offices = use_case.execute(firm_id, office_codes)
        return provider_offices
    except ProviderDetailsRetrievalError:
        logger.warning(
            "Provider office lookup failed",
            extra=build_log_extra(
                event="provider_office_lookup_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                firm_id=firm_id,
            ),
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve provider offices from provider details service",
        )


@router.get(
    "/{laa_reference}",
    response_model=ApplicationResponse,
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.APPLICATION_READ,
                audit_event_factory=ViewApplicationPagesAuditEventFactory(
                    page=ApplicationPageType.OVERVIEW
                ),
            )
        )
    ],
)
async def read_application(
    laa_reference: LaaReference,
    use_case: GetApplicationUseCase = Depends(get_get_application_use_case),
) -> ApplicationResponse:
    """Get information about a given application."""
    try:
        application = use_case.execute(laa_reference)
        return application
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")


@router.get(
    "/{laa_reference}/certificate",
    response_model=ApplicationCertificateResponse,
    dependencies=[
        Depends(
            audit_and_require_permission(
                possible_permissions=Permission.CERTIFICATE_READ,
                audit_event_factory=ViewApplicationPagesAuditEventFactory(
                    page=ApplicationPageType.CERTIFICATE
                ),
            )
        )
    ],
)
def read_certificate(
    laa_reference: LaaReference,
    use_case: RetrieveCertificateUseCase = Depends(get_retrieve_certificate_use_case),
) -> ApplicationCertificateResponse:
    """Get the populated certificate context for a given application."""
    try:
        certificate = use_case.execute(laa_reference)
        return ApplicationCertificateResponse.model_validate(certificate)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ApplicationNotGrantedError:
        raise HTTPException(
            status_code=422,
            detail="Application is not granted",
        )
    except ProviderDetailsRetrievalError:
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve firm name from provider details service",
        )


@router.get(
    "/{laa_reference}/claims",
    response_model=list[ClaimSummaryResponse],
    dependencies=[Depends(require_permission_from(Permission.CLAIM_READ))],
)
def list_application_claims(
    laa_reference: LaaReference,
    assessed: bool,
    caller: Annotated[Caller, Depends(get_caller)],
    use_case: ListApplicationClaimsUseCase = Depends(
        get_list_application_claims_use_case
    ),
) -> list[ClaimSummaryResponse]:
    """List claims for an application, filtered by assessed status."""
    try:
        claims = use_case.execute(laa_reference, assessed, caller)
        return claims
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")


@router.get(
    "/{laa_reference}/claims/{claim_reference}",
    response_model=ClaimByIdResponse,
    dependencies=[Depends(require_permission_from(Permission.CLAIM_READ))],
)
def read_claim(
    laa_reference: LaaReference,
    claim_reference: ClaimReference,
    caller: Annotated[Caller, Depends(get_caller)],
    use_case: GetClaimUseCase = Depends(get_get_claim_use_case),
) -> ClaimByIdResponse:
    """Get a single claim by reference for a given application."""
    try:
        claim = use_case.execute(laa_reference, claim_reference, caller)
        return claim
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ClaimNotFoundError:
        raise HTTPException(status_code=404, detail="Claim not found")


def get_coroners_letter_use_case(
    application_lookup_port: ApplicationLookupPort = Depends(
        get_application_db_adapter
    ),
    get_coroners_letter_port: GetCoronersLetterPort = Depends(
        get_application_db_adapter
    ),
    sds_port: SdsPort = Depends(get_sds_port),
) -> RetrieveCoronersLetterUseCase:
    return RetrieveCoronersLetterUseCase(
        application_lookup_port=application_lookup_port,
        get_coroners_letter_port=get_coroners_letter_port,
        sds_port=sds_port,
    )


@router.get(
    "/{laa_reference}/coroners-letter",
    response_class=StreamingResponse,
    responses={200: {"content": {"image/png": {}}}},
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_READ))],
)
def retrieve_coroners_letter(
    laa_reference: LaaReference,
    use_case: RetrieveCoronersLetterUseCase = Depends(get_coroners_letter_use_case),
) -> StreamingResponse:
    """Stream the coroner's letter for a given application."""
    try:
        result = use_case.execute(laa_reference)
    except CoronersLetterNotFoundError:
        raise HTTPException(status_code=404, detail="Coroners letter not found")
    except InvalidCoronersLetterDocumentIdError:
        raise HTTPException(
            status_code=400,
            detail="Invalid coroners letter document id",
        )
    except CoronersLetterRetrievalError:
        raise HTTPException(
            status_code=500, detail="Failed to retrieve coroners letter"
        )

    return _stream_coroners_letter(result)


@router.get(
    "/coroners-letter/{coroners_letter_id}",
    response_class=StreamingResponse,
    responses={200: {"content": {"image/png": {}}}},
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_READ))],
)
def retrieve_coroners_letter_by_id(
    coroners_letter_id: uuid.UUID,
    use_case: RetrieveCoronersLetterUseCase = Depends(get_coroners_letter_use_case),
) -> StreamingResponse:
    """Stream a coroner's letter by its identifier."""
    try:
        result = use_case.execute_by_id(coroners_letter_id)
    except CoronersLetterNotFoundError:
        raise HTTPException(status_code=404, detail="Coroners letter not found")
    except InvalidCoronersLetterDocumentIdError:
        raise HTTPException(
            status_code=400,
            detail="Invalid coroners letter document id",
        )
    except CoronersLetterRetrievalError:
        raise HTTPException(
            status_code=500, detail="Failed to retrieve coroners letter"
        )

    return _stream_coroners_letter(result)


def _stream_coroners_letter(result: CoronersLetterResult) -> StreamingResponse:
    mime_type = guess_type(result.file_name)
    supported_mime_types = ["image/png", "image/jpeg", "image/bmp", "application/pdf"]
    if mime_type[0] not in supported_mime_types:
        raise HTTPException(
            status_code=415,
            detail="Returned file type is not supported for streaming. Supported file types are: .png, .jpg, .jpeg, .bmp, .pdf",
        )

    return StreamingResponse(
        result.content,
        media_type=mime_type[0],
        headers={
            "Content-Disposition": content_disposition("inline", result.file_name)
        },
    )


@router.get(
    "/{laa_reference}/history",
    response_model=list[HistoryEventResponse],
    dependencies=[Depends(require_permission_from(Permission.HISTORY_READ))],
)
def get_application_history(
    laa_reference: LaaReference,
    use_case: GetApplicationHistoryUseCase = Depends(get_application_history_use_case),
) -> list[HistoryEventResponse]:
    """Get the history of a given application."""
    try:
        history = use_case.execute(laa_reference)
        return history
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")


@router.patch(
    "/{laa_reference}/claims/{claim_reference}/pay-in-full",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.CLAIM_MANAGE))],
)
def pay_in_full_claim(
    laa_reference: LaaReference,
    claim_reference: ClaimReference,
    request: PayInFullClaimRequest,
    use_case: PayInFullClaimUseCase = Depends(get_pay_in_full_claim_use_case),
) -> Response:
    """Record a pay-in-full decision against a claim, with approved amounts."""
    try:
        use_case.execute(
            PayInFullClaimCommand(
                laa_reference=laa_reference,
                claim_reference=claim_reference,
                profit_cost_net=request.profit_cost_net,
                profit_cost_gross=request.profit_cost_gross,
                profit_cost_vat_zero=request.profit_cost_vat_zero,
                disbursement_net=request.disbursement_net,
                disbursement_gross=request.disbursement_gross,
                disbursement_vat_zero=request.disbursement_vat_zero,
            ),
        )
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ClaimNotFoundError:
        raise HTTPException(status_code=404, detail="Claim not found")
    except ClaimAssessmentConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except InvalidClaimError as e:
        raise HTTPException(
            status_code=422, detail={"errorCode": e.code, "message": e.message}
        )

    return Response(status_code=204)


@router.patch(
    "/{laa_reference}/claims/{claim_reference}/reject",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.CLAIM_MANAGE))],
)
def reject_claim(
    laa_reference: LaaReference,
    claim_reference: ClaimReference,
    request: RejectClaimRequest,
    use_case: RejectClaimUseCase = Depends(get_reject_claim_use_case),
) -> Response:
    """Reject a claim, recording a manual rejection decision against it."""
    try:
        use_case.execute(
            RejectClaimCommand(
                laa_reference=laa_reference,
                claim_reference=claim_reference,
                justification=request.justification,
            ),
        )
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ClaimNotFoundError:
        raise HTTPException(status_code=404, detail="Claim not found")
    except ClaimAssessmentConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))

    return Response(status_code=204)


@router.patch(
    "/{laa_reference}/grant-decision",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_MANAGE))],
)
def grant_decision(
    laa_reference: LaaReference,
    request: GrantApplicationUpdate,
    use_case: GrantDecisionUseCase = Depends(get_grant_decision_use_case),
) -> Response:
    """Grant the merits decision on the single proceeding for a given application."""
    try:
        use_case.execute(laa_reference, request)

    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ApplicationAssessmentConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))
    except ClientAddressNotAvailableError:
        raise HTTPException(
            status_code=422,
            detail="Client correspondence address is not available",
        )

    return Response(status_code=204)


@router.patch(
    "/{laa_reference}/public-bodies",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_MANAGE))],
)
def update_application_public_bodies(
    laa_reference: LaaReference,
    request: UpdateApplicationPublicBodiesRequest,
    use_case: UpdatePublicBodiesUseCase = Depends(
        get_update_application_public_bodies_use_case
    ),
) -> Response:
    """Update the public bodies associated with an application."""
    try:
        use_case.execute(laa_reference, request.public_bodies)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ApplicationNotGrantedError:
        raise HTTPException(status_code=422, detail="Application is not granted")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    return Response(status_code=204)


@router.patch(
    "/{laa_reference}/refuse-decision",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_MANAGE))],
)
def refuse_decision(
    laa_reference: LaaReference,
    request: RefuseApplicationUpdate,
    use_case: RefuseDecisionUseCase = Depends(get_make_merits_decision_use_case),
) -> Response:
    """Set the merits decision on the single proceeding for a given application."""
    try:
        use_case.execute(laa_reference, request)
    except ApplicationNotFoundError:
        raise HTTPException(status_code=404, detail="Application not found")
    except ApplicationAssessmentConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))

    return Response(status_code=204)


@router.delete(
    "/coroners-letter/{coroners_letter_id}",
    status_code=204,
    dependencies=[Depends(require_permission_from(Permission.APPLICATION_CREATE))],
)
def delete_coroners_letter(
    coroners_letter_id: uuid.UUID,
    user_office_codes: Annotated[
        frozenset[str], Depends(get_current_provider_office_codes)
    ],
    use_case: DeleteCoronersLetterUseCase = Depends(
        get_delete_coroners_letter_use_case
    ),
    request: Request = None,
) -> Response:
    """Delete an uploaded coroner's letter from document storage and the database."""
    try:
        use_case.execute(coroners_letter_id, user_office_codes)
    except CoronersLetterNotFoundError:
        logger.warning(
            "Coroners letter delete failed: not found",
            extra=build_log_extra(
                event="coroners_letter_deleted_failed",
                route=_route(request),
                method=_method(request),
                status_code=404,
                coroners_letter_id=str(coroners_letter_id),
            ),
        )
        raise HTTPException(status_code=404, detail="Coroners letter not found")
    except CoronersLetterDeleteError:
        logger.warning(
            "Coroners letter delete failed",
            extra=build_log_extra(
                event="coroners_letter_deleted_failed",
                route=_route(request),
                method=_method(request),
                status_code=500,
                coroners_letter_id=str(coroners_letter_id),
            ),
        )
        raise HTTPException(status_code=500, detail="Failed to delete coroners letter")

    return Response(status_code=204)
