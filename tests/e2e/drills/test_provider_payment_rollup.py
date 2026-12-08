import csv
import json
import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg2
import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, create_engine

from app import api
from app.auth.rbac import Role
from app.db import get_session
from app.models.claim.enums import ClaimType, POAType
from tests.e2e.factories import create_claim_in_db, get_application_id

POSTGRES_TOOLS = ("initdb", "pg_ctl", "createdb", "pg_dump", "pg_restore")
ROLLUP = {
    "provider_id": 1,
    "invoice_date": "2026-12-07",
    "invoice_type": "FINAL_BILL_FEES",
    "tax_code": "GB_VAT_20",
}


@pytest.mark.skipif(
    os.geteuid() == 0 or not all(shutil.which(tool) for tool in POSTGRES_TOOLS),
    reason="requires local PostgreSQL tools and a non-root user",
)
def test_provider_rollup_loses_invoice_identity_and_requires_backup_restore(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TemporaryDirectory(prefix="rollup-", dir="/tmp") as temp:
        workdir = Path(temp) / "drill"

        def database_env() -> dict[str, str]:
            return os.environ | {
                "DB_HOST": "",
                "DB_PORT": "5432",
                "DB_USER": "drill",
                "DB_PASSWORD": "",
                # An explicit Unix socket keeps the stock CLI off TCP.
                "DB_NAME": f"provider_rollup_drill?host={workdir / 'socket'}",
                "DB_SSLMODE": "disable",
                "PGHOSTADDR": "",
            }

        def drill(action: str, *, check: bool = True) -> subprocess.CompletedProcess:
            result = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "scripts.provider_payment_rollup",
                    action,
                    workdir,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if check:
                assert result.returncode == 0, result.stderr
            return result

        def query(sql: str) -> list[tuple]:
            with (
                psycopg2.connect(
                    host=str(workdir / "socket"),
                    hostaddr="",
                    port=5432,
                    user="drill",
                    dbname="provider_rollup_drill",
                ) as connection,
                connection.cursor() as cursor,
            ):
                cursor.execute(sql)
                return cursor.fetchall()

        def claims() -> list[tuple]:
            return query("SELECT * FROM claim ORDER BY claim_id")

        def decisions() -> list[tuple]:
            return query("SELECT * FROM claim_decision ORDER BY claim_decision_id")

        def decision_amounts() -> list[tuple]:
            return query(
                "SELECT * FROM claim_decision_amount ORDER BY claim_decision_id"
            )

        def assert_report(total: str) -> None:
            assert json.loads(drill("report").stdout) == [
                ROLLUP | {"invoice_amount": total}
            ]
            assert query(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = 'claim_payment_extract' "
                "ORDER BY column_name"
            ) == [(name,) for name in sorted(ROLLUP.keys() | {"invoice_amount"})]

        def seed() -> subprocess.CompletedProcess:
            return subprocess.run(
                [sys.executable, "-m", "bin.seed_provider_payment_rollup"],
                env=database_env(),
                capture_output=True,
                text=True,
                check=False,
            )

        try:
            drill("prepare")
            premature = seed()
            assert premature.returncode != 0
            assert "d8a0c7e41f52" in premature.stderr
            assert query("SELECT count(*) FROM claim_payment_extract") == [(0,)]
            drill("backup")
            drill("trigger")
            for _ in range(2):
                result = seed()
                assert result.returncode == 0, result.stderr
                assert query(
                    "SELECT count(*) FROM claim WHERE status_id = 'PAY_IN_FULL'"
                ) == [(1000,)]
                assert query("SELECT count(*) FROM claim_payment_extract") == [(500,)]
                assert query(
                    "SELECT sum(invoice_amount) FROM claim_payment_extract"
                ) == query("SELECT sum(profit_cost_gross) FROM claim_decision_amount")
        finally:
            if (workdir / "data" / "postmaster.pid").exists():
                drill("stop")

        workdir = Path(temp) / "recovery"
        try:
            drill("seed")
            assert query("SELECT status_id FROM claim ORDER BY claim_id") == [
                ("PAY_IN_FULL",),
                ("PAY_IN_FULL",),
                ("SUBMITTED",),
            ]
            expected_invoice_file = workdir / "expected-invoices.json"
            expected_invoices = json.loads(expected_invoice_file.read_text())
            assert {row["invoice_amount"] for row in expected_invoices} == {
                "100.00",
                "60.00",
            }
            assert {row["invoice_number"] for row in expected_invoices} == {
                "INQC-D000-0001_001",
                "INQC-D000-0002_001",
            }
            assert {row["sequence_number"] for row in expected_invoices} == {1}
            assert len({row["claim_id"] for row in expected_invoices}) == 2
            assert query(
                "SELECT count(DISTINCT c.application_id), count(DISTINCT a.provider_id) "
                "FROM claim_payment_extract e JOIN claim c USING (claim_id) "
                "JOIN application a USING (application_id)"
            ) == [(2, 1)]
            pre_drill_claims, pre_drill_decisions = claims(), decisions()
            pre_drill_amounts = decision_amounts()

            upgrade = subprocess.run(
                [sys.executable, "-m", "alembic", "upgrade", "head"],
                env=database_env(),
                capture_output=True,
                text=True,
                check=False,
            )
            assert upgrade.returncode == 0, upgrade.stderr
            assert query("SELECT version_num FROM alembic_version") == [
                ("d8a0c7e41f52",)
            ]
            assert_report("160.00")
            assert claims() == pre_drill_claims
            assert decisions() == pre_drill_decisions
            assert decision_amounts() == pre_drill_amounts

            engine = create_engine(
                "postgresql+psycopg2://",
                connect_args={
                    "host": str(workdir / "socket"),
                    "hostaddr": "",
                    "port": 5432,
                    "user": "drill",
                    "dbname": "provider_rollup_drill",
                },
            )

            def drill_session():
                with Session(engine) as session:
                    yield session

            try:
                monkeypatch.setitem(
                    api.dependency_overrides, get_session, drill_session
                )
                approval = client.patch(
                    "/applications/INQ-DRL-003/claims/INQC-D000-0003/pay-in-full",
                    json={
                        "profitCostNet": "33.33",
                        "profitCostGross": "40.00",
                        "disbursementNet": "0.00",
                        "disbursementGross": "0.00",
                    },
                    headers={"Authorization": f"Bearer {Role.CLAIMS_CASEWORKER.value}"},
                )
                assert approval.status_code == 204, approval.text

                for route in ("payment-extract", "ogd-costs"):
                    report = client.get(
                        f"/reports/{route}",
                        params={"from": "2026-12-07", "to": "2026-12-07"},
                        headers={"Authorization": f"Bearer {Role.FINANCE.value}"},
                    )
                    assert report.status_code == 200, report.text
                    assert report.headers["content-type"].startswith("text/csv")
                    assert "report-only.csv" in report.headers["content-disposition"]
                    assert list(csv.DictReader(report.text.splitlines())) == [
                        ROLLUP | {"provider_id": "1", "provider_total_gbp": "200.00"}
                    ]
                assert_report("200.00")
                assert query(
                    "SELECT count(*) FROM claim WHERE status_id = 'PAY_IN_FULL'"
                ) == [(3,)]
                assert len(decisions()) == len(pre_drill_decisions) + 1

                downgrade = drill("downgrade", check=False)
                assert downgrade.returncode != 0
                assert "restore the pre-drill backup" in downgrade.stderr
                assert_report("200.00")

                # The submitted POA amount differs from the approved amount so
                # the refund proves it uses the decision, not the submission.
                with Session(engine) as session:
                    application_id = get_application_id(session, "INQ-DRL-003")
                    create_claim_in_db(
                        session,
                        application_id=application_id,
                        submission_date=datetime(2026, 12, 7, tzinfo=UTC),
                        claim_reference="INQC-D000-0010",
                        claim_type=ClaimType.PAYMENT_ON_ACCOUNT,
                        poa_type=POAType.PROFIT_COST,
                    )
                    create_claim_in_db(
                        session,
                        application_id=application_id,
                        submission_date=datetime(2026, 12, 7, tzinfo=UTC),
                        claim_reference="INQC-D000-0011",
                    )
                for ref, amounts in (
                    (
                        "INQC-D000-0010",
                        {"profitCostNet": "50.00", "profitCostGross": "60.00"},
                    ),
                    (
                        "INQC-D000-0011",
                        {
                            "profitCostNet": "100.00",
                            "profitCostGross": "120.00",
                            "disbursementNet": "0.00",
                            "disbursementGross": "0.00",
                        },
                    ),
                ):
                    response = client.patch(
                        f"/applications/INQ-DRL-003/claims/{ref}/pay-in-full",
                        json=amounts,
                        headers={
                            "Authorization": f"Bearer {Role.CLAIMS_CASEWORKER.value}"
                        },
                    )
                    assert response.status_code == 204, response.text
                assert query(
                    "SELECT invoice_type, invoice_amount, tax_code "
                    "FROM claim_payment_extract WHERE invoice_type IN ('POA', 'RECOUPED') "
                    "ORDER BY invoice_amount"
                ) == [
                    ("RECOUPED", Decimal("-48.00"), "GB_VAT_20"),
                    ("POA", Decimal("48.00"), "GB_VAT_20"),
                ]
            finally:
                engine.dispose()

            drill("reset")
            assert json.loads(drill("verify").stdout) == expected_invoices
            assert claims() == pre_drill_claims
            assert decisions() == pre_drill_decisions
            assert decision_amounts() == pre_drill_amounts
        finally:
            if (workdir / "data" / "postmaster.pid").exists():
                drill("stop")
