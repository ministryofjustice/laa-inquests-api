import logging
import uuid

from app.logging_utils import build_log_extra
from app.models.application.index import CoronersLetterResult
from app.ports.application_lookup_port import ApplicationLookupPort
from app.ports.get_coroners_letter_port import GetCoronersLetterPort
from app.ports.sds_port import SdsPort
from app.use_cases.exceptions import (
    CoronersLetterNotFoundError,
    CoronersLetterRetrievalError,
)

logger = logging.getLogger(__name__)


class RetrieveCoronersLetterUseCase:
    def __init__(
        self,
        application_lookup_port: ApplicationLookupPort,
        get_coroners_letter_port: GetCoronersLetterPort,
        sds_port: SdsPort,
    ) -> None:
        self.application_lookup_port = application_lookup_port
        self.get_coroners_letter_port = get_coroners_letter_port
        self.sds_port = sds_port

    def execute(self, laa_reference: str) -> CoronersLetterResult:
        application = self.application_lookup_port.get_application_by_laa_reference(
            laa_reference
        )
        if application is None or application.coroners_letter is None:
            logger.error(
                "Coroners letter retrieval failed: letter not found",
                extra=build_log_extra(
                    event="coroners_letter_retrieval_failed",
                    laa_reference=laa_reference,
                ),
            )
            raise CoronersLetterNotFoundError.safe("Could not retrieve coroners letter")
        return self._retrieve_letter(
            sds_file_name=application.coroners_letter.sds_file_name,
            file_name=application.coroners_letter.file_name,
            log_context={"laa_reference": laa_reference},
        )

    def execute_by_id(self, coroners_letter_id: uuid.UUID) -> CoronersLetterResult:
        coroners_letter = self.get_coroners_letter_port.get_coroners_letter_by_id(
            coroners_letter_id
        )
        if coroners_letter is None:
            logger.error(
                "Coroners letter retrieval failed: letter not found",
                extra=build_log_extra(
                    event="coroners_letter_retrieval_failed",
                    coroners_letter_id=str(coroners_letter_id),
                ),
            )
            raise CoronersLetterNotFoundError.safe("Could not retrieve coroners letter")
        return self._retrieve_letter(
            sds_file_name=coroners_letter.sds_file_name,
            file_name=coroners_letter.file_name,
            log_context={"coroners_letter_id": str(coroners_letter_id)},
        )

    def _retrieve_letter(
        self,
        sds_file_name: str,
        file_name: str,
        log_context: dict[str, str],
    ) -> CoronersLetterResult:
        try:
            content = self.sds_port.retrieve_coroners_letter(sds_file_name)
        except Exception as exception:
            logger.exception(
                "Coroners letter retrieval failed",
                extra=build_log_extra(
                    event="coroners_letter_retrieval_failed",
                    **log_context,
                ),
            )
            raise CoronersLetterRetrievalError.safe(
                "Failed to retrieve coroners letter"
            ) from exception

        logger.info(
            "Coroners letter retrieved",
            extra=build_log_extra(
                event="coroners_letter_retrieved",
                **log_context,
            ),
        )
        return CoronersLetterResult(
            file_name=file_name,
            content=content,
        )
