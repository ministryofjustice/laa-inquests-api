from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest
import sentry_sdk
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport
from sqlalchemy.orm import sessionmaker
from sqlmodel import Session, SQLModel, StaticPool, create_engine, select

from app import api
from app.auth.rbac import ROLE_PERMISSIONS_MAP
from app.config import Config
from app.config.sentry import sentry_config
from app.db import get_session
from app.db.session import CustomSession
from app.models.application.enums import MeritsDecision, PreviousApplicationAnswer
from app.models.application.index import (
    Application,
    ProceedingId,
    PublicBodyId,
    SDSUploadClaimEvidenceResponse,
    SDSUploadCoronersLetterResponse,
)
from app.ports.entra_auth_port import AuthenticatedUser
from app.rate_limit import create_rate_limiter
from app.routers.applications import (
    get_gov_notify_port,
    get_pdf_generation_port,
    get_provider_details_port,
    get_sds_port,
)
from app.routers.dependencies import get_entra_auth_port
from app.routers.monitoring import get_readiness_session_factory
from tests.constants import (
    SEED_LAA_REFERENCE,
    TEST_USER_EMAIL,
    TEST_USER_FIRM_CODE,
    TEST_USER_OFFICE_ID,
)
from tests.factories import (
    build_address,
    create_application,
    create_coroners_letter,
    create_proceeding,
    create_public_body,
)

SECRET_KEY = "TEST_KEY"


def _new_engine():
    return create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )


@pytest.fixture(scope="session")
def seeded_template_db():
    """Schema and seed data built once per run; each test gets its own copy."""
    engine = _new_engine()
    test_session = sessionmaker(
        autocommit=False, autoflush=False, bind=engine, class_=CustomSession
    )
    SQLModel.metadata.create_all(engine)

    with test_session() as db_session:
        create_proceeding(
            db_session,
            proceeding_id=ProceedingId.IQ042,
            proceeding_name="A family member has died (Other)",
            proceeding_description="A family member has died (Other)",
        )
        create_public_body(
            db_session,
            public_body_id=PublicBodyId.DEPARTMENT_FOR_TRANSPORT,
            public_body_description="Department for Transport",
        )
        create_public_body(
            db_session,
            public_body_id=PublicBodyId.DEPARTMENT_OF_HEALTH_AND_SOCIAL_CARE,
            public_body_description="Department of Health and Social Care",
        )
        coroners_letter = create_coroners_letter(
            db_session, office_id=TEST_USER_OFFICE_ID
        )
        create_application(
            db_session,
            laa_reference=SEED_LAA_REFERENCE,
            coroners_letter_id=coroners_letter.coroners_letter_id,
            public_body_ids=[PublicBodyId.DEPARTMENT_FOR_TRANSPORT],
            provider_overrides={
                "firm_code": TEST_USER_FIRM_CODE,
                "office_id": TEST_USER_OFFICE_ID,
                "email_address": TEST_USER_EMAIL,
            },
            client_overrides={
                "client_first_name": "Test",
                "client_last_name": "Surname",
                "client_last_name_at_birth": None,
                "date_of_birth": "01-02-2003",
                "national_insurance_number": None,
                "previous_application_answer": PreviousApplicationAnswer.NO,
                "prev_application_reference": None,
                "home_address": build_address(
                    address_line_1="1 Example Lane",
                    address_line_2=None,
                    town_or_city="London",
                    county=None,
                    postcode="SW1A 1AA",
                ),
            },
            deceased_overrides={
                "deceased_first_name": "Test",
                "deceased_last_name": "Surname",
                "deceased_date_of_birth": "1993-02-01",
                "deceased_date_of_death": "2026-01-01",
                "coroners_reference": "COR-2025-001",
                "further_information": "Further details to be confirmed",
                "client_relationship_to_deceased": "sibling",
            },
            proceeding_overrides={"merits_decision": MeritsDecision.GRANTED},
        )

    return engine.raw_connection().driver_connection


@pytest.fixture(name="session")
def session_fixture(seeded_template_db):
    engine = _new_engine()
    raw_connection = engine.raw_connection()
    seeded_template_db.backup(raw_connection.driver_connection)
    raw_connection.close()

    test_session = sessionmaker(
        autocommit=False, autoflush=False, bind=engine, class_=CustomSession
    )
    with test_session() as db_session:
        yield db_session


@pytest.fixture
def seeded_application(session: Session) -> Application:
    """The application that every test database starts with, found by its reference."""
    return session.exec(
        select(Application).where(Application.laa_reference == SEED_LAA_REFERENCE)
    ).one()


@pytest.fixture(scope="session", autouse=True)
def unthrottled_rate_limiter():
    # One high-limit limiter for the whole run, so tests are never rate limited
    # and we don't start a background leaker thread per test.
    original = api.state.rate_limiter
    limiter = create_rate_limiter(10_000_000, Config.RATE_WINDOW_MINUTES)
    api.state.rate_limiter = limiter
    yield
    api.state.rate_limiter = original
    limiter.close()


