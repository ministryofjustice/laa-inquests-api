import logging
import random
import uuid

from sqlalchemy import false, or_
from sqlalchemy.orm import aliased, joinedload
from sqlmodel import Session, exists, select

from app.adapters.evidence_file_queries import coroners_letter_is_submitted
from app.config import Config
from app.domain.application_backlog_report import ApplicationBacklogRecord
from app.domain.coroners_letter import CoronersLetter
from app.domain.name_matching import names_match
from app.domain.reference_rules import ReferenceRules
from app.logging_utils import build_log_extra
from app.models.application.enums import MeritsDecision
from app.models.application.index import (
    Address,
    AddressSource,
    Application,
    ApplicationCreate,
    ApplicationProceeding,
    ApplicationPublicBody,
    Client,
    Deceased,
    DuplicateApplicationRecord,
    ProceedingId,
    Provider,
    PublicBody,
    PublicBodyId,
)
from app.models.application.index import (
    CoronersLetter as CoronersLetterModel,
)
from app.ports.application_backlog_port import ApplicationBacklogPort
from app.ports.create_application_port import CreateApplicationPort
from app.ports.delete_coroners_letter_port import DeleteCoronersLetterPort
from app.ports.duplicate_applications_port import DuplicateApplicationsPort
from app.ports.get_application_port import GetApplicationPort
from app.ports.get_coroners_letter_port import GetCoronersLetterPort
from app.ports.get_potential_duplicate_applications_port import (
    GetPotentialDuplicateApplicationsPort,
)
from app.ports.list_applications_port import ListApplicationsPort
from app.ports.list_public_bodies_port import ListPublicBodiesPort
from app.ports.search_application_port import SearchApplicationPort
from app.ports.update_application_public_bodies_port import ApplicationPublicBodiesPort
from app.ports.update_decision_port import ApplicationDecisionPort
from app.ports.upload_coroners_letter_port import UploadCoronersLetterPort

logger = logging.getLogger(__name__)


