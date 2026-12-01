"""Backfill last_working_date on legacy final bill claims.

Final bill claims submitted before last_working_date was captured have no value.
This gives each one a random date within BACKFILL_WINDOW_DAYS before its
submission date so the caseworker UI has something sensible to display.

Dry run by default; pass --apply to write. Only claims with no value are
touched, so it is safe to re-run. Refuses to run in production.

Usage:
    python bin/one_off/backfill_last_working_date.py           # dry run
    python bin/one_off/backfill_last_working_date.py --apply   # write changes
"""

import argparse
import logging
import os
import random
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta

# Add the repository root to sys.path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

from sqlmodel import Session, select

from app.config import Config
from app.db import CustomSessionLocal
from app.models.claim.enums import ClaimType
from app.models.claim.index import Claim

BACKFILL_WINDOW_DAYS = 90
PRODUCTION_ENVIRONMENTS = frozenset({"prod", "production"})

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class BackfilledClaim:
    claim_reference: str
    submission_date: datetime
    last_working_date: date


def random_last_working_date(submission_date: datetime, rng: random.Random) -> date:
    days_before = rng.randint(0, BACKFILL_WINDOW_DAYS)
    return submission_date.date() - timedelta(days=days_before)


def backfill_last_working_date(
    session: Session, *, apply: bool, rng: random.Random
) -> list[BackfilledClaim]:
    claims = session.exec(
        select(Claim)
        .where(Claim.claim_type_id == ClaimType.FINAL_BILL)
        .where(Claim.last_working_date.is_(None))
        .order_by(Claim.claim_id)
    ).all()

    backfilled = []
    for claim in claims:
        claim.last_working_date = random_last_working_date(claim.submission_date, rng)
        backfilled.append(
            BackfilledClaim(
                claim_reference=claim.claim_reference,
                submission_date=claim.submission_date,
                last_working_date=claim.last_working_date,
            )
        )

    if apply:
        session.commit()
    else:
        session.rollback()

    return backfilled


def main(
    argv: Sequence[str] | None = None,
    *,
    environment: str | None = None,
    session_factory: Callable[[], Session] = CustomSessionLocal,
    rng: random.Random | None = None,
) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--apply", action="store_true", help="write changes (default is a dry run)"
    )
    args = parser.parse_args(argv)

    environment = environment if environment is not None else Config.ENVIRONMENT
    if environment.strip().lower() in PRODUCTION_ENVIRONMENTS:
        logger.error("Refusing to backfill last_working_date in %s", environment)
        return 1

    with session_factory() as session:
        backfilled = backfill_last_working_date(
            session,
            apply=args.apply,
            rng=rng or random.Random(),  # nosec B311
        )

    mode = "Updated" if args.apply else "Dry run: would update"
    for item in backfilled:
        logger.info(
            "%s %s: submitted %s, last working date %s",
            mode,
            item.claim_reference,
            item.submission_date.date().isoformat(),
            item.last_working_date.isoformat(),
        )
    logger.info("%s %d final bill claim(s)", mode, len(backfilled))
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(main())
