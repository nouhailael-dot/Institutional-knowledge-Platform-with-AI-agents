"""The package for migration 860 (six duplicate box columns off actor) stays consistent.

See migrations/proposed/duplicate_columns_860/README.md.
"""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFERRED = ROOT / "migrations" / "proposed" / "deferred"
PACKAGE = ROOT / "migrations" / "proposed" / "duplicate_columns_860"
MIGRATION = DEFERRED / "860_drop_duplicate_box_columns.sql"
ROLLBACK = DEFERRED / "rollback" / "860_drop_duplicate_box_columns.sql"
FILES = [MIGRATION, ROLLBACK, *(PACKAGE / n for n in ("preflight.sql", "ledger.sql", "verify.sql"))]
SIX = ("official_identity", "location", "actor_category_type", "sector_topic", "hub_assignment",
       "parent_connection")


def test_ledger_and_verify_carry_the_migration_checksum():
    digest = hashlib.sha256(MIGRATION.read_bytes()).hexdigest()
    assert (f"('860', 'migrations/proposed/deferred/860_drop_duplicate_box_columns.sql', '{digest}')"
            in (PACKAGE / "ledger.sql").read_text(encoding="utf-8"))
    assert digest in (PACKAGE / "verify.sql").read_text(encoding="utf-8")


def test_files_are_lf_so_checksums_are_the_same_on_every_computer():
    for path in FILES:
        assert b"\r\n" not in path.read_bytes(), path.name


def test_it_drops_exactly_the_six_and_the_copy_stops_naming_them():
    sql = MIGRATION.read_text(encoding="utf-8")
    dropped = re.findall(r"DROP COLUMN (\w+)", sql)
    assert tuple(dropped) == SIX
    function = sql.split("CREATE OR REPLACE FUNCTION", 1)[1].split("$function$;", 1)[0]
    for key in SIX:
        assert f"'{key}'" not in function, key
    assert "'why_matched'" in function and "'network_scope_locations'" in function
    for guard in ("migration 840 is not applied", "already applied", "no fact behind it",
                  "depend on these columns"):
        assert guard in sql


def test_the_rollback_gives_every_column_back_and_refills_it():
    sql = ROLLBACK.read_text(encoding="utf-8")
    for key in SIX:
        assert f"ADD COLUMN IF NOT EXISTS {key} jsonb" in sql
        assert f"'{key}'" in sql.split("CREATE OR REPLACE FUNCTION", 1)[1]
    assert "ghus_actor_details_refresh(x.actor_id, x.fact_key)" in sql
