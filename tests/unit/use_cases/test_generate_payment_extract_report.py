from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from unittest.mock import MagicMock

import pytest

from app.domain.payment_extract_report import (
    PaymentExtractReportSourceLine,
    PaymentLineType,
)
from app.models.claim.enums import InvoiceTypeCode, POAType, TaxCode
from app.use_cases import generate_payment_extract_report
from app.use_cases.exceptions import (
    InvalidDateRangeError,
    ProviderDetailsRetrievalError,
    ReportGenerationError,
)
from app.use_cases.generate_payment_extract_report import (
    GeneratePaymentExtractReportUseCase,
)
from tests.helpers.csv_helpers import parse_csv_fieldnames, parse_csv_rows

FROM_DATE = date(2025, 3, 1)
TO_DATE = date(2025, 3, 30)
FINAL_BILL_FEES = PaymentLineType(invoice_type=InvoiceTypeCode.FINAL_BILL_FEES)
OFFICE_ID = "9Z999Z"
PAYMENT_EXTRACT_REPORT_HEADERS = [
    "Description",
    "Invoice Amount",
    "Invoice Date",
    "Invoice Type",
    "Invoice Num",
    "Vendor Name",
    "Vendor Site Code",
    "Case Reference",
    "Client Name",
    "Tax Code",
    "Model Number",
    "Provider Case Ref No",
]


def _line(
    invoice_number: str = "INQC-AAAA-BBBB_001",
    firm_code: str = "ABC123",
    line_type: PaymentLineType = FINAL_BILL_FEES,
    office_id: str = OFFICE_ID,
    client_first_name: str | None = "FirstName",
    client_last_name: str | None = "LastName",
) -> PaymentExtractReportSourceLine:
    return PaymentExtractReportSourceLine(
        invoice_number=invoice_number,
        invoice_amount=Decimal("120.5"),
        invoice_date=date(2025, 3, 10),
        tax_code=TaxCode.GB_VAT_20,
        line_type=line_type,
        firm_code=firm_code,
        office_id=office_id,
        laa_reference="INQ-123-456",
        client_first_name=client_first_name,
        client_last_name=client_last_name,
    )


def _build_use_case(
    lines: list[PaymentExtractReportSourceLine] | None = None,
    firms: list[dict] | None = None,
) -> tuple[GeneratePaymentExtractReportUseCase, MagicMock, MagicMock]:
    lines = [] if lines is None else lines
    report_port = MagicMock()
    report_port.get_payment_extract_firm_codes.return_value = sorted(
        {line.firm_code for line in lines}
    )
    report_port.get_payment_extract_line_types.return_value = list(
        {line.line_type for line in lines}
    )
    report_port.iter_payment_extract_report_lines.return_value = iter(lines)

    provider_details_port = MagicMock()
    provider_details_port.get_firms_by_codes.return_value = (
        [{"firmNumber": "ABC123", "firmName": "Test Firm"}] if firms is None else firms
    )

    use_case = GeneratePaymentExtractReportUseCase(
        payment_extract_report_port=report_port,
        provider_details_port=provider_details_port,
    )
    return use_case, report_port, provider_details_port


def _csv(chunks) -> str:
    return "".join(chunks)


