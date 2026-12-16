"""Factories for the application graph.

``build_*`` returns an unsaved instance. ``build_application()`` returns a complete graph
(client, deceased, provider, proceeding, public bodies) for tests that never touch the
database. ``create_*`` saves records and commits by default; pass ``commit=False`` to
flush only. ``create_application()`` saves a minimal application: it creates its own
provider, client and deceased, links the seeded proceeding and public bodies by id
instead of inserting new reference rows, and generates a unique ``laa_reference``.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

from sqlmodel import Session, select

from app.models.application.enums import (
    AddressSource,
    CorrespondenceRecipientType,
    MeritsDecision,
    PreviousApplicationAnswer,
)
from app.models.application.index import (
    Address,
    Application,
    ApplicationProceeding,
    ApplicationPublicBody,
    Client,
    CoronersLetter,
    Deceased,
    DuplicateApplicationRecord,
    Proceeding,
    ProceedingId,
    Provider,
    PublicBody,
    PublicBodyId,
)
from tests.constants import (
    TEST_USER_EMAIL,
    TEST_USER_FIRM_CODE,
    TEST_USER_OFFICE_ID,
)
from tests.factories._common import new_laa_reference, persist

# Distinguishes "not provided" from an explicit None.
_UNSET = object()

# Leaves a nested record out. Passing None would clear its foreign key at flush.
_OMIT = object()

_CERTIFICATE_DATE = datetime(2026, 6, 18, tzinfo=UTC)

# A persisted application belongs to the authenticated test user, so provider endpoints
# accept it. In-memory ``build_provider`` keeps its own defaults.
_TEST_USER_PROVIDER = {
    "firm_code": TEST_USER_FIRM_CODE,
    "office_id": TEST_USER_OFFICE_ID,
    "email_address": TEST_USER_EMAIL,
}

# A persisted application points at the seeded Proceeding row and has no certificate yet.
_PERSISTED_PROCEEDING = {
    "proceeding": _OMIT,
    "certificate_start_date": None,
    "certificate_issue_date": None,
    "substantive_cost_limitation_effective_date": None,
}


def build_address(**overrides) -> Address:
    defaults = {
        "address_line_1": "123 Main St",
        "address_line_2": "Apt 4B",
        "town_or_city": "London",
        "county": "Greater London",
        "postcode": "SW1A 1AA",
    }
    return Address(**(defaults | overrides))


def build_correspondence_address(**overrides) -> Address:
    defaults = {
        "address_line_1": "456 Oak Ave",
        "town_or_city": "Manchester",
        "county": "Greater Manchester",
        "postcode": "M1 1AA",
    }
    return Address(**(defaults | overrides))


def build_office_address(**overrides) -> Address:
    return build_address(**overrides)


def create_address(session: Session, *, commit: bool = True, **overrides) -> Address:
    return persist(session, build_address(**overrides), commit=commit)


def build_provider(**overrides) -> Provider:
    defaults = {
        "firm_code": "ABC123",
        "office_id": TEST_USER_OFFICE_ID,
        "email_address": "provider@example.com",
    }
    return Provider(**(defaults | overrides))


def create_provider(session: Session, *, commit: bool = True, **overrides) -> Provider:
    return persist(session, build_provider(**overrides), commit=commit)


def build_client(
    *,
    home_address=_UNSET,
    correspondence_address=_UNSET,
    correspondence_recipient_name=_UNSET,
    correspondence_recipient_type=_UNSET,
    **overrides,
) -> Client:
    """Build a client with a home and a correspondence address.

    Giving only a recipient name defaults the type to PERSON, and giving only a type
    defaults the name to "Recipient Name". Giving neither leaves both unset.
    """
    if home_address is _UNSET:
        home_address = build_address()
    if correspondence_address is _UNSET:
        correspondence_address = build_correspondence_address()

    if (
        correspondence_recipient_name is _UNSET
        and correspondence_recipient_type is _UNSET
    ):
        correspondence_recipient_name = None
        correspondence_recipient_type = None
    elif (
        correspondence_recipient_name is not _UNSET
        and correspondence_recipient_type is _UNSET
    ):
        correspondence_recipient_type = CorrespondenceRecipientType.PERSON
    elif (
        correspondence_recipient_name is _UNSET
        and correspondence_recipient_type is not _UNSET
    ):
        correspondence_recipient_name = "Recipient Name"

    defaults = {
        "client_id": 1,
        "client_first_name": "Jane",
        "client_last_name": "Doe",
        "client_last_name_at_birth": "Smith",
        "date_of_birth": "15-06-1985",
        "national_insurance_number": "AB123456C",
        "previous_application_answer": PreviousApplicationAnswer.YES,
        "prev_application_reference": "LAA-2024-001",
        "correspondence_address_source": AddressSource.USE_CLIENT_HOME_ADDRESS,
        "home_address": home_address,
        "correspondence_address": correspondence_address,
        "correspondence_recipient_type": correspondence_recipient_type,
        "correspondence_recipient_name": correspondence_recipient_name,
    }
    return Client(**(defaults | overrides))


def create_client(session: Session, *, commit: bool = True, **overrides) -> Client:
    """Persist a client with its own home address and no correspondence address."""
    if "home_address" not in overrides and "home_address_id" not in overrides:
        overrides["home_address"] = create_address(session, commit=False)
    overrides.setdefault("correspondence_address", None)
    overrides.setdefault("client_id", None)
    return persist(session, build_client(**overrides), commit=commit)


def build_deceased(**overrides) -> Deceased:
    """Build a deceased; the caller supplies ``client_id`` (or ``client``)."""
    defaults = {
        "deceased_id": 1,
        "deceased_first_name": "Robert",
        "deceased_last_name": "Johnson",
        "deceased_date_of_birth": "1950-01-01",
        "deceased_date_of_death": "2025-12-31",
        "coroners_reference": "COR-2025-123",
        "further_information": "Additional context",
        "client_relationship_to_deceased": "Son",
    }
    return Deceased(**(defaults | overrides))


def create_deceased(session: Session, *, commit: bool = True, **overrides) -> Deceased:
    overrides.setdefault("deceased_id", None)
    return persist(session, build_deceased(**overrides), commit=commit)


def build_coroners_letter(**overrides) -> CoronersLetter:
    defaults = {
        "sds_file_name": "test_sds_file.pdf",
        "file_name": "test_file.pdf",
        "office_id": TEST_USER_OFFICE_ID,
    }
    return CoronersLetter(**(defaults | overrides))


def create_coroners_letter(
    session: Session, *, commit: bool = True, **overrides
) -> CoronersLetter:
    return persist(session, build_coroners_letter(**overrides), commit=commit)


def build_proceeding(**overrides) -> Proceeding:
    """Reference data. The seeded database already has one for each ProceedingId."""
    defaults = {
        "proceeding_id": ProceedingId.IQ042,
        "proceeding_name": "Inquest into death",
        "proceeding_description": "Inquest into death",
        "matter_type": "INQUESTS",
    }
    return Proceeding(**(defaults | overrides))


def create_proceeding(
    session: Session, *, commit: bool = True, **overrides
) -> Proceeding:
    """Insert reference data. Only the database seed does this; tests use the seeded row."""
    return persist(session, build_proceeding(**overrides), commit=commit)


def build_public_body(**overrides) -> PublicBody:
    """Reference data. The seeded database already has the public bodies."""
    defaults = {
        "public_body_id": PublicBodyId.DEPARTMENT_FOR_TRANSPORT,
        "public_body_description": "Department for Transport",
    }
    return PublicBody(**(defaults | overrides))


def create_public_body(
    session: Session, *, commit: bool = True, **overrides
) -> PublicBody:
    """Insert reference data. Only the database seed does this; tests use the seeded row."""
    return persist(session, build_public_body(**overrides), commit=commit)


def build_application_proceeding(
    *, proceeding=_UNSET, **overrides
) -> ApplicationProceeding:
    if proceeding is _UNSET:
        proceeding = build_proceeding()
    defaults = {
        "proceeding_id": ProceedingId.IQ042,
        "merits_decision": MeritsDecision.SUBMITTED,
        "certificate_start_date": _CERTIFICATE_DATE,
        "certificate_issue_date": _CERTIFICATE_DATE,
        "substantive_cost_limitation_effective_date": _CERTIFICATE_DATE,
        "certificate_end_date": None,
    }
    if proceeding is not _OMIT:
        defaults["proceeding"] = proceeding
    return ApplicationProceeding(**(defaults | overrides))


def build_application_public_body(
    *, public_body=_UNSET, **overrides
) -> ApplicationPublicBody:
    if public_body is _UNSET:
        public_body = build_public_body()
    defaults = {"public_body_id": PublicBodyId.DEPARTMENT_FOR_TRANSPORT}
    if public_body is not _OMIT:
        defaults["public_body"] = public_body
    return ApplicationPublicBody(**(defaults | overrides))


def create_application_public_body(
    session: Session, *, commit: bool = True, **overrides
) -> ApplicationPublicBody:
    """Link a seeded public body to an application; pass ``application_id``."""
    overrides.setdefault("public_body", _OMIT)
    return persist(session, build_application_public_body(**overrides), commit=commit)


def build_application(
    *,
    client=_UNSET,
    deceased=_UNSET,
    provider=_UNSET,
    proceeding=_UNSET,
    public_bodies=_UNSET,
    **overrides,
) -> Application:
    """Build a complete in-memory application. Nested records can be replaced."""
    if client is _UNSET:
        client = build_client()
    if deceased is _UNSET:
        deceased = build_deceased()
    if provider is _UNSET:
        provider = build_provider()
    if proceeding is _UNSET:
        proceeding = build_application_proceeding()
    if public_bodies is _UNSET:
        public_bodies = [build_application_public_body()]

    defaults = {"laa_reference": "INQ-YYY-YYY"}
    nested = {
        "client": client,
        "deceased": deceased,
        "provider": provider,
        "proceeding": proceeding,
        "public_bodies": public_bodies,
    }
    defaults |= {name: value for name, value in nested.items() if value is not _OMIT}
    return Application(**(defaults | overrides))


def _unused_proceeding_id(session: Session) -> ProceedingId:
    """A ProceedingId that has no Proceeding row yet in this database."""
    taken = set(session.exec(select(Proceeding.proceeding_id)).all())
    for proceeding_id in ProceedingId:
        if proceeding_id not in taken:
            return proceeding_id
    raise RuntimeError("Every ProceedingId already has a Proceeding row")


def create_application(
    session: Session,
    *,
    client: Client | None = None,
    deceased: Deceased | None = None,
    provider: Provider | None = None,
    provider_overrides: dict | None = None,
    client_overrides: dict | None = None,
    deceased_overrides: dict | None = None,
    proceeding_overrides: dict | None = None,
    public_body_ids: Sequence[PublicBodyId] = (),
    substantive_cost_limitation: int | None = None,
    commit: bool = True,
    **overrides,
) -> Application:
    """Persist an application with its provider, client and deceased.

    The provider is the authenticated test user's (see ``tests/constants.py``), so
    provider endpoints accept the application. Pass an existing ``client``,
    ``deceased`` or ``provider`` to share it between applications, or customise the
    ones created through the ``*_overrides`` dicts. ``public_body_ids`` links seeded
    public bodies. ``substantive_cost_limitation`` gives the application its own
    Proceeding row with that cost limit, so a test never edits the shared seeded row.
    The remaining ``**overrides`` apply to the Application itself.
    """
    provider = provider or create_provider(
        session, commit=False, **(_TEST_USER_PROVIDER | (provider_overrides or {}))
    )
    client = client or create_client(session, commit=False, **(client_overrides or {}))
    deceased = deceased or create_deceased(
        session, commit=False, client_id=client.client_id, **(deceased_overrides or {})
    )
    proceeding_fields = _PERSISTED_PROCEEDING | (proceeding_overrides or {})
    if substantive_cost_limitation is not None:
        own_proceeding = create_proceeding(
            session,
            commit=False,
            proceeding_id=_unused_proceeding_id(session),
            substantive_cost_limitation=substantive_cost_limitation,
        )
        proceeding_fields = {"proceeding_id": own_proceeding.proceeding_id} | (
            proceeding_fields
        )
    fields = {
        "laa_reference": new_laa_reference(),
        "client_id": client.client_id,
        "deceased_id": deceased.deceased_id,
        "provider_id": provider.provider_id,
        "proceeding": build_application_proceeding(**proceeding_fields),
        "public_bodies": [
            build_application_public_body(public_body=_OMIT, public_body_id=body_id)
            for body_id in public_body_ids
        ],
    }
    # Keys, not relationships, so a shared client or deceased is not moved between
    # applications.
    application = build_application(
        client=_OMIT, deceased=_OMIT, provider=_OMIT, **(fields | overrides)
    )
    return persist(session, application, commit=commit)


def build_duplicate_application_record(**overrides) -> DuplicateApplicationRecord:
    """Link two applications as potential duplicates; pass both application ids."""
    return DuplicateApplicationRecord(**overrides)


def create_duplicate_application_record(
    session: Session, *, commit: bool = True, **overrides
) -> DuplicateApplicationRecord:
    return persist(
        session, build_duplicate_application_record(**overrides), commit=commit
    )
