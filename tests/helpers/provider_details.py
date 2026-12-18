from unittest.mock import MagicMock

from app import api
from app.models.application.index import Address
from app.ports.provider_details_port import ProviderDetailsPort
from app.routers.applications import get_provider_details_port
from app.use_cases.exceptions import ProviderDetailsRetrievalError
from tests.factories import build_office_address


def build_mock_provider_details_port(
    *,
    firm_name: str = "Test Firm",
    office_address: Address | None = None,
) -> MagicMock:
    provider_details_port = MagicMock(spec=ProviderDetailsPort)
    provider_details_port.get_firm_name.return_value = firm_name
    provider_details_port.get_office_address.return_value = (
        office_address
        if office_address is not None
        else build_office_address(
            address_line_1="789 Office Rd",
            address_line_2="Suite 10",
            town_or_city="Leeds",
            county="West Yorkshire",
            postcode="LS1 1AA",
        )
    )
    return provider_details_port


def override_provider_details_port_with_provider_offices() -> None:
    def get_provider_details_port_override():
        mock_port = MagicMock()
        mock_port.get_provider_offices_by_firm_id.return_value = [
            {
                "office_code": "0A123A",
                "address": {
                    "address_line_1": "1 Test Street",
                    "address_line_2": "",
                    "town_or_city": "London",
                    "county": "",
                    "postcode": "SW1A 1AA",
                },
            }
        ]
        return mock_port

    api.dependency_overrides[get_provider_details_port] = (
        get_provider_details_port_override
    )


def override_provider_details_port_with_error() -> None:
    def get_provider_details_port_override_with_error():
        mock_port = MagicMock()
        mock_port.get_provider_offices_by_firm_id.side_effect = (
            ProviderDetailsRetrievalError()
        )
        return mock_port

    api.dependency_overrides[get_provider_details_port] = (
        get_provider_details_port_override_with_error
    )
