"""The new database's migration report (scripts/new_database/apply_migrations.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "new_database" / "apply_migrations.py"
spec = importlib.util.spec_from_file_location("apply_migrations", SCRIPT)
am = importlib.util.module_from_spec(spec)
spec.loader.exec_module(am)


class Ledger:
    def __init__(self, rows):
        self.rows = rows

    def execute(self, sql):
        return list(self.rows.items())


def test_014_to_016_had_only_their_rollback_comment_corrected():
    # 14 Dec 2026: their header named rollback 013/014/015; the SQL the database ran is the same.
    rows = {key: shas[0] for key, shas in am.COMMENTS_CORRECTED.items()}
    p = am.plan(Ledger(rows))
    assert p["changed"] == []
    for key in ("014", "015", "016"):
        f = next(am.MIGRATIONS.glob(f"{key}_*.sql"))
        assert f"-- Rollback: rollback/{f.name}." in f.read_text(encoding="utf-8")
        assert (am.MIGRATIONS / "rollback" / f.name).is_file()


def test_a_change_to_the_sql_itself_is_still_reported(tmp_path, monkeypatch):
    f = next(am.MIGRATIONS.glob("014_*.sql"))
    copy = tmp_path / f.name
    copy.write_text(f.read_text(encoding="utf-8").replace("'Hub detection'", "'Hub found'"), encoding="utf-8")
    monkeypatch.setattr(am, "MIGRATIONS", tmp_path)
    assert am.plan(Ledger({"014": am.COMMENTS_CORRECTED["014"][0]}))["changed"] == ["014_origin_labels"]


def test_every_new_database_migration_names_its_own_rollback():
    for f in sorted(am.MIGRATIONS.glob("[0-9][0-9][0-9]_*.sql")):
        named = [l for l in f.read_text(encoding="utf-8").splitlines() if "rollback/" in l and l.lstrip().startswith("--")]
        for line in named:
            assert f"rollback/{f.stem}" in line, (f.name, line)
