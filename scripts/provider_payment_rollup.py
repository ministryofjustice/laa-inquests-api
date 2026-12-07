"""Run the provider payment recovery drill against a private PostgreSQL cluster."""

import argparse
import json
import os
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlmodel import Session

from app.adapters.application_repository_adapter import ApplicationRepositoryAdapter
from app.adapters.claim_repository_adapter import ClaimRepositoryAdapter
from app.adapters.drill_provider_rollup_adapter import DrillProviderRollupAdapter
from app.adapters.history_event_repository_adapter import HistoryEventRepositoryAdapter
from app.contexts.user import set_entra_user_context
from app.use_cases.pay_in_full_claim import PayInFullClaimCommand, PayInFullClaimUseCase
from tests.e2e.factories import (
    create_application_in_db,
    create_claim_in_db,
    create_provider_in_db,
)

BASE_REVISION = "idds_1282_last_working_date"
DRILL_REVISION = "d8a0c7e41f52"
DATABASE = "provider_rollup_drill"
USERNAME = "drill"
SUBMISSION_DATE = datetime(2026, 12, 7, tzinfo=UTC)
MARKER = ".provider-payment-rollup-drill"
BACKUP = "pre-drill.dump"
EXPECTED = "expected-invoices.json"


def _pg(*args: str | Path) -> None:
    env = {key: value for key, value in os.environ.items() if not key.startswith("PG")}
    subprocess.run(args, env=env, check=True, stdout=sys.stderr)


def _connect_args(workdir: Path) -> list[str]:
    return ["-h", str(workdir / "socket"), "-p", "5432", "-U", USERNAME]


def _engine(workdir: Path) -> Engine:
    return create_engine(
        "postgresql+psycopg2://",
        connect_args={
            "host": str(workdir / "socket"),
            "hostaddr": "",
            "port": 5432,
            "user": USERNAME,
            "dbname": DATABASE,
            "sslmode": "disable",
        },
    )


def _check_cluster(engine: Engine, workdir: Path) -> None:
    with engine.connect() as connection:
        data_directory, tcp_address = connection.execute(
            text("SELECT current_setting('data_directory'), inet_server_addr()")
        ).one()
    if tcp_address is not None or Path(data_directory).resolve() != workdir / "data":
        raise RuntimeError("Refusing to use a PostgreSQL server outside this drill.")


def _migrate(engine: Engine, revision: str, *, downgrade: bool = False) -> None:
    config = Config("alembic.ini")
    config.cmd_opts = SimpleNamespace(x=["provider_payment_rollup_drill=1"])
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        migrate = command.downgrade if downgrade else command.upgrade
        migrate(config, revision)


def _approve(session: Session, case: int, gross: str, *, rollup: bool = False) -> None:
    claims = ClaimRepositoryAdapter(session)
    use_case = PayInFullClaimUseCase(
        application_lookup_port=ApplicationRepositoryAdapter(session),
        get_claim_by_id_port=claims,
        create_claim_decision_port=claims,
        create_claim_decision_amount_port=claims,
        update_claim_status_port=claims,
        create_history_event_port=HistoryEventRepositoryAdapter(session),
        provider_details_port=Mock(
            get_firm_name=Mock(return_value="Synthetic Provider")
        ),
        gov_notify_port=Mock(),
        get_claims_for_application_port=claims,
        get_payment_extracts_for_claim_port=claims,
        create_payment_extract_port=DrillProviderRollupAdapter(session)
        if rollup
        else claims,
    )
    set_entra_user_context(None, "Synthetic Drill Caseworker")
    use_case.execute(
        PayInFullClaimCommand(
            laa_reference=f"INQ-DRL-{case:03d}",
            claim_reference=f"INQC-D000-{case:04d}",
            profit_cost_net=(Decimal(gross) / Decimal("1.20")).quantize(
                Decimal("0.01")
            ),
            profit_cost_gross=Decimal(gross),
            disbursement_net=Decimal("0.00"),
            disbursement_gross=Decimal("0.00"),
        )
    )