class ApplicationRepositoryAdapter(
    GetApplicationPort,
    GetPotentialDuplicateApplicationsPort,
    CreateApplicationPort,
    ApplicationDecisionPort,
    ListApplicationsPort,
    ListPublicBodiesPort,
    ApplicationPublicBodiesPort,
    SearchApplicationPort,
    UploadCoronersLetterPort,
    GetCoronersLetterPort,
    DeleteCoronersLetterPort,
    ApplicationBacklogPort,
    DuplicateApplicationsPort,
):
    GENERATE_LAA_REFERENCE_ATTEMPTS = 10
    DUPLICATE_MATCH_THRESHOLD = 2

    ELIGIBLE_DUPLICATE_STATUS = (
        MeritsDecision.GRANTED,
        MeritsDecision.REFUSED,
        MeritsDecision.SUBMITTED,
    )

    def __init__(
        self,
        session: Session,
        banned_words_file_path: str = Config.BANNED_WORDS_FILE_PATH,
    ) -> None:
        self.session = session
        self.reference_rules = ReferenceRules.from_file(banned_words_file_path)

    def get_application_by_laa_reference(
        self, laa_reference: str
    ) -> Application | None:
        laa_reference = laa_reference.strip().upper()
        application = self.session.exec(
            select(Application).where(Application.laa_reference == laa_reference)
        ).first()
        logger.info(
            "Application lookup completed",
            extra=build_log_extra(
                event="application_repository_get_completed",
                laa_reference=laa_reference,
                found=application is not None,
            ),
        )
        return application

    def list_applications(self) -> list[Application]:
        return self.session.exec(select(Application)).all()

    def list_public_bodies(self) -> list[PublicBody]:
        return self.session.exec(select(PublicBody)).all()

    def search_applications(
        self,
        laa_reference: str,
        firm_code: str,
        office_codes: frozenset[str],
        merits_decision: MeritsDecision | None = None,
    ) -> list[Application]:
        laa_reference = laa_reference.strip().upper()
        statement = (
            select(Application)
            .join(Deceased, Application.deceased_id == Deceased.deceased_id)
            .join(Provider, Application.provider_id == Provider.provider_id)
            .join(
                ApplicationProceeding,
                Application.application_id == ApplicationProceeding.application_id,
            )
            .where(Application.laa_reference == laa_reference)
            .where(Provider.firm_code == firm_code)
            .where(Provider.office_id.in_(office_codes))
        )

        if merits_decision is not None:
            statement = statement.where(
                ApplicationProceeding.merits_decision == merits_decision
            )

        return list(self.session.exec(statement).all())

    def create_application(
        self, request: ApplicationCreate, firm_code: str
    ) -> Application:
        application_proceeding = ApplicationProceeding(
            proceeding_id=ProceedingId(request.proceeding.proceeding_id)
        )

        public_bodies_to_add = []

        for public_body in request.publicBodies:
            public_bodies_to_add.append(
                ApplicationPublicBody(
                    public_body_id=PublicBodyId(public_body.public_body_id)
                )
            )

        correspondence_address = None
        if request.client.correspondence_address is not None:
            correspondence_address = Address(
                **request.client.correspondence_address.model_dump()
            )
            self.session.add(correspondence_address)

        home_address_id = None
        if request.client.home_address is not None:
            home_address_to_add = Address(**request.client.home_address.model_dump())
            self.session.add(home_address_to_add)
            self.session.flush()
            self.session.refresh(home_address_to_add)
            home_address_id = home_address_to_add.address_id
        else:
            self.session.flush()

        correspondence_address_id = None
        if correspondence_address is not None:
            self.session.refresh(correspondence_address)
            correspondence_address_id = correspondence_address.address_id

        client_data = request.client.model_dump(
            exclude={"correspondence_address", "home_address"}
        )
        client_data["correspondence_address_source"] = AddressSource(
            client_data["correspondence_address_source"]
        )

        new_client = Client(
            **client_data,
            correspondence_address_id=correspondence_address_id,
            home_address_id=home_address_id,
            correspondence_recipient_type=(
                request.client.correspondence_recipient.recipient_type
                if request.client.correspondence_recipient is not None
                else None
            ),
            correspondence_recipient_name=(
                request.client.correspondence_recipient.recipient_name
                if request.client.correspondence_recipient is not None
                else None
            ),
        )
        self.session.add(new_client)
        self.session.flush()
        self.session.refresh(new_client)

        new_deceased = Deceased(
            deceased_first_name=request.deceased.deceased_first_name,
            deceased_last_name=request.deceased.deceased_last_name,
            deceased_date_of_birth=request.deceased.deceased_date_of_birth,
            deceased_date_of_death=request.deceased.deceased_date_of_death,
            coroners_reference=request.deceased.coroners_reference,
            further_information=request.deceased.further_information,
            client_relationship_to_deceased=request.deceased.client_relationship_to_deceased,
            client_id=new_client.client_id,
        )
        self.session.add(new_deceased)
        self.session.flush()
        self.session.refresh(new_deceased)

        new_provider = Provider(
            firm_code=firm_code,
            office_id=request.provider.office_id,
            email_address=request.provider.email_address,
        )
        self.session.add(new_provider)
        self.session.flush()
        self.session.refresh(new_provider)

        new_application = Application(
            client_id=new_client.client_id,
            deceased_id=new_deceased.deceased_id,
            proceeding=application_proceeding,
            public_bodies=public_bodies_to_add,
            provider_id=new_provider.provider_id,
            coroners_letter_id=request.coroners_letter_id,
            laa_reference=self._get_laa_reference(),
        )
        self.session.add(new_application)
        self.session.flush()
        self.session.refresh(new_application)
        logger.info(
            "Application created in repository",
            extra=build_log_extra(
                event="application_repository_create_completed",
                laa_reference=new_application.laa_reference,
                firm_code=firm_code,
            ),
        )
        return new_application

    def _get_laa_reference(self, attempt: int = 0) -> str:
        if attempt >= self.GENERATE_LAA_REFERENCE_ATTEMPTS:
            raise RuntimeError("Maximum attempts reached for generating LAA reference")
        laa_reference = self._generate_laa_reference()
        if self.reference_rules.contains_banned_word(
            laa_reference.replace("-", "")
        ) or self.session.scalar(
            select(exists().where(Application.laa_reference == laa_reference))
        ):
            return self._get_laa_reference(attempt + 1)
        return laa_reference

    def _generate_laa_reference(self) -> str:
        """
        Generates a unique LAA reference number in the format 'INQ-XXX-XXX'
        """
        # [A-Z0-9]{3}-[A-Z0-9]{3} where each X is a random uppercase letter or digit.
        # Exclude ambiguous characters like I, O, 0, 1 to avoid confusion.
        return f"INQ-{self._random_chars()}-{self._random_chars()}"

    def _random_chars(self):
        return "".join(
            random.choice(self.reference_rules.allowed_characters)  # nosec B311
            for _ in range(3)
        )

    @staticmethod
    def _sort_duplicate_applications(
        applications: list[Application],
    ) -> list[Application]:
        status_priority = {
            MeritsDecision.SUBMITTED: 0,
            MeritsDecision.GRANTED: 1,
            MeritsDecision.REFUSED: 2,
        }
        return sorted(
            applications,
            key=lambda app: (
                status_priority[MeritsDecision(app.proceeding.merits_decision)],
                app.created_at,
            ),
        )

    def commit(self) -> None:
        self.session.commit()

    def rollback(self) -> None:
        self.session.rollback()

    def save_uploaded_coroners_letter(
        self,
        coroners_letter: CoronersLetter,
    ) -> uuid.UUID:
        coroners_letter_model = CoronersLetterModel(
            sds_file_name=coroners_letter.sds_file_name,
            file_name=coroners_letter.file_name,
            office_id=coroners_letter.office_id,
        )
        self.session.add(coroners_letter_model)
        self.session.flush()
        coroners_letter_id = coroners_letter_model.coroners_letter_id
        self.session.commit()

        logger.info(
            "Coroners letter persisted",
            extra=build_log_extra(
                event="application_repository_coroners_letter_saved",
                coroners_letter_id=str(coroners_letter_id),
            ),
        )

        return coroners_letter_id

    def get_coroners_letter_by_id(
        self,
        coroners_letter_id: uuid.UUID,
    ) -> CoronersLetter | None:
        coroners_letter_model = self.session.get(
            CoronersLetterModel, coroners_letter_id
        )
        if coroners_letter_model is None:
            return None
        is_submitted = self.session.exec(
            select(coroners_letter_is_submitted()).where(
                CoronersLetterModel.coroners_letter_id == coroners_letter_id
            )
        ).one()
        return CoronersLetter(
            sds_file_name=coroners_letter_model.sds_file_name,
            file_name=coroners_letter_model.file_name,
            office_id=coroners_letter_model.office_id,
            is_submitted=bool(is_submitted),
        )

    def delete_coroners_letter_by_id(
        self,
        coroners_letter_id: uuid.UUID,
    ) -> bool:
        coroners_letter_model = self.session.get(
            CoronersLetterModel, coroners_letter_id
        )
        if coroners_letter_model is None:
            logger.info(
                "Coroners letter delete requested for missing id",
                extra=build_log_extra(
                    event="application_repository_coroners_letter_delete_not_found",
                    coroners_letter_id=str(coroners_letter_id),
                ),
            )
            return False
        self.session.delete(coroners_letter_model)
        self.session.flush()
        self.session.commit()
        logger.info(
            "Coroners letter deleted in repository",
            extra=build_log_extra(
                event="application_repository_coroners_letter_delete_completed",
                coroners_letter_id=str(coroners_letter_id),
            ),
        )
        return True

    def update_decision(
        self,
        proceeding: ApplicationProceeding,
    ) -> None:
        self.session.add(proceeding)
        self.session.flush()
        logger.info(
            "Application decision updated",
            extra=build_log_extra(
                event="application_repository_update_decision_completed",
                application_id=proceeding.application_id,
                merits_decision=proceeding.merits_decision,
            ),
        )

    def update_public_bodies(
        self, application: Application, public_body_ids: list[PublicBodyId]
    ) -> None:
        application.public_bodies = [
            ApplicationPublicBody(public_body_id=pb_id) for pb_id in public_body_ids
        ]
        self.session.add(application)
        self.session.flush()
        logger.info(
            "Application public bodies updated",
            extra=build_log_extra(
                event="application_repository_update_public_bodies_completed",
                laa_reference=application.laa_reference,
                public_bodies=[pb.name for pb in public_body_ids],
            ),
        )

    def get_pending_applications(self) -> list[Application]:
        statement = (
            select(Application)
            .join(
                ApplicationProceeding,
                Application.application_id == ApplicationProceeding.application_id,
            )
            .where(ApplicationProceeding.merits_decision == "SUBMITTED")
            .options(
                joinedload(Application.provider),
                joinedload(Application.proceeding).joinedload(
                    ApplicationProceeding.proceeding
                ),
            )
            .order_by(Application.created_at.asc())
        )
        return list(self.session.exec(statement).unique().all())

    def get_application_backlog_records(self) -> list[ApplicationBacklogRecord]:
        applications = self.get_pending_applications()
        if not applications:
            return []

        laa_references_by_application_id: dict[int, str] = {}
        for application in applications:
            if application.application_id is None:
                raise LookupError("Pending application is missing its application ID")
            laa_references_by_application_id[application.application_id] = (
                application.laa_reference
            )

        pending_application_ids = list(laa_references_by_application_id)
        pending_duplicate_relationships = (
            select(
                DuplicateApplicationRecord.application_id,
                DuplicateApplicationRecord.duplicate_application_id,
            )
            .where(
                DuplicateApplicationRecord.application_id.in_(pending_application_ids),
                DuplicateApplicationRecord.duplicate_application_id.in_(
                    pending_application_ids
                ),
                DuplicateApplicationRecord.application_id
                != DuplicateApplicationRecord.duplicate_application_id,
            )
            .subquery()
        )
        duplicates_of_applications = select(
            pending_duplicate_relationships.c.application_id,
            pending_duplicate_relationships.c.duplicate_application_id,
        )
        applications_they_duplicate = select(
            pending_duplicate_relationships.c.duplicate_application_id,
            pending_duplicate_relationships.c.application_id,
        )
        applications_by_id: dict[int, Application] = {
            app.application_id: app for app in applications
        }
        duplicate_applications_by_application_id: dict[int, list[Application]] = {
            application_id: [] for application_id in pending_application_ids
        }

        for application_id, duplicate_application_id in self.session.exec(
            duplicates_of_applications.union(applications_they_duplicate)
        ).all():
            duplicate_applications_by_application_id[application_id].append(
                applications_by_id[duplicate_application_id]
            )

        return [
            ApplicationBacklogRecord(
                laa_reference=application.laa_reference,
                merits_decision=application.proceeding.merits_decision,
                created_at=application.created_at,
                firm_code=application.provider.firm_code,
                office_id=application.provider.office_id,
                proceeding_description=application.proceeding.proceeding_description,
                matter_type=application.proceeding.matter_type,
                potential_duplicate_applications=[
                    dup.laa_reference
                    for dup in self._sort_duplicate_applications(
                        duplicate_applications_by_application_id[application_id]
                    )
                ],
            )
            for application_id, application in zip(
                pending_application_ids, applications, strict=True
            )
        ]

    def identify_duplicates(self, application_id: int) -> list[int]:
        application = self.session.get(Application, application_id)
        if not application:
            raise LookupError(f"Application with id {application_id} does not exist")

        new_deceased = application.deceased

        # A name match counts as only one match, so while the threshold is 2 or more a
        # duplicate must also match on at least one of these. Finding those candidates in
        # SQL keeps the name comparison, which SQL cannot do reliably, out of the query.
        has_a_non_name_match = or_(
            Deceased.deceased_date_of_birth == new_deceased.deceased_date_of_birth,
            Deceased.deceased_date_of_death == new_deceased.deceased_date_of_death,
            (
                Deceased.coroners_reference == new_deceased.coroners_reference
                if new_deceased.coroners_reference != ""
                else false()
            ),
        )

        candidates = self.session.exec(
            select(Application.application_id, Deceased)
            .join(Deceased, Application.deceased_id == Deceased.deceased_id)
            .join(
                ApplicationProceeding,
                Application.application_id == ApplicationProceeding.application_id,
            )
            .where(Application.application_id != application_id)
            .where(
                ApplicationProceeding.merits_decision.in_(
                    self.ELIGIBLE_DUPLICATE_STATUS
                )
            )
            .where(has_a_non_name_match)
            .order_by(Application.application_id)
        ).all()

        return [
            candidate_id
            for candidate_id, candidate in candidates
            if self._count_matching_details(new_deceased, candidate)
            >= self.DUPLICATE_MATCH_THRESHOLD
        ]

    @staticmethod
    def _count_matching_details(new_deceased: Deceased, other: Deceased) -> int:
        """How many of the four matching details the two deceased records share.

        The details are date of birth, date of death, coroner's reference and name.
        """
        has_name_match = names_match(
            other.deceased_first_name, new_deceased.deceased_first_name
        ) and names_match(other.deceased_last_name, new_deceased.deceased_last_name)
        return sum(
            [
                other.deceased_date_of_birth == new_deceased.deceased_date_of_birth,
                other.deceased_date_of_death == new_deceased.deceased_date_of_death,
                new_deceased.coroners_reference != ""
                and other.coroners_reference == new_deceased.coroners_reference,
                has_name_match,
            ]
        )

    def create_duplicate_records(
        self, application_id: int, duplicate_application_ids: list[int]
    ) -> None:
        if not duplicate_application_ids:
            return

        logger.info(
            "Creating duplicate records in db",
            extra=build_log_extra(
                event="create_duplicate_records_started",
                application_id=application_id,
                duplicate_count=len(duplicate_application_ids),
            ),
        )
        duplicate_records = [
            DuplicateApplicationRecord(
                application_id=application_id,
                duplicate_application_id=duplicate_application_id,
            )
            for duplicate_application_id in duplicate_application_ids
        ]

        self.session.add_all(duplicate_records)
        self.session.flush()

        logger.info(
            "Added duplicate records in db",
            extra=build_log_extra(
                event="added_duplicate_records_success",
                duplicate_count=len(duplicate_records),
            ),
        )

    def get_potential_duplicate_application_ids(self, application_id: int) -> list[int]:
        application_proceeding = aliased(ApplicationProceeding)
        duplicate_proceeding = aliased(ApplicationProceeding)

        duplicates_of_application = (
            select(DuplicateApplicationRecord.duplicate_application_id)
            .where(DuplicateApplicationRecord.application_id == application_id)
            .join(
                application_proceeding,
                DuplicateApplicationRecord.application_id
                == application_proceeding.application_id,
            )
            .where(application_proceeding.merits_decision == MeritsDecision.SUBMITTED)
            .join(
                duplicate_proceeding,
                DuplicateApplicationRecord.duplicate_application_id
                == duplicate_proceeding.application_id,
            )
            .where(
                duplicate_proceeding.merits_decision.in_(self.ELIGIBLE_DUPLICATE_STATUS)
            )
        )

        applications_it_duplicates = (
            select(DuplicateApplicationRecord.application_id)
            .where(
                DuplicateApplicationRecord.duplicate_application_id == application_id
            )
            .join(
                application_proceeding,
                DuplicateApplicationRecord.duplicate_application_id
                == application_proceeding.application_id,
            )
            .where(application_proceeding.merits_decision == MeritsDecision.SUBMITTED)
            .join(
                duplicate_proceeding,
                DuplicateApplicationRecord.application_id
                == duplicate_proceeding.application_id,
            )
            .where(
                duplicate_proceeding.merits_decision.in_(self.ELIGIBLE_DUPLICATE_STATUS)
            )
        )

        combined = self.session.scalars(
            duplicates_of_application.union(applications_it_duplicates)
        ).all()
        return list(set(combined))

    def get_duplicate_applications_by_ids(
        self, application_ids: list[int]
    ) -> list[Application]:
        if not application_ids:
            return []

        result = self.session.exec(
            select(Application).where(Application.application_id.in_(application_ids))
        ).all()

        if len(result) != len(application_ids):
            raise LookupError(
                "Some application IDs for duplicate applications could not be found in the database"
            )

        return self._sort_duplicate_applications(list(result))
