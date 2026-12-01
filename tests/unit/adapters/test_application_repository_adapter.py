import uuid
from dataclasses import is_dataclass
from datetime import UTC, datetime
from unittest.mock import MagicMock, call, patch

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from app.adapters.application_repository_adapter import ApplicationRepositoryAdapter
from app.domain.coroners_letter import CoronersLetter
from app.models.application.enums import (
    AddressSource,
    CorrespondenceRecipientType,
    MeritsDecision,
    ProceedingId,
    PublicBodyId,
)
from app.models.application.index import (
    Application,
    ApplicationCreate,
    ApplicationProceeding,
    DuplicateApplicationRecord,
)
from app.models.application.index import (
    CoronersLetter as CoronersLetterModel,
)
from tests.e2e.factories import create_application_in_db


def _make_request(with_addresses: bool = True) -> ApplicationCreate:
    client = {
        "clientFirstName": "Test",
        "clientLastName": "Surname",
        "dateOfBirth": "1990-01-01",
        "correspondenceAddressSource": "USE_SPECIFIED_ADDRESS",
        "hasNoFixedAbode": False,
        "homeAddress": {
            "addressLine1": "1 Example Lane",
            "townOrCity": "London",
            "postcode": "SW1A 1AA",
        },
        "correspondenceRecipient": {
            "recipientType": "ORGANISATION",
            "recipientName": "Inquests Support Org",
        },
    }

    if with_addresses:
        client["correspondenceAddress"] = {
            "addressLine1": "2 Example Lane",
            "townOrCity": "London",
            "postcode": "SW1A 1AA",
        }
    else:
        client["correspondenceAddressSource"] = "USE_PROVIDER_ADDRESS"
        client["hasNoFixedAbode"] = True
        client.pop("homeAddress")

    return ApplicationCreate.model_validate(
        {
            "coronersLetterId": str(uuid.uuid4()),
            "proceeding": {"proceedingId": "IQ042"},
            "client": client,
            "publicBodies": [{"publicBodyId": "Department for Transport"}],
            "deceased": {
                "deceasedFirstName": "Test",
                "deceasedLastName": "Surname",
                "deceasedDateOfBirth": "2000-01-01",
                "deceasedDateOfDeath": "2025-01-01",
                "coronersReference": "COR-2025-001",
                "clientRelationshipToDeceased": "guardian",
            },
            "provider": {
                "officeId": "0U651L",
                "emailAddress": "provider@example.com",
            },
        }
    )


class TestGetApplicationByLaaReference:
    def test_returns_existing_application(self, session):
        test_app_reference = session.exec(select(Application)).first().laa_reference
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_application_by_laa_reference(str(test_app_reference))

        assert result is not None
        assert result.laa_reference == test_app_reference


class TestListApplications:
    def test_returns_all_applications(self, session):
        test_applications = session.exec(select(Application)).all()
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.list_applications()

        assert len(result) == len(test_applications)