@pytest.fixture(name="client")
def client_fixture(session: Session):
    mock_pdf_generation_port = MagicMock()
    mock_pdf_generation_port.generate_pdf.return_value = b"%PDF-1.4\n%Mock PDF content"

    mock_gov_notify_port = MagicMock()

    mock_gov_notify_port.send_application_submit_confirmation_email.return_value = None
    mock_gov_notify_port.send_application_refused_decision_email.return_value = None
    mock_gov_notify_port.send_application_granted_decision_email.return_value = None
    mock_gov_notify_port.send_claim_submit_confirmation_email.return_value = None
    mock_gov_notify_port.send_claim_rejected_decision_email.return_value = None
    mock_gov_notify_port.send_claim_final_bill_paid_decision_email.return_value = None
    mock_gov_notify_port.send_precompiled_letter.return_value = None

    def get_session_override():
        return session

    def get_provider_details_port_override():
        mock_port = MagicMock()
        mock_port.get_firm_name.return_value = "Test Firm Name"
        mock_port.get_firms_by_ids.side_effect = lambda firm_ids: [
            {"firmNumber": fid, "firmName": f"Firm {fid}"} for fid in firm_ids
        ]
        mock_port.get_office_address.return_value = build_address(
            address_line_1="Test Office Street",
            address_line_2=None,
            town_or_city="Test City",
            county=None,
            postcode="TE1 1ST",
        )
        return mock_port

    def get_gov_notify_port_override():
        return mock_gov_notify_port

    def get_pdf_generation_port_override():
        return mock_pdf_generation_port

    def get_sds_port_override():
        mock_sds = MagicMock()
        mock_sds.virus_check_coroners_letter.return_value = True
        mock_sds.save_coroners_letter.return_value = SDSUploadCoronersLetterResponse(
            sds_file_name="test-file_abc123.pdf",
            status="SUCCESS",
        )
        mock_sds.virus_check_claim_evidence.return_value = True
        mock_sds.save_claim_evidence.return_value = SDSUploadClaimEvidenceResponse(
            sds_file_name="test-claim-evidence_abc123.pdf",
            status="SUCCESS",
        )
        mock_sds.retrieve_coroners_letter.return_value = iter([b"file bytes"])
        mock_sds.retrieve_claim_evidence.return_value = iter([b"file bytes"])
        return mock_sds

    def get_entra_auth_port_override():
        mock_auth = MagicMock()

        # Pass in a Role.value (e.g. Role.PROVIDER_APPLICATION_USER.value) or Provider/Caseworker No Role
        def verify_token(
            role: str, required_scopes: set[str] | None = None
        ) -> AuthenticatedUser:
            app_roles: frozenset
            scopes: frozenset

            if role in ROLE_PERMISSIONS_MAP:
                app_roles = frozenset([role])
                scopes = frozenset(
                    ["User.Provider" if "Provider" in role else "User.Caseworker"]
                )
            elif "No Role" in role:
                app_roles = frozenset()
                scopes = frozenset(
                    ["User.Provider" if "Provider" in role else "User.Caseworker"]
                )
            else:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Could not validate credentials",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            if required_scopes and required_scopes.isdisjoint(scopes):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Insufficient permissions",
                    headers={"WWW-Authenticate": "Bearer"},
                )

            return AuthenticatedUser(
                firm_code=TEST_USER_FIRM_CODE,
                scopes=scopes,
                name="Test Name",
                app_roles=app_roles,
                office_codes=frozenset([TEST_USER_OFFICE_ID]),
            )

        def get_user_email_address(token: str) -> str:
            return TEST_USER_EMAIL

        mock_auth.verify_token.side_effect = verify_token
        mock_auth.get_user_email_address.side_effect = get_user_email_address
        return mock_auth

    api.dependency_overrides[get_session] = get_session_override
    api.dependency_overrides[get_readiness_session_factory] = lambda: (
        lambda: nullcontext(session)
    )
    api.dependency_overrides[get_provider_details_port] = (
        get_provider_details_port_override
    )
    api.dependency_overrides[get_gov_notify_port] = get_gov_notify_port_override
    api.dependency_overrides[get_pdf_generation_port] = get_pdf_generation_port_override
    api.dependency_overrides[get_sds_port] = get_sds_port_override
    api.dependency_overrides[get_entra_auth_port] = get_entra_auth_port_override

    client = TestClient(api, raise_server_exceptions=False)
    yield client
    api.dependency_overrides.clear()


@pytest.fixture
def mock_gov_notify(client):
    """Return the shared mock Gov Notify port for E2E tests."""
    return api.dependency_overrides[get_gov_notify_port]()


@pytest.fixture
def mock_entra_auth_port(client):
    """Return the shared mock entra auth port for E2E tests."""
    return api.dependency_overrides[get_entra_auth_port]()


@pytest.fixture
def mock_pdf_generation_port(client):
    """Return the shared mock PDF generation port for E2E tests."""
    return api.dependency_overrides[get_pdf_generation_port]()


@pytest.fixture
def captured_sentry_events(client):
    """Run the app with the real Sentry config and capture the events it would send."""
    events: list[dict] = []

    class CapturingTransport(Transport):
        def capture_envelope(self, envelope):
            events.extend(
                item.payload.json for item in envelope.items if item.type == "event"
            )

    # Sentry wraps the middleware stack when it is built, so rebuild it after init.
    api.middleware_stack = None
    sentry_sdk.init(
        **{
            **sentry_config,
            "dsn": "https://key@o0.ingest.sentry.io/1",
            "transport": CapturingTransport,
            "traces_sample_rate": 0,
        }
    )
    yield events
    sentry_sdk.flush()
    sentry_sdk.get_global_scope().set_client(None)
    for scope in (
        sentry_sdk.get_global_scope(),
        sentry_sdk.get_isolation_scope(),
        sentry_sdk.get_current_scope(),
    ):
        scope.clear()
    api.middleware_stack = None