class TestGeneratePaymentExtractReportUseCase:
    def test_returns_headers_only_when_no_lines(self):
        use_case, _, _ = _build_use_case(lines=[])

        content = _csv(use_case.execute(FROM_DATE, TO_DATE))

        assert parse_csv_fieldnames(content) == PAYMENT_EXTRACT_REPORT_HEADERS
        assert parse_csv_rows(content) == []

    def test_returns_row_with_formatted_values(self):
        use_case, _, _ = _build_use_case(lines=[_line()])

        rows = parse_csv_rows(_csv(use_case.execute(FROM_DATE, TO_DATE)))

        assert rows == [
            {
                "Description": "Profit costs",
                "Invoice Amount": "120.50",
                "Invoice Date": "2025-03-10",
                "Invoice Type": "Inq Final Bill (Fees)",
                "Invoice Num": "INQC-AAAA-BBBB_001",
                "Vendor Name": "Test Firm",
                "Vendor Site Code": OFFICE_ID,
                "Case Reference": "INQ-123-456",
                "Client Name": "FirstName LastName",
                "Tax Code": "GB VAT 20%",
                "Model Number": "Profit costs",
                "Provider Case Ref No": "",
            }
        ]

    def test_neutralises_client_name_after_concatenation(self):
        use_case, _, _ = _build_use_case(
            lines=[_line(client_first_name="=HYPERLINK(", client_last_name='"x")')]
        )

        rows = parse_csv_rows(_csv(use_case.execute(FROM_DATE, TO_DATE)))

        assert rows[0]["Client Name"] == '\'=HYPERLINK( "x")'

    def test_neutralises_client_name_when_only_last_name_is_present(self):
        use_case, _, _ = _build_use_case(
            lines=[_line(client_first_name=None, client_last_name="=cmd")]
        )

        rows = parse_csv_rows(_csv(use_case.execute(FROM_DATE, TO_DATE)))

        assert rows[0]["Client Name"] == "'=cmd"

    def test_does_not_neutralise_formula_in_the_middle_of_client_name(self):
        use_case, _, _ = _build_use_case(
            lines=[_line(client_first_name="John", client_last_name="=cmd")]
        )

        rows = parse_csv_rows(_csv(use_case.execute(FROM_DATE, TO_DATE)))

        assert rows[0]["Client Name"] == "John =cmd"

    def test_uses_classification_for_each_line_type(self):
        poa_expert = PaymentLineType(
            invoice_type=InvoiceTypeCode.POA, poa_type=POAType.EXPERT_COST
        )
        use_case, _, _ = _build_use_case(
            lines=[_line("A_001"), _line("B_001", line_type=poa_expert)]
        )

        rows = parse_csv_rows(_csv(use_case.execute(FROM_DATE, TO_DATE)))

        assert [(row["Description"], row["Model Number"]) for row in rows] == [
            ("Profit costs", "Profit costs"),
            ("Expert costs", "Disbursements"),
        ]

    def test_looks_up_firm_names_once_for_distinct_firm_codes(self):
        lines = [
            _line("A_001", firm_code="ABC123"),
            _line("A_002", firm_code="ABC123"),
            _line("B_001", firm_code="XYZ789"),
        ]
        use_case, _, provider_details_port = _build_use_case(
            lines=lines,
            firms=[
                {"firmNumber": "ABC123", "firmName": "Firm A"},
                {"firmNumber": "XYZ789", "firmName": "Firm X"},
            ],
        )

        rows = parse_csv_rows(_csv(use_case.execute(FROM_DATE, TO_DATE)))

        provider_details_port.get_firms_by_codes.assert_called_once_with(
            ["ABC123", "XYZ789"]
        )
        assert [row["Vendor Name"] for row in rows] == ["Firm A", "Firm A", "Firm X"]

    def test_skips_firm_lookup_when_no_lines(self):
        use_case, _, provider_details_port = _build_use_case(lines=[])

        _csv(use_case.execute(FROM_DATE, TO_DATE))

        provider_details_port.get_firms_by_codes.assert_not_called()

    def test_raises_before_streaming_when_firm_name_missing(self):
        use_case, report_port, _ = _build_use_case(lines=[_line()], firms=[])

        with pytest.raises(ReportGenerationError):
            use_case.execute(FROM_DATE, TO_DATE)

        report_port.iter_payment_extract_report_lines.assert_not_called()

    def test_propagates_provider_details_retrieval_error(self):
        use_case, report_port, provider_details_port = _build_use_case(lines=[_line()])
        provider_details_port.get_firms_by_codes.side_effect = (
            ProviderDetailsRetrievalError()
        )

        with pytest.raises(ProviderDetailsRetrievalError):
            use_case.execute(FROM_DATE, TO_DATE)

        report_port.iter_payment_extract_report_lines.assert_not_called()

    def test_raises_before_streaming_when_line_type_unclassifiable(self):
        poa_without_type = PaymentLineType(invoice_type=InvoiceTypeCode.POA)
        use_case, report_port, _ = _build_use_case(
            lines=[_line(line_type=poa_without_type)]
        )

        with pytest.raises(ReportGenerationError):
            use_case.execute(FROM_DATE, TO_DATE)

        report_port.iter_payment_extract_report_lines.assert_not_called()

    def test_raises_from_execute_when_lines_query_fails(self):
        use_case, report_port, _ = _build_use_case(lines=[_line()])

        def failing_lines():
            raise RuntimeError("db down")
            yield

        report_port.iter_payment_extract_report_lines.return_value = failing_lines()

        with pytest.raises(RuntimeError):
            use_case.execute(FROM_DATE, TO_DATE)

    def test_queries_with_same_created_at_range_for_all_port_calls(self):
        use_case, report_port, _ = _build_use_case(lines=[_line()])

        _csv(use_case.execute(FROM_DATE, TO_DATE))

        expected = (
            datetime(2025, 3, 1, tzinfo=UTC),
            datetime(2025, 3, 31, tzinfo=UTC),
        )
        for method in (
            report_port.get_payment_extract_firm_codes,
            report_port.get_payment_extract_line_types,
            report_port.iter_payment_extract_report_lines,
        ):
            method.assert_called_once_with(*expected)

    def test_caps_created_before_at_now_when_to_date_in_future(self):
        use_case, report_port, _ = _build_use_case(lines=[])
        today = datetime.now(UTC).date()
        future = today + timedelta(days=10)

        _csv(use_case.execute(today - timedelta(days=10), future))

        created_before = report_port.get_payment_extract_firm_codes.call_args.args[1]
        assert created_before <= datetime.now(UTC)
        for method in (
            report_port.get_payment_extract_line_types,
            report_port.iter_payment_extract_report_lines,
        ):
            assert method.call_args.args[1] == created_before

    def test_yields_rows_in_chunks(self, monkeypatch):
        monkeypatch.setattr(generate_payment_extract_report, "ROWS_PER_CHUNK", 2)
        lines = [_line(f"A_{i:03d}") for i in range(5)]
        use_case, _, _ = _build_use_case(lines=lines)

        chunks = list(use_case.execute(FROM_DATE, TO_DATE))

        assert len(chunks) == 3
        rows = parse_csv_rows(_csv(chunks))
        assert [row["Invoice Num"] for row in rows] == [f"A_{i:03d}" for i in range(5)]

    def test_raises_invalid_date_range_when_from_after_to(self):
        use_case, _, _ = _build_use_case(lines=[_line()])
        FROM_DATE = date(2025, 3, 31)
        TO_DATE = date(2025, 3, 1)

        with pytest.raises(InvalidDateRangeError):
            use_case.execute(FROM_DATE, TO_DATE)

    def test_raises_invalid_date_range_when_range_exceeds_30_days(self):
        use_case, report_port, _ = _build_use_case(lines=[_line()])

        with pytest.raises(InvalidDateRangeError, match="30 days"):
            use_case.execute(date(2025, 3, 1), date(2025, 3, 31))

        report_port.get_payment_extract_firm_codes.assert_not_called()

    def test_raises_mid_stream_when_line_has_unchecked_firm(self):
        use_case, report_port, _ = _build_use_case(lines=[_line()])
        report_port.iter_payment_extract_report_lines.return_value = iter(
            [_line(), _line("B_001", firm_code="NEW999")]
        )

        chunks = use_case.execute(FROM_DATE, TO_DATE)

        with pytest.raises(ReportGenerationError):
            _csv(chunks)
