import logging

from app.logging_utils import build_log_extra
from app.ports.provider_details_port import ProviderDetailsPort

logger = logging.getLogger(__name__)


class ListProviderOfficesUseCase:
    def __init__(self, provider_details_port: ProviderDetailsPort) -> None:
        self.provider_details_port = provider_details_port

    def execute(
        self, firm_code: str, candidate_office_ids: frozenset[str]
    ) -> list[dict]:
        provider_offices = self.provider_details_port.get_provider_offices_by_firm_code(
            firm_code, candidate_office_ids
        )
        logger.info(
            "Provider offices listed",
            extra=build_log_extra(
                event="provider_offices_list_completed",
                firm_id=firm_code,
                result_count=len(provider_offices),
            ),
        )
        return provider_offices
