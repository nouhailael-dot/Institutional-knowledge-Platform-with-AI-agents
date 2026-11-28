"""The package for migration 830 (remove the three strategic tables) stays consistent.

See migrations/proposed/strategic_tables_830/README.md.
"""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFERRED = ROOT / "migrations" / "proposed" / "deferred"
PACKAGE = ROOT / "migrations" / "proposed" / "strategic_tables_830"
MIGRATION = DEFERRED / "830_remove_strategic_tables.sql"
ROLLBACK = DEFERRED / "rollback" / "830_remove_strategic_tables.sql"
FILES = [MIGRATION, ROLLBACK, *(PACKAGE / n for n in ("preflight.sql", "ledger.sql", "verify.sql"))]
REMOVED = ["strategic_document", "strategic_entity", "actor_strategic_connection_check"]


def test_ledger_and_verify_carry_the_migration_checksum():
    digest = hashlib.sha256(MIGRATION.read_bytes()).hexdigest()
    assert f"('830', 'migrations/proposed/deferred/830_remove_strategic_tables.sql', '{digest}')" in (
        PACKAGE / "ledger.sql").read_text(encoding="utf-8")
    assert digest in (PACKAGE / "verify.sql").read_text(encoding="utf-8")


def test_files_are_lf_so_checksums_are_the_same_on_every_computer():
    for path in FILES:
        assert b"\r\n" not in path.read_bytes(), path.name


def test_it_drops_the_three_tables_and_the_validator_stops_reading_them():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert sorted(re.findall(r"^DROP TABLE public\.(\w+);", sql, flags=re.MULTILINE)) == sorted(REMOVED)
    assert "DELETE FROM public.entity_edge_type_definition WHERE relationship_type = 'connected_to_um6p_ocp';" in sql
    function = sql[sql.index("CREATE OR REPLACE FUNCTION public.ghus_validate_entity_edge()"):]
    function = function[:function.index("$function$;")]
    assert "strategic_entity" not in function
    assert "830 needs 820" in sql and "830 is already applied" in sql


def test_the_rollback_brings_back_tables_validator_checks_and_link_type():
    sql = ROLLBACK.read_text(encoding="utf-8")
    for table in REMOVED:
        assert re.search(rf"CREATE TABLE public\.{table} \(", sql), table
    assert "FROM strategic_entity WHERE strategic_entity_id=NEW.object_id" in sql
    assert "'strategic_entity'::text" in sql and "'connected_to_um6p_ocp'" in sql
    assert sql.rstrip().endswith("COMMIT;")


def test_no_code_uses_the_removed_tables_or_link_type():
    platform = ROOT.parent
    code = [*platform.joinpath("src").rglob("*.py"), *platform.joinpath("backend").rglob("*.py"),
            *platform.joinpath("frontend").rglob("*.js"), *ROOT.joinpath("agents").rglob("*.py"),
            *ROOT.joinpath("src").rglob("*.py")]
    pattern = re.compile(r"""["'](connected_to_um6p_ocp|strategic_entity)["']|class (StrategicDocument|StrategicEntity|"""
                         r"ActorStrategicConnectionCheck)\b|\b(FROM|JOIN|INTO)\s+(strategic_document|strategic_entity|"
                         r"actor_strategic_connection_check)\b")
    offenders = [f"{p.relative_to(platform)}: {line.strip()[:80]}" for p in code
                 if "tests" not in p.parts and "diagnostics" not in p.parts
                 for line in p.read_text(encoding="utf-8", errors="ignore").splitlines()
                 if pattern.search(line) and not line.strip().startswith(("#", "//"))]
    assert not offenders, offenders
