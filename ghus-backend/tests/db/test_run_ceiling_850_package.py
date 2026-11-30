"""The package for migration 850 (request run ceiling 30.00) stays consistent.

See migrations/proposed/run_ceiling_850/README.md.
"""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFERRED = ROOT / "migrations" / "proposed" / "deferred"
PACKAGE = ROOT / "migrations" / "proposed" / "run_ceiling_850"
MIGRATION = DEFERRED / "850_raise_request_run_ceiling.sql"
ROLLBACK = DEFERRED / "rollback" / "850_raise_request_run_ceiling.sql"
FILES = [MIGRATION, ROLLBACK, *(PACKAGE / n for n in ("preflight.sql", "ledger.sql", "verify.sql"))]


def test_ledger_and_verify_carry_the_migration_checksum():
    digest = hashlib.sha256(MIGRATION.read_bytes()).hexdigest()
    assert f"('850', 'migrations/proposed/deferred/850_raise_request_run_ceiling.sql', '{digest}')" in (
        PACKAGE / "ledger.sql").read_text(encoding="utf-8")
    assert digest in (PACKAGE / "verify.sql").read_text(encoding="utf-8")


def test_files_are_lf_so_checksums_are_the_same_on_every_computer():
    for path in FILES:
        assert b"\r\n" not in path.read_bytes(), path.name


def test_it_only_raises_the_ceiling_and_refuses_when_unsafe():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "max_usd_per_run <= 30" in sql and sql.count("DROP CONSTRAINT") == 1
    for guard in ("migration 820 is not applied", "already applied", "not as expected"):
        assert guard in sql
    back = ROLLBACK.read_text(encoding="utf-8")
    assert "max_usd_per_run <= 5" in back and "lower it first" in back
