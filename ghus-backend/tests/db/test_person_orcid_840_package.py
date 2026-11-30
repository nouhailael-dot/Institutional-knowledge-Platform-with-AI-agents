"""The package for migration 840 (remove person.orcid) stays consistent.

See migrations/proposed/person_orcid_840/README.md.
"""

import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFERRED = ROOT / "migrations" / "proposed" / "deferred"
PACKAGE = ROOT / "migrations" / "proposed" / "person_orcid_840"
MIGRATION = DEFERRED / "840_drop_person_orcid.sql"
ROLLBACK = DEFERRED / "rollback" / "840_drop_person_orcid.sql"
FILES = [MIGRATION, ROLLBACK, *(PACKAGE / n for n in ("preflight.sql", "ledger.sql", "verify.sql"))]


def test_ledger_and_verify_carry_the_migration_checksum():
    digest = hashlib.sha256(MIGRATION.read_bytes()).hexdigest()
    assert f"('840', 'migrations/proposed/deferred/840_drop_person_orcid.sql', '{digest}')" in (
        PACKAGE / "ledger.sql").read_text(encoding="utf-8")
    assert digest in (PACKAGE / "verify.sql").read_text(encoding="utf-8")


def test_files_are_lf_so_checksums_are_the_same_on_every_computer():
    for path in FILES:
        assert b"\r\n" not in path.read_bytes(), path.name


def test_it_drops_only_the_column_and_refuses_when_unsafe():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "ALTER TABLE public.person DROP COLUMN orcid;" in sql
    assert sql.count("DROP ") == 1
    for guard in ("migration 820 is not applied", "already applied", "have an ORCID",
                  "depend on person.orcid"):
        assert guard in sql
    assert "ADD COLUMN IF NOT EXISTS orcid character varying(30)" in ROLLBACK.read_text(encoding="utf-8")


def test_no_code_reads_or_writes_the_column():
    code = [ROOT / "agents" / "discovery" / "promote.py", ROOT / "agents" / "enrichment" / "decisions.py",
            ROOT / "agents" / "enrichment" / "specs.py", ROOT / "src" / "db" / "models.py",
            ROOT / "src" / "db" / "models_v2.py", ROOT.parent / "src" / "browse.py"]
    for path in code:
        text = path.read_text(encoding="utf-8")
        assert '"orcid"' not in text and "p.orcid" not in text and "orcid:" not in text, path.name
