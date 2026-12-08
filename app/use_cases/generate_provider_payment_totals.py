from csv import writer
from datetime import date
from io import StringIO

from app.ports.claim.provider_payment_totals_port import ProviderPaymentTotalsPort
from app.use_cases.report_date_range import resolve_report_window


class GenerateProviderPaymentTotalsUseCase:
    def __init__(self, totals_port: ProviderPaymentTotalsPort) -> None:
        self.totals_port = totals_port

    def execute(self, from_date: date, to_date: date, max_days: int) -> str | None:
        if not self.totals_port.uses_provider_payment_totals():
            return None
        start, end = resolve_report_window(from_date, to_date, max_days)
        totals = self.totals_port.get_provider_payment_totals(start.date(), end.date())
        buffer = StringIO()
        csv = writer(buffer)
        csv.writerow(
            (
                "provider_id",
                "invoice_date",
                "invoice_type",
                "tax_code",
                "provider_total_gbp",
            )
        )
        for total in totals:
            csv.writerow(
                (
                    total.provider_id,
                    total.invoice_date.isoformat(),
                    total.invoice_type,
                    total.tax_code,
                    f"{total.amount:.2f}",
                )
            )
        return buffer.getvalue()
