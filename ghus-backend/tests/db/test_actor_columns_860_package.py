"""The package for migration 860 stays consistent: six duplicate box columns out of actor,
the startup's Stage or TRL back (Architecture V2 5.2).

See migrations/proposed/actor_columns_860/README.md.
"""

import hashlib
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFERRED = ROOT / "migrations" / "proposed" / "deferred"
PACKAGE = ROOT / "migrations" / "proposed" / "actor_columns_860"
NAME = "860_actor_columns_duplicates_out_trl_back.sql"
MIGRATION = DEFERRED / NAME
ROLLBACK = DEFERRED / "rollback" / NAME
FILES = [MIGRATION, ROLLBACK, *(PACKAGE / n for n in ("preflight.sql", "ledger.sql", "verify.sql"))]
SIX = ("official_identity", "location", "actor_category_type", "sector_topic", "hub_assignment",
       "parent_connection")
TRL = "published_stage_or_trl"


def _function(sql: str) -> str:
    return sql.split("CREATE OR REPLACE FUNCTION", 1)[1].split("$function$;", 1)[0]


def test_ledger_and_verify_carry_the_migration_checksum():
    digest = hashlib.sha256(MIGRATION.read_bytes()).hexdigest()
    assert f"('860', 'migrations/proposed/deferred/{NAME}', '{digest}')" in (
        PACKAGE / "ledger.sql").read_text(encoding="utf-8")
    assert digest in (PACKAGE / "verify.sql").read_text(encoding="utf-8")


def test_files_are_lf_so_checksums_are_the_same_on_every_computer():
    for path in FILES:
        assert b"\r\n" not in path.read_bytes(), path.name


def test_it_drops_exactly_the_six_and_brings_the_trl_back():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert tuple(re.findall(r"DROP COLUMN (\w+)", sql)) == SIX
    assert f"ADD COLUMN {TRL} jsonb" in sql
    copy = _function(sql)
    for key in SIX:
        assert f"'{key}'" not in copy, key
    assert f"'{TRL}'" in copy and "'why_matched'" in copy and "'network_scope_locations'" in copy
    assert f"ghus_actor_details_refresh(x.actor_id, '{TRL}')" in sql
    assert f"'    o.{TRL},'" in sql                       # the template shows it
    for guard in ("migration 840 is not applied", "already applied", "no fact behind it",
                  "depend on these columns", f"actor.{TRL} already exists",
                  "depend on actor_template"):
        assert guard in sql


def test_the_rollback_returns_to_790():
    sql = ROLLBACK.read_text(encoding="utf-8")
    for key in SIX:
        assert f"ADD COLUMN IF NOT EXISTS {key} jsonb" in sql
        assert f"'{key}'" in _function(sql)
    assert f"DROP COLUMN IF EXISTS {TRL}" in sql and f"'{TRL}'" not in _function(sql)
    assert "ghus_actor_details_refresh(x.actor_id, x.fact_key)" in sql
    assert "DELETE FROM public.architecture_v2_migration_ledger WHERE migration_id = '860'" in sql


def test_the_trl_is_sought_only_as_published_for_startups():
    from agents.collection import field_specs
    from agents.collection.light_pull import CATEGORY_LIGHT_FIELDS

    spec = field_specs.FIELDS[TRL]
    assert spec.sought and "estimate" in spec.excludes
    assert [c for c, keys in CATEGORY_LIGHT_FIELDS.items() if TRL in keys] == ["startup"]
