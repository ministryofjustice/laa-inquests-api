import random
from datetime import UTC, date, datetime, timedelta

import pytest
from sqlmodel import Session, select

from app.models.application.index import Application
from app.models.claim.enums import ClaimType
from app.models.claim.index import Claim
from bin.one_off.backfill_last_working_date import (
    BACKFILL_WINDOW_DAYS,
    backfill_last_working_date,
    random_last_working_date,
)
from tests.factories import create_claim

SUBMISSION_DATE = datetime(2026, 3, 15, 10, 30, tzinfo=UTC)
EXISTING_LAST_WORKING_DATE = date(2026, 1, 10)


def _add_claim(
    session: Session,
    application: Application,
    claim_reference: str,
    claim_type: ClaimType = ClaimType.FINAL_BILL,
    last_working_date: date | None = None,
) -> str:
    create_claim(
        session,
        application_id=application.application_id,
        claim_reference=claim_reference,
        claim_type_id=claim_type,
        submission_date=SUBMISSION_DATE,
        last_working_date=last_working_date,
    )
    return claim_reference


def _last_working_date(session: Session, claim_reference: str) -> date | None:
    session.expire_all()
    return session.exec(
        select(Claim.last_working_date).where(Claim.claim_reference == claim_reference)
    ).one()


def _assert_within_window(value: date) -> None:
    submitted_on = SUBMISSION_DATE.date()
    assert submitted_on - timedelta(days=BACKFILL_WINDOW_DAYS) <= value
    assert value <= submitted_on


class TestPicksRandomLastWorkingDate:
    @pytest.mark.parametrize("seed", range(50))
    def test_random_last_working_date_is_within_window_before_submission_date(
        self, seed
    ):
        _assert_within_window(
            random_last_working_date(SUBMISSION_DATE, random.Random(seed))
        )


class TestBackfillsFinalBillClaimsMissingLastWorkingDate:
    def test_apply_writes_last_working_date(self, session, seeded_application):
        reference = _add_claim(session, seeded_application, "INQC-0000-0001")

        backfilled = backfill_last_working_date(
            session, apply=True, rng=random.Random(1)
        )

        stored = _last_working_date(session, reference)
        assert [item.claim_reference for item in backfilled] == [reference]
        assert backfilled[0].last_working_date == stored
        _assert_within_window(stored)

    def test_dry_run_does_not_write(self, session, seeded_application):
        reference = _add_claim(session, seeded_application, "INQC-0000-0001")

        backfilled = backfill_last_working_date(
            session, apply=False, rng=random.Random(1)
        )

        assert [item.claim_reference for item in backfilled] == [reference]
        assert _last_working_date(session, reference) is None

    @pytest.mark.parametrize(
        "claim_type", [ClaimType.PAYMENT_ON_ACCOUNT, ClaimType.NIL_BILL]
    )
    def test_ignores_other_claim_types(self, session, seeded_application, claim_type):
        reference = _add_claim(
            session, seeded_application, "INQC-0000-0001", claim_type=claim_type
        )

        backfilled = backfill_last_working_date(
            session, apply=True, rng=random.Random(1)
        )

        assert backfilled == []
        assert _last_working_date(session, reference) is None

    def test_keeps_existing_last_working_date(self, session, seeded_application):
        reference = _add_claim(
            session,
            seeded_application,
            "INQC-0000-0001",
            last_working_date=EXISTING_LAST_WORKING_DATE,
        )

        backfilled = backfill_last_working_date(
            session, apply=True, rng=random.Random(1)
        )

        assert backfilled == []
        assert _last_working_date(session, reference) == EXISTING_LAST_WORKING_DATE

    def test_second_run_changes_nothing(self, session, seeded_application):
        reference = _add_claim(session, seeded_application, "INQC-0000-0001")
        backfill_last_working_date(session, apply=True, rng=random.Random(1))
        first_value = _last_working_date(session, reference)

        backfilled = backfill_last_working_date(
            session, apply=True, rng=random.Random(2)
        )

        assert backfilled == []
        assert _last_working_date(session, reference) == first_value