def _snapshot(engine: Engine) -> str:
    with engine.connect() as connection:
        rows = connection.execute(
            text(
                "SELECT * FROM claim_payment_extract ORDER BY claim_id, sequence_number"
            )
        ).mappings()
        return json.dumps([dict(row) for row in rows], default=str, indent=2)


def _seed(engine: Engine, workdir: Path) -> None:
    _migrate(engine, BASE_REVISION)
    with Session(engine) as session:
        provider = create_provider_in_db(session, email_address="drill@example.invalid")
        provider_id = provider.provider_id
        for case in (1, 2, 3):
            application = create_application_in_db(
                session, provider_id=provider_id, laa_reference=f"INQ-DRL-{case:03d}"
            )
            create_claim_in_db(
                session,
                application_id=application.application_id,
                claim_reference=f"INQC-D000-{case:04d}",
                submission_date=SUBMISSION_DATE,
            )
        _approve(session, 1, "100.00")
        _approve(session, 2, "60.00")
    (workdir / EXPECTED).write_text(_snapshot(engine) + "\n", encoding="utf-8")
    _pg("pg_dump", *_connect_args(workdir), "-Fc", "-f", workdir / BACKUP, DATABASE)


def _report(engine: Engine) -> None:
    with engine.connect() as connection:
        rows = connection.execute(
            text("""
                SELECT provider_id, invoice_date, invoice_type, tax_code, invoice_amount
                FROM claim_payment_extract
                ORDER BY provider_id, invoice_date, invoice_type, tax_code
            """)
        ).mappings()
        print(json.dumps([dict(row) for row in rows], default=str, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "seed",
            "trigger",
            "report",
            "approve",
            "downgrade",
            "reset",
            "verify",
            "stop",
        ),
    )
    parser.add_argument("workdir", type=Path)
    args = parser.parse_args()
    workdir = args.workdir.resolve()
    data = workdir / "data"

    if args.action == "seed":
        workdir.mkdir(mode=0o700)
        (workdir / MARKER).touch()
        socket = workdir / "socket"
        socket.mkdir(mode=0o700)
        _pg(
            "initdb",
            "-D",
            data,
            "-U",
            USERNAME,
            "--auth-local=trust",
            "--auth-host=reject",
            "--no-locale",
            "--encoding=UTF8",
        )
        options = shlex.join(
            [
                "-p",
                "5432",
                "-c",
                "listen_addresses=",
                "-c",
                f"unix_socket_directories={socket}",
            ]
        )
        _pg(
            "pg_ctl",
            "-D",
            data,
            "-l",
            workdir / "postgres.log",
            "-o",
            options,
            "-w",
            "start",
        )
        _pg("createdb", *_connect_args(workdir), DATABASE)
    if not (workdir / MARKER).is_file():
        parser.error("Not a drill directory; use seed with a new directory under /tmp.")
    if args.action == "stop":
        _pg("pg_ctl", "-D", data, "-m", "fast", "-w", "stop")
        return

    engine = _engine(workdir)
    try:
        _check_cluster(engine, workdir)
        if args.action == "seed":
            _seed(engine, workdir)
        elif args.action == "trigger":
            if not (workdir / BACKUP).is_file() or not (workdir / EXPECTED).is_file():
                parser.error("Seed must complete before triggering the drill.")
            _migrate(engine, DRILL_REVISION)
        elif args.action == "report":
            _report(engine)
        elif args.action == "approve":
            with Session(engine) as session:
                _approve(session, 3, "40.00", rollup=True)
        elif args.action == "downgrade":
            _migrate(engine, BASE_REVISION, downgrade=True)
        elif args.action == "reset":
            engine.dispose()
            _pg(
                "pg_restore",
                *_connect_args(workdir),
                "--exit-on-error",
                "--clean",
                "--if-exists",
                "--create",
                "--dbname=postgres",
                workdir / BACKUP,
            )
        elif args.action == "verify":
            recovered = json.loads(_snapshot(engine))
            expected = json.loads((workdir / EXPECTED).read_text(encoding="utf-8"))
            if recovered != expected:
                raise RuntimeError(
                    "Recovered invoice rows do not match expected-invoices.json."
                )
            print(json.dumps(recovered, indent=2))
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
