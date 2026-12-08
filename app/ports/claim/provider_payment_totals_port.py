from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class ProviderPaymentTotal:
    provider_id: int
    invoice_date: date
    invoice_type: str
    tax_code: str
    amount: Decimal


class ProviderPaymentTotalsPort(ABC):
    @abstractmethod
    def uses_provider_payment_totals(self) -> bool: ...

    @abstractmethod
    def get_provider_payment_totals(
        self, from_date: date, before_date: date
    ) -> list[ProviderPaymentTotal]: ...