class TestGetApplicationBacklogRecords:
    def test_raises_lookup_error_when_pending_application_has_no_id(self, session):
        application = Application(laa_reference="INQ-AAA-001")
        adapter = ApplicationRepositoryAdapter(session)

        with (
            patch.object(
                adapter, "get_pending_applications", return_value=[application]
            ),
            pytest.raises(
                LookupError, match="Pending application is missing its application ID"
            ),
        ):
            adapter.get_application_backlog_records()

    def test_includes_each_laa_reference_once_for_repeated_duplicate_records(
        self, session
    ):
        first = create_application_in_db(
            session,
            laa_reference="INQ-AAA-001",
            created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
        second = create_application_in_db(
            session,
            laa_reference="INQ-AAA-002",
            created_at=datetime(2021, 1, 1, tzinfo=UTC),
        )
        session.add_all(
            [
                DuplicateApplicationRecord(
                    application_id=first.application_id,
                    duplicate_application_id=second.application_id,
                )
                for _ in range(2)
            ]
        )
        session.commit()
        adapter = ApplicationRepositoryAdapter(session)

        records = adapter.get_application_backlog_records()

        assert len(records) == 2
        assert records[0].laa_reference == first.laa_reference
        assert records[0].potential_duplicate_applications == [second.laa_reference]
        assert records[1].laa_reference == second.laa_reference
        assert records[1].potential_duplicate_applications == [first.laa_reference]

    def test_excludes_self_referencing_duplicate_records(self, session):
        application = create_application_in_db(session)
        session.add(
            DuplicateApplicationRecord(
                application_id=application.application_id,
                duplicate_application_id=application.application_id,
            )
        )
        session.commit()
        adapter = ApplicationRepositoryAdapter(session)

        records = adapter.get_application_backlog_records()

        assert len(records) == 1
        assert records[0].laa_reference == application.laa_reference
        assert records[0].potential_duplicate_applications == []

    def test_uses_pending_applications_to_select_report_records(self, session):
        create_application_in_db(session)
        adapter = ApplicationRepositoryAdapter(session)

        with patch.object(
            adapter, "get_pending_applications", return_value=[]
        ) as get_pending_applications:
            records = adapter.get_application_backlog_records()

        get_pending_applications.assert_called_once_with()
        assert records == []

    def test_returns_all_required_report_fields(self, session):
        first = create_application_in_db(
            session,
            laa_reference="INQ-AAA-001",
            created_at=datetime(2020, 1, 1, tzinfo=UTC),
        )
        second = create_application_in_db(
            session,
            laa_reference="INQ-AAA-002",
            created_at=datetime(2021, 1, 1, tzinfo=UTC),
        )
        session.add(
            DuplicateApplicationRecord(
                application_id=second.application_id,
                duplicate_application_id=first.application_id,
            )
        )
        session.commit()
        adapter = ApplicationRepositoryAdapter(session)

        records = adapter.get_application_backlog_records()

        assert len(records) == 2
        assert all(is_dataclass(record) for record in records)
        assert [record.laa_reference for record in records] == [
            "INQ-AAA-001",
            "INQ-AAA-002",
        ]
        assert records[0].merits_decision == MeritsDecision.SUBMITTED
        assert records[0].created_at == first.created_at
        assert records[0].firm_code == "TEST01"
        assert records[0].office_id == first.provider.office_id
        assert (
            records[0].proceeding_description == first.proceeding.proceeding_description
        )
        assert records[0].matter_type == "INQUESTS"
        assert records[0].potential_duplicate_applications == ["INQ-AAA-002"]
        assert records[1].potential_duplicate_applications == ["INQ-AAA-001"]


class TestCreateApplication:
    def test_persists_application_and_nested_data(self, session):
        request = _make_request(with_addresses=True)
        adapter = ApplicationRepositoryAdapter(session)

        initial_count = len(session.exec(select(Application)).all())
        created_application = adapter.create_application(request, "0A123B")
        stored_application = session.get(
            Application, created_application.application_id
        )

        assert created_application.laa_reference is not None
        assert len(session.exec(select(Application)).all()) == initial_count + 1
        assert stored_application is not None
        assert (
            stored_application.client.correspondence_address_source
            == AddressSource.USE_SPECIFIED_ADDRESS
        )
        assert (
            stored_application.client.correspondence_recipient_type
            == CorrespondenceRecipientType.ORGANISATION
        )
        assert (
            stored_application.client.correspondence_recipient_name
            == "Inquests Support Org"
        )
        assert stored_application.client.home_address_id is not None
        assert stored_application.client.correspondence_address_id is not None
        assert stored_application.proceeding.proceeding_id == ProceedingId.IQ042
        assert (
            stored_application.public_bodies[0].public_body_id
            == PublicBodyId.DEPARTMENT_FOR_TRANSPORT
        )
        assert stored_application.provider.email_address == "provider@example.com"
        assert stored_application.provider.firm_code == "0A123B"
        assert stored_application.coroners_letter_id == request.coroners_letter_id

    def test_handles_request_without_home_or_correspondence_address(self, session):
        request = _make_request(with_addresses=False)
        adapter = ApplicationRepositoryAdapter(session)

        created_application = adapter.create_application(request, "0A123B")
        stored_application = session.get(
            Application, created_application.application_id
        )

        assert stored_application is not None
        assert (
            stored_application.client.correspondence_address_source
            == AddressSource.USE_PROVIDER_ADDRESS
        )
        assert stored_application.client.home_address_id is None
        assert stored_application.client.correspondence_address_id is None


class TestCommitAndRollback:
    def test_delegates_to_session_commit(self):
        mock_session = MagicMock()
        adapter = ApplicationRepositoryAdapter(mock_session)

        adapter.commit()

        mock_session.commit.assert_called_once_with()

    def test_delegates_to_session_rollback(self):
        mock_session = MagicMock()
        adapter = ApplicationRepositoryAdapter(mock_session)

        adapter.rollback()

        mock_session.rollback.assert_called_once_with()


class TestSaveUploadedCoronersLetter:
    def test_persists_and_commits(self):
        mock_session = MagicMock()
        adapter = ApplicationRepositoryAdapter(mock_session)
        coroners_letter = CoronersLetter(
            sds_file_name="sds-file.pdf",
            file_name="upload.pdf",
            office_id="0U651L",
        )

        result = adapter.save_uploaded_coroners_letter(coroners_letter)

        mock_session.add.assert_called_once()
        saved_model = mock_session.add.call_args[0][0]
        assert isinstance(saved_model, CoronersLetterModel)
        assert saved_model.sds_file_name == coroners_letter.sds_file_name
        assert saved_model.file_name == coroners_letter.file_name
        assert saved_model.office_id == "0U651L"
        mock_session.flush.assert_called_once_with()
        mock_session.commit.assert_called_once_with()
        assert result == saved_model.coroners_letter_id


class TestGetCoronersLetterById:
    def test_returns_domain_coroners_letter(self):
        mock_session = MagicMock()
        coroners_letter_id = uuid.uuid4()
        mock_session.get.return_value = CoronersLetterModel(
            coroners_letter_id=coroners_letter_id,
            sds_file_name="sds-file.pdf",
            file_name="upload.pdf",
            office_id="1A234B",
        )
        mock_session.exec.return_value.one.return_value = False
        adapter = ApplicationRepositoryAdapter(mock_session)

        result = adapter.get_coroners_letter_by_id(coroners_letter_id)

        mock_session.get.assert_called_once_with(
            CoronersLetterModel, coroners_letter_id
        )
        assert result == CoronersLetter(
            sds_file_name="sds-file.pdf",
            file_name="upload.pdf",
            office_id="1A234B",
        )

    def test_returns_is_submitted_true_when_letter_is_linked_to_an_application(
        self, session
    ):
        letter = CoronersLetterModel(
            sds_file_name="sds-file.pdf", file_name="upload.pdf", office_id="0U651L"
        )
        session.add(letter)
        session.commit()
        create_application_in_db(session, coroners_letter_id=letter.coroners_letter_id)
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_coroners_letter_by_id(letter.coroners_letter_id)

        assert result is not None
        assert result.is_submitted is True

    def test_returns_is_submitted_false_when_letter_is_not_linked_to_an_application(
        self, session
    ):
        letter = CoronersLetterModel(
            sds_file_name="sds-file.pdf", file_name="upload.pdf", office_id="0U651L"
        )
        session.add(letter)
        session.commit()
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_coroners_letter_by_id(letter.coroners_letter_id)

        assert result is not None
        assert result.is_submitted is False


class TestUpdateDecision:
    def test_adds_entities_and_commits(self):
        mock_session = MagicMock()
        adapter = ApplicationRepositoryAdapter(mock_session)
        proceeding = ApplicationProceeding(
            application_id=1, proceeding_id=ProceedingId.IQ042
        )

        adapter.update_decision(proceeding)

        assert mock_session.add.call_args_list == [call(proceeding)]
        mock_session.flush.assert_called_once_with()
        mock_session.rollback.assert_not_called()


class TestSearchApplications:
    def test_returns_matching_application(self, session):
        test_app_reference = session.exec(select(Application)).first().laa_reference
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(test_app_reference), "0A123B", frozenset(["0U651L"])
        )

        assert len(result) == 1
        assert result[0].laa_reference == test_app_reference

    def test_returns_empty_list_when_application_is_pending(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(app.proceeding)
        session.flush()

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(app.laa_reference),
            "0A123B",
            frozenset(["0U651L"]),
            MeritsDecision.GRANTED,
        )

        assert result == []

    def test_returns_empty_list_when_application_is_refused(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.REFUSED
        session.add(app.proceeding)
        session.flush()

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(app.laa_reference),
            "0A123B",
            frozenset(["0U651L"]),
            MeritsDecision.GRANTED,
        )

        assert result == []

    def test_returns_pending_application_when_no_merits_filter(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(app.proceeding)
        session.flush()

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(app.laa_reference), "0A123B", frozenset(["0U651L"])
        )

        assert len(result) == 1
        assert result[0].laa_reference == app.laa_reference

    def test_returns_empty_list_when_firm_code_does_not_match(self, session):
        test_app_reference = session.exec(select(Application)).first().laa_reference
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(test_app_reference), "ZZ999Z", frozenset(["0U651L"])
        )

        assert result == []

    def test_returns_empty_list_when_office_id_does_not_match_office_code(
        self, session
    ):
        test_app_reference = session.exec(select(Application)).first().laa_reference
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(test_app_reference), "0A123B", frozenset(["00AABB"])
        )

        assert result == []

    def test_returns_empty_list_when_office_id_does_not_match_multiple_office_codes(
        self, session
    ):
        test_app_reference = session.exec(select(Application)).first().laa_reference
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            str(test_app_reference), "0A123B", frozenset(["00AABB", "00CCDD"])
        )

        assert result == []

    def test_returns_empty_list_for_non_numeric_reference(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications(
            "NOT-A-NUMBER", "0A123B", frozenset(["0U651L"])
        )

        assert result == []

    def test_returns_empty_list_for_unknown_reference(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.search_applications("99999", "0A123B", frozenset(["0U651L"]))

        assert result == []


class TestGenerateLaaReference:
    def test_returns_unique_reference(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        reference1 = adapter._generate_laa_reference()
        reference2 = adapter._generate_laa_reference()

        assert reference1 != reference2
        assert isinstance(reference1, str)
        assert isinstance(reference2, str)

    def test_does_not_return_ambiguous_characters(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        # Generate multiple references to check for ambiguous characters, due to probabilties.
        # 10 attempts should give >99% chance of catching any issues with ambiguous characters.

        for _ in range(10):
            reference = adapter._generate_laa_reference()
            # Ignore the first 4 characters (INQ-) and check the rest for ambiguous characters
            assert all(char not in reference[4:] for char in "B8G6I10OQDS5Z2")


class TestGetLaaReference:
    def test_does_not_contain_banned_words(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        adapter._generate_laa_reference = MagicMock(
            side_effect=["INQ-XXY-YYY", "INQ-YYY-YYY"]
        )  # First call returns a bad reference, second call returns a good one
        reference = adapter._get_laa_reference()
        assert reference == "INQ-YYY-YYY"
        assert (
            adapter._generate_laa_reference.call_count == 2
        )  # Ensure that it retried after getting a bad reference

    def test_does_not_contain_banned_words_across_hyphens(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        adapter._generate_laa_reference = MagicMock(
            side_effect=["INQ-YYX-XYY", "INQ-YYY-YYY"]
        )  # First call returns a bad reference, second call returns a good one
        reference = adapter._get_laa_reference()
        assert reference == "INQ-YYY-YYY"
        assert (
            adapter._generate_laa_reference.call_count == 2
        )  # Ensure that it retried after getting a bad reference

    def test_does_not_return_existing_reference(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        # Create an application with a specific reference to simulate an existing reference
        existing_reference = "INQ-AAA-AAA"
        create_application_in_db(
            session,
            laa_reference=existing_reference,
        )

        adapter._generate_laa_reference = MagicMock(
            side_effect=[existing_reference, "INQ-YYY-YYY"]
        )  # First call returns an existing reference, second call returns a new one
        reference = adapter._get_laa_reference()
        assert reference == "INQ-YYY-YYY"
        assert (
            adapter._generate_laa_reference.call_count == 2
        )  # Ensure that it retried after getting an existing reference

    def test_raises_error_after_max_attempts(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        # Mock _generate_laa_reference to always return a banned word
        adapter._generate_laa_reference = MagicMock(return_value="INQ-XXX-XXX")

        with pytest.raises(RuntimeError) as exc_info:
            adapter._get_laa_reference()
        assert (
            str(exc_info.value)
            == "Maximum attempts reached for generating LAA reference"
        )


class TestGetPendingApplications:
    def test_eager_loads_provider_and_proceeding_to_prevent_N_plus_1_query_problem_with_lazy_loading(
        self, session
    ):
        application = create_application_in_db(session)
        laa_reference = application.laa_reference

        # A fresh session prevents setup from preloading relationships.
        with Session(session.get_bind()) as fresh_session:
            adapter = ApplicationRepositoryAdapter(fresh_session)

            applications = adapter.get_pending_applications()

            assert len(applications) == 1
            pending_application = applications[0]
            assert pending_application.laa_reference == laa_reference
            assert "provider" not in inspect(pending_application).unloaded
            assert "proceeding" not in inspect(pending_application).unloaded

            assert pending_application.provider.firm_code == "TEST01"
            assert pending_application.proceeding.merits_decision == (
                MeritsDecision.SUBMITTED
            )

    def test_returns_applications_with_pending_decision(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(app.proceeding)
        session.flush()

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_pending_applications()

        assert len(result) == 1
        assert result[0].proceeding.merits_decision == "SUBMITTED"

    def test_excludes_granted_applications(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.GRANTED
        session.add(app.proceeding)
        session.flush()

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_pending_applications()

        assert len(result) == 0

    def test_excludes_refused_applications(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.REFUSED
        session.add(app.proceeding)
        session.flush()

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_pending_applications()

        assert len(result) == 0

    def test_ordered_by_created_at_ascending(self, session):
        app = session.exec(select(Application)).first()
        app.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(app.proceeding)
        session.flush()

        older_app = create_application_in_db(
            session,
            created_at=datetime(2019, 1, 1, tzinfo=UTC),
        )

        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.get_pending_applications()

        assert len(result) == 2
        assert result[0].laa_reference == older_app.laa_reference


class TestUpdateApplicationPublicBodies:
    def test_updates_to_single_public_body_and_commits(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        new_public_bodies = [PublicBodyId.MINISTRY_OF_DEFENCE]
        adapter.update_public_bodies(application, new_public_bodies)

        updated_app = session.get(Application, application.application_id)
        assert len(updated_app.public_bodies) == 1
        assert (
            updated_app.public_bodies[0].public_body_id
            == PublicBodyId.MINISTRY_OF_DEFENCE
        )

    def test_updates_to_the_same_single_public_body_and_commits(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        new_public_bodies = [PublicBodyId.DEPARTMENT_FOR_TRANSPORT]
        adapter.update_public_bodies(application, new_public_bodies)

        updated_app = session.get(Application, application.application_id)
        assert len(updated_app.public_bodies) == 1
        assert (
            updated_app.public_bodies[0].public_body_id
            == PublicBodyId.DEPARTMENT_FOR_TRANSPORT
        )

    def test_updates_to_multiple_public_bodies_and_commits(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        new_public_bodies = [
            PublicBodyId.DEPARTMENT_FOR_TRANSPORT,
            PublicBodyId.MINISTRY_OF_DEFENCE,
        ]
        adapter.update_public_bodies(application, new_public_bodies)

        updated_app = session.get(Application, application.application_id)

        assert len(updated_app.public_bodies) == 2
        assert {pb.public_body_id for pb in updated_app.public_bodies} == set(
            new_public_bodies
        )


class TestIdentifyDuplicateApplications:
    def test_identify_duplicates_returns_list_of_application_ids(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)
        result = adapter.identify_duplicates(application.application_id)
        assert isinstance(result, list)
        for app_id in result:
            assert isinstance(app_id, int)

    def test_identify_duplicates_excludes_itself(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)
        result = adapter.identify_duplicates(application.application_id)
        assert application.application_id not in result

    def test_identify_duplicates_raises_exception_for_nonexistent_application(
        self, session
    ):
        adapter = ApplicationRepositoryAdapter(session)
        with pytest.raises(LookupError):
            adapter.identify_duplicates(-1)

    def test_identify_duplicates_returns_duplicate_when_all_fields_match(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        # Create a duplicate application with the same fields
        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": application.deceased.coroners_reference,
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id in result

    def test_identify_duplicates_returns_duplicate_when_more_than_threshold_fields_match(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        # Create a duplicate application with the same fields
        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_REFERENCE",
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id in result

    def test_identify_duplicates_returns_duplicate_when_exactly_threshold_fields_match(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        # Create a duplicate application with the same fields
        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_REFERENCE",
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id in result

    def test_does_not_return_applications_that_match_on_less_than_threshold(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": "DIFFERENT_FIRST_NAME",
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
        )

        result = adapter.identify_duplicates(application.application_id)
        assert result == []

    def test_when_no_coroners_reference_returns_duplicate_if_there_is_match(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "",
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id in result

    def test_empty_coroners_reference_does_not_count_towards_duplicate_threshold(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "",
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id not in result

    def test_checks_against_both_first_and_last_name_when_identifying_duplicates(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": "DIFFERENT_LAST_NAME",
                "coroners_reference": application.deceased.coroners_reference,
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id not in result

    def test_identifies_duplicates_when_not_case_sensitive_on_name(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": application.deceased.deceased_first_name.capitalize(),
                "deceased_last_name": application.deceased.deceased_last_name.upper(),
                "coroners_reference": application.deceased.coroners_reference,
            },
        )
        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id in result

    def test_identifies_multiple_duplicate_applications_when_there_is_a_match(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application_one = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "",
            },
        )

        duplicate_application_two = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": "DIFFERENT_FIRST_NAME",
                "deceased_last_name": "DIFFERENT_LAST_NAME",
                "coroners_reference": "",
            },
        )

        result = adapter.identify_duplicates(application.application_id)
        assert len(result) == 2
        assert result == [
            duplicate_application_one.application_id,
            duplicate_application_two.application_id,
        ]

    @pytest.mark.parametrize(
        "status",
        [MeritsDecision.SUBMITTED, MeritsDecision.GRANTED, MeritsDecision.REFUSED],
    )
    def test_identify_duplicates_includes_only_eligible_statuses(self, session, status):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": "DIFFERENT_FIRST_NAME",
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
            proceeding_overrides={"merits_decision": status},
        )

        result = adapter.identify_duplicates(application.application_id)
        assert duplicate_application.application_id in result

    def test_identify_duplicates_excludes_ineligible_statuses(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": application.deceased.deceased_date_of_death,
                "deceased_first_name": "DIFFERENT_FIRST_NAME",
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
            proceeding_overrides={"merits_decision": "WITHDRAWN"},
        )

        result = adapter.identify_duplicates(application.application_id)
        assert result == []

    def test_returns_empty_list_when_no_other_applications_exist(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        result = adapter.identify_duplicates(application.application_id)
        assert result == []

    def test_the_threshold_needs_a_match_other_than_the_name(self):
        """identify_duplicates finds candidates on date of birth, date of death or
        coroner's reference first, which is only correct while a name match alone
        (one match) cannot reach the threshold."""
        assert ApplicationRepositoryAdapter.DUPLICATE_MATCH_THRESHOLD >= 2

    def test_a_name_match_on_its_own_is_not_a_duplicate(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": application.deceased.deceased_first_name,
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
        )

        assert adapter.identify_duplicates(application.application_id) == []

    @pytest.mark.parametrize(
        "matching",
        [
            ("deceased_date_of_birth", "deceased_first_name", "deceased_last_name"),
            ("deceased_date_of_birth", "coroners_reference"),
            ("deceased_date_of_death", "coroners_reference"),
            ("deceased_date_of_birth", "deceased_date_of_death"),
            ("deceased_date_of_death", "deceased_first_name", "deceased_last_name"),
            ("coroners_reference", "deceased_first_name", "deceased_last_name"),
        ],
        ids=lambda fields: "+".join(field.replace("deceased_", "") for field in fields),
    )
    def test_any_two_matches_make_a_duplicate(self, session, matching):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)
        deceased = application.deceased
        different = {
            "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
            "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
            "deceased_first_name": "DIFFERENT_FIRST_NAME",
            "deceased_last_name": "DIFFERENT_LAST_NAME",
            "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
        }
        overrides = different | {field: getattr(deceased, field) for field in matching}

        duplicate = create_application_in_db(session, deceased_overrides=overrides)

        assert duplicate.application_id in adapter.identify_duplicates(
            application.application_id
        )

    def test_names_are_compared_ignoring_surrounding_spaces(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": f"  {application.deceased.deceased_first_name} ",
                "deceased_last_name": f" {application.deceased.deceased_last_name}  ",
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
        )

        assert duplicate.application_id in adapter.identify_duplicates(
            application.application_id
        )

    def test_two_empty_coroners_references_are_not_a_match(self, session):
        application = session.exec(select(Application)).first()
        application.deceased.coroners_reference = ""
        session.add(application.deceased)
        session.commit()
        adapter = ApplicationRepositoryAdapter(session)

        other = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": "DIFFERENT_FIRST_NAME",
                "deceased_last_name": "DIFFERENT_LAST_NAME",
                "coroners_reference": "",
            },
        )

        assert other.application_id not in adapter.identify_duplicates(
            application.application_id
        )

    @staticmethod
    def _duplicate_pair_sharing_only_the_date_of_birth(
        session, new_names, stored_names
    ):
        """The existing application with `new_names`, and another that shares only its
        date of birth and has `stored_names`, so a duplicate needs the name to match."""
        application = session.exec(select(Application)).first()
        application.deceased.deceased_first_name = new_names[0]
        application.deceased.deceased_last_name = new_names[1]
        session.add(application.deceased)
        session.commit()
        other = create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": application.deceased.deceased_date_of_birth,
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": stored_names[0],
                "deceased_last_name": stored_names[1],
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
        )
        return application, other

    @pytest.mark.parametrize(
        ("new_names", "stored_names"),
        [
            (("José", "García"), ("Jose", "Garcia")),
            (("Jose", "Garcia"), ("José", "García")),
            (("Jos\u00e9", "Garc\u00eda"), ("Jose\u0301", "Garci\u0301a")),
            (("Łukasz", "Müller"), ("Lukasz", "Muller")),
            (("Mary-Jane", "O'Brien"), ("Mary Jane", "OBrien")),
            (("Mary Jane", "O'Brien"), ("Mary-Jane", "O\u2019Brien")),
        ],
        ids=[
            "accents",
            "accents-reversed",
            "composed-vs-decomposed",
            "letters",
            "punctuation",
            "legacy-curly-apostrophe",
        ],
    )
    def test_names_that_differ_only_in_accents_or_punctuation_count_as_a_name_match(
        self, session, new_names, stored_names
    ):
        application, other = self._duplicate_pair_sharing_only_the_date_of_birth(
            session, new_names, stored_names
        )

        assert other.application_id in ApplicationRepositoryAdapter(
            session
        ).identify_duplicates(application.application_id)

    @pytest.mark.parametrize(
        ("new_names", "stored_names"),
        [
            (("Smith", "Jones"), ("Smyth", "Jones")),
            (("Jon", "Smith"), ("John", "Smith")),
            (("Muller", "Smith"), ("Mueller", "Smith")),
            (("Jane", "Smith"), ("Smith", "Jane")),
        ],
    )
    def test_different_names_are_still_not_a_name_match(
        self, session, new_names, stored_names
    ):
        application, other = self._duplicate_pair_sharing_only_the_date_of_birth(
            session, new_names, stored_names
        )

        assert other.application_id not in ApplicationRepositoryAdapter(
            session
        ).identify_duplicates(application.application_id)

    def test_a_name_that_matches_only_after_folding_accents_is_still_just_one_match(
        self, session
    ):
        application = session.exec(select(Application)).first()
        application.deceased.deceased_first_name = "José"
        session.add(application.deceased)
        session.commit()
        create_application_in_db(
            session,
            deceased_overrides={
                "deceased_date_of_birth": "DIFFERENT_DATE_OF_BIRTH",
                "deceased_date_of_death": "DIFFERENT_DATE_OF_DEATH",
                "deceased_first_name": "Jose",
                "deceased_last_name": application.deceased.deceased_last_name,
                "coroners_reference": "DIFFERENT_CORONERS_REFERENCE",
            },
        )

        assert (
            ApplicationRepositoryAdapter(session).identify_duplicates(
                application.application_id
            )
            == []
        )


class TestCreateDuplicateRecords:
    @pytest.fixture
    def enforce_foreign_keys(self, session):
        session.connection().exec_driver_sql("PRAGMA foreign_keys=ON")
        yield
        session.rollback()
        session.connection().exec_driver_sql("PRAGMA foreign_keys=OFF")

    def test_create_duplicate_records_saves_records(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        create_application_in_db(session)
        create_application_in_db(session)
        create_application_in_db(session)

        duplicate_application_ids = [2, 3, 4]
        adapter.create_duplicate_records(
            application.application_id, duplicate_application_ids
        )

        records = session.exec(select(DuplicateApplicationRecord)).all()

        assert len(records) == len(duplicate_application_ids)
        for record, duplicate_application_id in zip(records, duplicate_application_ids):
            assert record.application_id == application.application_id
            assert record.duplicate_application_id == duplicate_application_id

    def test_creates_no_records_when_duplicate_application_id_empty(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application_id = []
        adapter.create_duplicate_records(
            application.application_id, duplicate_application_id
        )

        records = session.exec(select(DuplicateApplicationRecord)).all()
        assert len(records) == 0

    @pytest.mark.usefixtures("enforce_foreign_keys")
    def test_raises_error_when_application_id_does_not_exist(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application_id = [2, 3, 4]
        with pytest.raises(IntegrityError):
            adapter.create_duplicate_records(9999, duplicate_application_id)

    @pytest.mark.usefixtures("enforce_foreign_keys")
    def test_raises_error_when_duplicate_application_id_do_not_exist(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        duplicate_application_id = [9999, 10000]
        with pytest.raises(IntegrityError):
            adapter.create_duplicate_records(
                application.application_id, duplicate_application_id
            )


class TestGetPotentialDuplicateApplicationIds:
    def test_returns_potential_duplicates_where_target_is_application_id(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        application.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(application)
        session.flush()

        create_application_in_db(session)
        adapter.create_duplicate_records(2, [application.application_id])
        create_application_in_db(session)
        adapter.create_duplicate_records(3, [application.application_id, 2])

        potential_duplicates = adapter.get_potential_duplicate_application_ids(3)
        assert potential_duplicates == [1, 2]

    @pytest.mark.parametrize(
        "decision", [MeritsDecision.GRANTED, MeritsDecision.REFUSED]
    )
    def test_returns_nothing_if_application_has_decision(self, session, decision):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        application.proceeding.merits_decision = decision
        session.add(application)
        session.flush()

        create_application_in_db(session)
        adapter.create_duplicate_records(2, [application.application_id])

        potential_duplicates = adapter.get_potential_duplicate_application_ids(
            application.application_id
        )
        assert potential_duplicates == []

    def test_returns_potential_duplicates_where_target_is_duplicate_application_id(
        self, session
    ):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        application.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(application)
        session.flush()

        create_application_in_db(session)
        adapter.create_duplicate_records(2, [application.application_id])
        create_application_in_db(session)
        adapter.create_duplicate_records(3, [application.application_id, 2])

        potential_duplicates = adapter.get_potential_duplicate_application_ids(
            application.application_id
        )
        assert potential_duplicates == [2, 3]

    def test_returns_potential_duplicates_only_unique_entries(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        application.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(application)
        session.flush()

        create_application_in_db(session)
        adapter.create_duplicate_records(2, [application.application_id])
        create_application_in_db(session)
        adapter.create_duplicate_records(3, [application.application_id, 2])

        adapter.create_duplicate_records(1, [2, 3])

        potential_duplicates = adapter.get_potential_duplicate_application_ids(
            application.application_id
        )
        assert potential_duplicates == [2, 3]

    def test_excludes_withdrawn_duplicates(self, session):
        application = session.exec(select(Application)).first()
        adapter = ApplicationRepositoryAdapter(session)

        application.proceeding.merits_decision = MeritsDecision.SUBMITTED
        session.add(application)
        session.flush()

        create_application_in_db(
            session, proceeding_overrides={"overall_decision": "withdrawn"}
        )
        adapter.create_duplicate_records(2, [application.application_id])
        create_application_in_db(session)
        adapter.create_duplicate_records(3, [application.application_id, 2])

        # Set the merits_decision of application 2 to "withdrawn" to simulate a withdrawn duplicate
        app2 = session.exec(
            select(Application).where(Application.application_id == 2)
        ).first()
        app2.proceeding.merits_decision = "withdrawn"
        session.add(app2)
        session.flush()
        print(app2)

        potential_duplicates = adapter.get_potential_duplicate_application_ids(
            application.application_id
        )
        assert potential_duplicates == [3]


class TestGetDuplicateApplicationsByIds:
    def test_returns_applications_for_given_ids(self, session):
        adapter = ApplicationRepositoryAdapter(session)
        first_application_id = session.exec(select(Application)).first().application_id
        second_application_id = create_application_in_db(session).application_id
        assert first_application_id is not None
        assert second_application_id is not None

        applications = adapter.get_duplicate_applications_by_ids(
            [first_application_id, second_application_id]
        )

        assert len(applications) == 2
        result_ids = [app.application_id for app in applications]
        assert set(result_ids) == {first_application_id, second_application_id}
        assert len(result_ids) == 2

    def test_returns_empty_list_when_no_ids_given(self, session):
        adapter = ApplicationRepositoryAdapter(session)

        applications = adapter.get_duplicate_applications_by_ids([])

        assert applications == []

    def test_raises_lookup_error_when_some_ids_not_found(self, session):
        adapter = ApplicationRepositoryAdapter(session)
        first_application_id = create_application_in_db(session).application_id
        nonexistent_id = 9999

        with pytest.raises(LookupError):
            adapter.get_duplicate_applications_by_ids(
                [first_application_id, nonexistent_id]
            )


class TestSortDuplicateApplications:
    def test_sorts_by_status_priority_then_by_creation_date(self):
        from tests.unit.factories import (
            create_base_application,
            create_base_application_proceeding,
        )

        proceeding_submitted_old = create_base_application_proceeding(
            merits_decision=MeritsDecision.SUBMITTED
        )
        app_submitted_old = create_base_application(
            proceeding=proceeding_submitted_old,
            created_at=datetime(2026, 1, 5, tzinfo=UTC),
        )

        proceeding_granted = create_base_application_proceeding(
            merits_decision=MeritsDecision.GRANTED
        )
        app_granted = create_base_application(
            proceeding=proceeding_granted,
            application_id=2,
            laa_reference="INQ-GGG-GGG",
            created_at=datetime(2026, 1, 10, tzinfo=UTC),
        )

        proceeding_submitted_new = create_base_application_proceeding(
            merits_decision=MeritsDecision.SUBMITTED
        )
        app_submitted_new = create_base_application(
            proceeding=proceeding_submitted_new,
            application_id=3,
            laa_reference="INQ-NNN-NNN",
            created_at=datetime(2026, 1, 15, tzinfo=UTC),
        )

        unsorted = [app_granted, app_submitted_new, app_submitted_old]

        sorted_apps = ApplicationRepositoryAdapter._sort_duplicate_applications(
            unsorted
        )

        assert len(sorted_apps) == 3
        assert sorted_apps[0].application_id == app_submitted_old.application_id
        assert sorted_apps[0].proceeding.merits_decision == MeritsDecision.SUBMITTED
        assert sorted_apps[1].application_id == app_submitted_new.application_id
        assert sorted_apps[1].proceeding.merits_decision == MeritsDecision.SUBMITTED
        assert sorted_apps[2].application_id == app_granted.application_id
        assert sorted_apps[2].proceeding.merits_decision == MeritsDecision.GRANTED
