from abc import ABC, abstractmethod

from app.models.application.index import Address


class ProviderDetailsPort(ABC):
    @abstractmethod
    def get_firm_name(self, firm_code: str, office_id: str) -> str | None: ...

    @abstractmethod
    def get_office_address(self, office_id: str) -> Address: ...

    @abstractmethod
    def get_firms_by_codes(self, firm_codes: list[str]) -> list[dict]: ...

    @abstractmethod
    def get_provider_offices_by_firm_code(
        self, firm_code: str, candidate_office_ids: frozenset[str]
    ) -> list[dict]: ...
