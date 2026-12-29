"""The batches loader (29 Dec 2026): the sheet's values as they are, only the eligible rows,
nothing doubled or overwritten, no Match Reason or Match Strength.

The database part runs only when LOAD_BATCHES_TEST_DATABASE_URL names a LOCAL copy of the
new database without other records; everything it writes is rolled back.
"""
import os
import sys
from pathlib import Path

import pytest
from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ghus-backend" / "scripts" / "new_database"))
import load_batches as lb  # noqa: E402

URL = os.environ.get("LOAD_BATCHES_TEST_DATABASE_URL")
HEAD = ["batch", "status", "db_row", "name", "website", "category", "category_type", "primary_sector",
        "other_sectors", "topics", "parent_organization", "city", "state", "region", "country",
        "is_multi_location", "source_urls", "match_reason", "match_strength"]


def _row(number, name, website, **more):
    row = dict.fromkeys(HEAD) | {"batch": "Batch 1", "status": "Enriched", "db_row": number, "name": name,
                                 "website": website, "country": "United States", "state": "NV",
                                 "region": "Mountain West / Rocky Mountain"} | more
    return [row[h] for h in HEAD]


def _workbook(path: Path) -> Path:
    book = Workbook()
    data = book.active
    data.title = lb.DATA
    data.append(HEAD)
    data.append(_row(9001, "Zephyr Loader University", "https://www.zephyr-loader.edu/", city="Reno",
                     category="University / Academic Institution", category_type="Main Institution",
                     primary_sector="Environment", other_sectors="Water; Energy", topics="soils; rivers",
                     is_multi_location="Yes", match_reason="never loaded", match_strength="Strong",
                     source_urls="https://www.zephyr-loader.edu/; https://www.zephyr-loader.edu/about"))
    data.append(_row(9002, "Zephyr Soil Department", "https://soil.zephyr-loader.edu/",
                     parent_organization="Zephyr Loader University"))
    data.append(_row(9003, "Zephyr Programs (several)", None))
    ready = book.create_sheet(lb.READY)
    ready.append(["Row", "Directory eligibility"])
    for number, state in ((9001, "Eligible"), (9002, "Eligible"), (9003, "Not eligible")):
        ready.append([number, state])
    source = book.create_sheet(lb.PROVENANCE)
    source.append(["Row", "Field", "Source URL"])
    source.append([9001, "topics", "https://www.zephyr-loader.edu/about"])
    book.save(path)
    return path


def test_values_keep_their_words():
    assert lb.shaped("_text", "topics", "soil; water ") == ["soil", "water"]
    assert lb.shaped("bool", "is_multi_location", "Yes") is True
    assert lb.shaped("jsonb", "recent_activity", "May 2026: a; B") == "May 2026: a; B"
    assert lb.shaped("jsonb", "source_urls", "https://a.org; https://b.org") == ["https://a.org", "https://b.org"]


def test_the_live_database_is_refused(monkeypatch, tmp_path):
    monkeypatch.setattr(lb, "database_url", lambda: "postgresql://same")
    monkeypatch.setattr("dotenv.dotenv_values", lambda *_: {"DATABASE_URL": "postgresql://same"})
    with pytest.raises(SystemExit, match="live database"):
        lb.main([str(tmp_path / "x.xlsx")])
    with pytest.raises(SystemExit, match="local ghus_v2"):
        lb.main([str(tmp_path / "x.xlsx"), "--local", "postgresql://db.example.com/ghus_v2_load_test"])


@pytest.mark.skipif(not URL, reason="needs LOAD_BATCHES_TEST_DATABASE_URL (local copy)")
def test_load_skip_and_match(tmp_path):
    import psycopg
    assert "127.0.0.1" in URL or "localhost" in URL, "local databases only"
    book = _workbook(tmp_path / "small.xlsx")
    with psycopg.connect(URL) as conn:
        try:
            report = "\n".join(lb.load(conn, book, None))
            assert "2 organizations added" in report and "Zephyr Programs (several) (Not eligible)" in report
            got = conn.execute("SELECT r.status, r.origin, o.topics, o.other_sectors, o.is_multi_location, "
                               "o.match_reason, o.match_strength FROM directory.organization o JOIN directory.record r "
                               "USING (record_id) WHERE o.name = 'Zephyr Loader University'").fetchone()
            assert got == ("Imported", "Imported", ["soils", "rivers"], ["Water", "Energy"], True, None, None)
            assert conn.execute("SELECT x.supports FROM directory.record_source x JOIN directory.source s USING "
                                "(source_id) WHERE s.url = 'https://www.zephyr-loader.edu/about'").fetchone()[0] == "topics"
            assert "Parent Organization: Linked 1" in report

            assert "0 organizations added" in "\n".join(lb.load(conn, book, None))      # a second run

            # The same organization, there from elsewhere: left out and listed, not touched.
            conn.execute("UPDATE directory.record SET source_ref = NULL WHERE name = 'Zephyr Loader University'")
            again = "\n".join(lb.load(conn, book, None))
            assert "0 organizations added" in again
            assert "row 9001: Zephyr Loader University = Zephyr Loader University" in again
            assert conn.execute("SELECT count(*) FROM directory.organization WHERE name = "
                                "'Zephyr Loader University'").fetchone()[0] == 1

            # Replacing the test data: it goes with its history, and row 9001 comes in.
            conn.execute("INSERT INTO directory.record (record_type, name, status, origin) "
                         "VALUES ('hub', 'Zephyr Kept Hub', 'Approved', 'Manual')")
            with pytest.raises(SystemExit, match="1 old records would go, 2 expected"):
                with conn.transaction():
                    lb.load(conn, book, None, replace=True, keep=["Zephyr Kept Hub"], expected=2)
            with pytest.raises(SystemExit, match="not exactly one"):
                with conn.transaction():
                    lb.load(conn, book, None, replace=True, keep=["Nobody"])
            replaced = "\n".join(lb.load(conn, book, None, replace=True, keep=["Zephyr Kept Hub"], expected=1))
            assert conn.execute("SELECT count(*) FROM directory.record WHERE name = 'Zephyr Kept Hub'").fetchone()[0] == 1
            assert conn.execute("SELECT count(*) FROM directory.record WHERE origin = 'Imported' "
                                "AND owner_user_id IS NOT NULL").fetchone()[0] == 0
            assert "Old records removed: 1 {'organization': 1}" in replaced
            assert "1 organizations added" in replaced
            assert conn.execute("SELECT count(*) FROM directory.parent_link_check WHERE name = 'Zephyr Soil Department' "
                                "AND state = 'Linked'").fetchone()[0] == 1      # its unit is linked again
            assert conn.execute("SELECT action FROM directory.audit ORDER BY audit_id DESC LIMIT 1"
                                ).fetchone()[0] == "Test data replaced"
            assert conn.execute("SELECT current_setting('session_replication_role')").fetchone()[0] == "origin"
        finally:
            conn.rollback()
