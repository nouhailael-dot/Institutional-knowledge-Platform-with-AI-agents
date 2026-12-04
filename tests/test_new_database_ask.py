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
