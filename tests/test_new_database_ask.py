"""Ask on the new database (branch new-database, 4 Dec 2026): connection setting,
the index text and the counting-question instructions."""
import datetime

from src import assemble, db, router


def test_schema_setting_is_off_by_default_and_checked(monkeypatch):
    monkeypatch.setattr(db, "DATABASE_SCHEMA", "")
    assert db.search_path_option() == ""
    monkeypatch.setattr(db, "DATABASE_SCHEMA", "directory")
    assert db.search_path_option() == "-c search_path=directory,extensions,public"
    monkeypatch.setattr(db, "DATABASE_SCHEMA", "directory; drop table x")
    try:
        db.search_path_option()
    except RuntimeError:
        pass
    else:
        raise AssertionError("an unsafe schema name was accepted")


def test_values_become_plain_text():
    t = assemble._text
    assert t(None) == "" and t("  ") == ""
    assert t(True) == "Yes" and t(False) == "No"
    assert t(datetime.date(2027, 3, 1)) == "2027-03-01"
    assert t(["Water", "Energy Transition"]) == "Water; Energy Transition"
    assert t('"Runs cohorts"') == "Runs cohorts"                     # JSON text
    assert t([{"name": "Pilot", "start_date": "2026"}]) == "name: Pilot, start date: 2026"


def test_private_and_platform_columns_stay_out_of_ask():
    for column in ("email", "phone", "ghus_notes", "city_id", "um6p_ocp_status", "source_urls"):
        assert column in assemble.SKIP


def test_counting_questions_use_the_new_tables_and_values():
    s = router.SCHEMA
    for word in ("record(", "organization(", "relationship(", "'member of hub'",
                 "'University / Academic Institution'", "'Verified'", "'United States'",
                 "deleted_at IS NULL"):
        assert word in s
    assert "actor_read" not in s and "partnership_profile" not in s
    assert "Never select email or phone" in router.PLANNER_SYSTEM


class _FakeReadOnly:
    """A read-only connection that returns the sector list given (or fails)."""
    def __init__(self, names=None, fail=False):
        self.names, self.fail = names or [], fail
    def __enter__(self):
        if self.fail:
            raise RuntimeError("database not reachable")
        return self
    def __exit__(self, *exc):
        return False
    def cursor(self):
        return self
    def execute(self, sql, *args):
        assert "directory.sector" in sql
    def fetchall(self):
        return [(n,) for n in self.names]


def test_sector_names_come_from_the_sector_list_not_the_code(monkeypatch):
    # 11 Dec 2026: migration 011 renames three sectors and adds two; Ask must follow.
    names = ["AI & Data", "Agriculture", "Chemistry", "Energy", "Finance & Investment", "Health"]
    monkeypatch.setattr(router, "_sectors_cache", None)
    monkeypatch.setattr(router, "get_readonly_connection", lambda: _FakeReadOnly(names))
    system = router.planner_system()
    for n in names:
        assert f"'{n}'" in system
    for old in ("Energy Transition'", "'Healthcare'", "'Artificial Intelligence'"):
        assert old not in system and old not in router.SCHEMA
    assert "{sectors}" not in system and "{schema}" not in system
    assert "Never select email or phone" in system


def test_an_unread_sector_list_is_never_guessed(monkeypatch):
    monkeypatch.setattr(router, "_sectors_cache", None)
    monkeypatch.setattr(router, "get_readonly_connection", lambda: _FakeReadOnly(fail=True))
    system = router.planner_system()
    assert "a name in the sector table (sector.name)" in system
    assert "'Agriculture'" not in system
