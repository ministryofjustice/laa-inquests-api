"""Factories for the application graph.

``build_*`` returns an unsaved instance. ``create_*`` saves it and commits by default;
pass ``commit=False`` to flush only.
"""

from sqlmodel import Session

from app.models.application.enums import AddressSource, MeritsDecision
from app.models.application.index import (
    Address,
    Application,
    ApplicationProceeding,
    ApplicationPublicBody,
    Client,
    CoronersLetter,
    Deceased,
    ProceedingId,
    Provider,
    PublicBodyId,
)
from tests.factories._common import new_laa_reference, persist


def build_address(**overrides) -> Address:
    defaults = {
        "address_line_1": "123 Test Street",
        "town_or_city": "Testville",
        "postcode": "TE57 1NG",
    }
    return Address(**(defaults | overrides))


def create_address(session: Session, *, commit: bool = True, **overrides) -> Address:
    return persist(session, build_address(**overrides), commit=commit)


def build_provider(**overrides) -> Provider:
    defaults = {
        "firm_code": "TEST01",
        "office_id": "0U651L",
        "email_address": "test@example.com",
    }
    return Provider(**(defaults | overrides))


def create_provider(session: Session, *, commit: bool = True, **overrides) -> Provider:
    return persist(session, build_provider(**overrides), commit=commit)


def build_client(**overrides) -> Client:
    defaults = {
        "client_first_name": "Test",
        "client_last_name": "Client",
        "date_of_birth": "1990-01-01",
        "correspondence_address_source": AddressSource.USE_CLIENT_HOME_ADDRESS,
    }
    return Client(**(defaults | overrides))


def create_client(session: Session, *, commit: bool = True, **overrides) -> Client:
    """Persist a client with its own home address unless one is given."""
    if "home_address" not in overrides and "home_address_id" not in overrides:
        overrides["home_address"] = create_address(session, commit=False)
    return persist(session, build_client(**overrides), commit=commit)


def build_deceased(**overrides) -> Deceased:
    """Build a deceased; the caller supplies ``client_id`` (or ``client``)."""
    defaults = {
        "deceased_first_name": "Dec",
        "deceased_last_name": "Eased",
        "deceased_date_of_birth": "1960-01-01",
        "deceased_date_of_death": "2026-01-01",
        "coroners_reference": "COR-TEST-001",
        "further_information": None,
        "client_relationship_to_deceased": "spouse",
    }
    return Deceased(**(defaults | overrides))


def create_deceased(session: Session, *, commit: bool = True, **overrides) -> Deceased:
    return persist(session, build_deceased(**overrides), commit=commit)


def build_coroners_letter(**overrides) -> CoronersLetter:
    defaults = {
        "sds_file_name": "test_sds_file.pdf",
        "file_name": "test_file.pdf",
        "office_id": "0U651L",
    }
    return CoronersLetter(**(defaults | overrides))


def create_coroners_letter(
    session: Session, *, commit: bool = True, **overrides
) -> CoronersLetter:
    return persist(session, build_coroners_letter(**overrides), commit=commit)


def build_application_proceeding(**overrides) -> ApplicationProceeding:
    defaults = {
        "proceeding_id": ProceedingId.IQ042,
        "merits_decision": MeritsDecision.SUBMITTED,
    }
    return ApplicationProceeding(**(defaults | overrides))


def build_application_public_body(**overrides) -> ApplicationPublicBody:
    defaults = {"public_body_id": PublicBodyId.DEPARTMENT_FOR_TRANSPORT}
    return ApplicationPublicBody(**(defaults | overrides))


def create_application_public_body(
    session: Session, *, commit: bool = True, **overrides
) -> ApplicationPublicBody:
    """Persist a public body for an application; pass ``application_id``."""
    return persist(session, build_application_public_body(**overrides), commit=commit)


def build_application(**overrides) -> Application:
    """Build an application; the caller supplies ``client_id``, ``deceased_id`` and
    ``provider_id`` (or the matching relationships)."""
    defaults = {
        "proceeding": build_application_proceeding(),
        "public_bodies": [],
        "laa_reference": new_laa_reference(),
    }
    return Application(**(defaults | overrides))


def create_application(
    session: Session,
    *,
    provider_overrides: dict | None = None,
    client_overrides: dict | None = None,
    deceased_overrides: dict | None = None,
    proceeding_overrides: dict | None = None,
    commit: bool = True,
    **overrides,
) -> Application:
    """Persist a full application with its provider, client and deceased.

    Each nested record can be customised through its ``*_overrides`` dict. The
    remaining ``**overrides`` apply to the Application itself.
    """
    provider = create_provider(session, commit=False, **(provider_overrides or {}))
    client = create_client(session, commit=False, **(client_overrides or {}))
    deceased = create_deceased(
        session, commit=False, client_id=client.client_id, **(deceased_overrides or {})
    )
    fields = {
        "client_id": client.client_id,
        "deceased_id": deceased.deceased_id,
        "provider_id": provider.provider_id,
        "proceeding": build_application_proceeding(**(proceeding_overrides or {})),
    }
    return persist(session, build_application(**(fields | overrides)), commit=commit)
