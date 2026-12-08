import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import psycopg2
import pytest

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
def test_provider_rollup_loses_invoice_identity_and_requires_backup_restore() -> None:
    with TemporaryDirectory(prefix="rollup-", dir="/tmp") as temp:
        workdir = Path(temp) / "drill"
        database_env = os.environ | {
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

        try:
            drill("prepare")
            assert query("SELECT count(*) FROM claim_payment_extract") == [(0,)]
            for _ in range(2):
                seed = subprocess.run(
                    [sys.executable, "-m", "bin.seed_provider_payment_rollup"],
                    env=database_env,
                    capture_output=True,
                    text=True,
                    check=False,
                )
                assert seed.returncode == 0, seed.stderr
            assert query("SELECT status_id FROM claim ORDER BY claim_id") == [
                ("PAY_IN_FULL",),
                ("PAY_IN_FULL",),
                ("SUBMITTED",),
            ]
            drill("backup")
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
                env=database_env,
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

            drill("approve")
            assert_report("200.00")
            assert query(
                "SELECT count(*) FROM claim WHERE status_id = 'PAY_IN_FULL'"
            ) == [(3,)]
            assert len(decisions()) == len(pre_drill_decisions) + 1

            downgrade = drill("downgrade", check=False)
            assert downgrade.returncode != 0
            assert "restore the pre-drill backup" in downgrade.stderr
            assert_report("200.00")

            drill("reset")
            assert json.loads(drill("verify").stdout) == expected_invoices
            assert claims() == pre_drill_claims
            assert decisions() == pre_drill_decisions
            assert decision_amounts() == pre_drill_amounts
        finally:
            if (workdir / "data" / "postmaster.pid").exists():
                drill("stop")
