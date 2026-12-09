import faulthandler
from contextlib import nullcontext
from unittest.mock import MagicMock

import pytest
import sentry_sdk
from fastapi import HTTPException, status
from fastapi.testclient import TestClient
from sentry_sdk.transport import Transport
from sqlalchemy.orm import sessionmaker
from sqlmodel import Session, SQLModel, StaticPool, create_engine

from app import api
from app.auth.rbac import ROLE_PERMISSIONS_MAP
from app.config import Config
from app.config.sentry import sentry_config
from app.db import get_session
from app.db.session import CustomSession
from app.models.application.enums import MeritsDecision
from app.models.application.index import (
    Address,
    Application,
    ApplicationProceeding,
    ApplicationPublicBody,
    Client,
    CoronersLetter,
    Deceased,
    Proceeding,
    ProceedingId,
    Provider,
    PublicBody,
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

SECRET_KEY = "TEST_KEY"


# Pytest diagnostics for tests that fail to shutdown in a timely manner
_FAULTHANDLER_LOG = open("faulthandler.log", "w")  # noqa: SIM115


def pytest_sessionfinish(session, exitstatus):
    faulthandler.dump_traceback_later(120, exit=True, file=_FAULTHANDLER_LOG)


# def _report_shutdown_hang() -> None:
#     main = threading.main_thread()
#     threads = threading.enumerate()
#     lines = [f"=== SHUTDOWN HANG: {len(threads)} threads alive ==="]
#     lines += [
#         f"NON-DAEMON thread blocking exit: {t.name}"
#         for t in threads
#         if not t.daemon and t is not main
#     ]
#     lines.append("--- main thread stack ---")
#     lines += traceback.format_stack(sys._current_frames()[main.ident])
#     sys.stderr.write("\n".join(lines) + "\n")
#     sys.stderr.flush()
#     os._exit(1)


# def pytest_sessionfinish(session, exitstatus):
#     timer = threading.Timer(120, _report_shutdown_hang)
#     timer.daemon = True
#     timer.start()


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
        db_session.add(
            Proceeding(
                proceeding_id=ProceedingId.IQ042,
                proceeding_name="A family member has died (Other)",
                proceeding_description="A family member has died (Other)",
            )
        )
        db_session.commit()
        application_proceeding = ApplicationProceeding(
            proceeding_id=ProceedingId.IQ042,
            merits_decision=MeritsDecision.GRANTED,
        )

        new_public_body = PublicBody(
            public_body_id=PublicBodyId.DEPARTMENT_FOR_TRANSPORT,
            public_body_description="Department for Transport",
        )
        db_session.add(new_public_body)
        new_public_body_2 = PublicBody(
            public_body_id=PublicBodyId.DEPARTMENT_OF_HEALTH_AND_SOCIAL_CARE,
            public_body_description="Department of Health and Social Care",
        )
        db_session.add(new_public_body_2)
        db_session.commit()
        application_public_bodies = [
            ApplicationPublicBody(public_body_id=PublicBodyId.DEPARTMENT_FOR_TRANSPORT)
        ]
        home_address = Address(
            address_line_1="1 Example Lane",
            town_or_city="London",
            postcode="SW1A 1AA",
        )
        db_session.add(home_address)
        db_session.commit()
        db_session.refresh(home_address)
        new_client = Client(
            client_first_name="Test",
            client_last_name="Surname",
            date_of_birth="01-02-2003",
            correspondence_address_source="USE_CLIENT_HOME_ADDRESS",
            correspondence_address_id=None,
            home_address_id=home_address.address_id,
        )
        db_session.add(new_client)
        db_session.commit()
        db_session.refresh(new_client)

        new_deceased = Deceased(
            client_id=new_client.client_id,
            deceased_first_name="Test",
            deceased_last_name="Surname",
            deceased_date_of_birth="1993-02-01",
            deceased_date_of_death="2026-01-01",
            coroners_reference="COR-2025-001",
            further_information="Further details to be confirmed",
            client_relationship_to_deceased="sibling",
        )

        db_session.add(new_deceased)
        db_session.commit()
        db_session.refresh(new_deceased)

        new_provider = Provider(
            firm_code="0A123B", office_id="0U651L", email_address="test@example.com"
        )
        db_session.add(new_provider)
        db_session.commit()
        db_session.refresh(new_provider)

        new_application = Application(
            proceeding=application_proceeding,
            client_id=new_client.client_id,
            deceased_id=new_deceased.deceased_id,
            public_bodies=application_public_bodies,
            provider_id=new_provider.provider_id,
            laa_reference="INQ-123-456",
        )

        coroners_letter = CoronersLetter(
            sds_file_name="test_sds_file.pdf",
            file_name="test_file.pdf",
            office_id=new_provider.office_id,
        )

        db_session.add(coroners_letter)
        db_session.commit()
        db_session.refresh(coroners_letter)

        new_application.coroners_letter_id = coroners_letter.coroners_letter_id

        db_session.add(new_application)
        db_session.commit()
        db_session.refresh(new_application)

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


@pytest.fixture(autouse=True)
def fresh_rate_limiter():
    # `api` is a module-level app, so without this the in-memory limiter is shared
    # by every test in the run and later tests hit 429s.
    previous_rate_limiter = api.state.rate_limiter
    rate_limiter = create_rate_limiter(
        Config.RATE_LIMIT_MAX, Config.RATE_WINDOW_MINUTES
    )
    api.state.rate_limiter = rate_limiter
    yield
    api.state.rate_limiter = previous_rate_limiter
    rate_limiter.close()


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
        mock_port.get_office_address.return_value = Address(
            address_line_1="Test Office Street",
            town_or_city="Test City",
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
                firm_code="0A123B",
                scopes=scopes,
                name="Test Name",
                app_roles=app_roles,
                office_codes=frozenset(["0U651L"]),
            )

        def get_user_email_address(token: str) -> str:
            return "test@example.com"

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

    # A fresh limiter per test stops request counts building up across the session.
    previous_rate_limiter = api.state.rate_limiter
    api.state.rate_limiter = create_rate_limiter(
        Config.RATE_LIMIT_MAX, Config.RATE_WINDOW_MINUTES
    )

    client = TestClient(api, raise_server_exceptions=False)
    yield client
    api.dependency_overrides.clear()
    api.state.rate_limiter.close()
    api.state.rate_limiter = previous_rate_limiter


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
