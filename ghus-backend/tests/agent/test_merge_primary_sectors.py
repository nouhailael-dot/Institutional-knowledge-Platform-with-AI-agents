"""Merging duplicates keeps each record's primary sector primary (GHUS, 8 Dec 2026).

"It will have both become primary, but this rule applies right now only for the
duplicates case." Migration 870 allows several primary sectors per organization;
until it is applied, the duplicate's primary is added as an other sector.

The database tests need the disposable Data Feed test database
(``V2_DATAFEED_TEST_DATABASE_URL`` ending in ``_datafeed_test``) and roll back.
"""

from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agents.datafeed import stage_import as feed
from agents.discovery import promote

NOW = "2026-12-08T10:00:00+00:00"
MAIN = ("WATER", "ENERGY", "AI", "AGRI", "HEALTH", "MINING")
MIGRATION = (Path(__file__).resolve().parents[2] / "migrations" / "proposed" / "deferred"
             / "870_actor_several_primary_sectors.sql")


def test_the_primary_sectors_a_record_brings_to_a_merge():
    brings = promote.merged_primary_sectors
    # Two copies merged before (one file, one map): each copy's primary.
    assert brings({"primary_sector": "WATER", "primary_sector_codes": ["WATER", "ENERGY"]},
                  ["WATER", "ENERGY", "AI"]) == ["WATER", "ENERGY"]
    # The reviewer chose another primary: theirs alone.
    assert brings({"primary_sector": "AI", "primary_sector_codes": ["WATER", "ENERGY"]},
                  ["WATER", "ENERGY", "AI"]) == ["AI"]
    assert brings({"primary_sector": "water"}, ["WATER", "AI"]) == ["WATER"]
    assert brings({}, ["AI"]) == ["AI"]
    # Several unranked sectors bring no primary.
    assert brings({}, ["AI", "WATER"]) == []


def test_the_data_feed_checks_the_copies_primary_sectors():
    ok = {"name": "Prairie Water Lab Inc.", "website": "https://prairiewaterlab-test.org",
          "actor_category": "company", "category_type": "small_mid_size",
          "description": "A company that builds water sensors.", "country": "United States",
          "state": "KS", "state_code": "KS", "city": "Wichita", "location_city": "Wichita",
          "primary_sector": "WATER", "sector_codes": ["WATER", "ENERGY"],
          "source_url": "https://prairiewaterlab-test.org/about"}
    assert feed.check_actor({**ok, "primary_sector_codes": ["WATER", "ENERGY"]},
                            method="upload", submitted_at=NOW) == []
    for wrong in (["WATER", "MINING"], "WATER; ENERGY", ["water energy"]):
        assert any("primary_sector_codes" in p for p in feed.check_actor(
            {**ok, "primary_sector_codes": wrong}, method="upload", submitted_at=NOW))


# ------------------------------------------------------------------ database
URL = os.environ.get("V2_DATAFEED_TEST_DATABASE_URL", "")
needs_db = pytest.mark.skipif(
    not URL or "127.0.0.1:55432" not in URL or not URL.endswith("_datafeed_test"),
    reason="V2_DATAFEED_TEST_DATABASE_URL (a disposable *_datafeed_test database) is required",
)


@pytest.fixture
def session():
    engine = create_engine(URL)
    connection = engine.connect()
    outer = connection.begin()
    db = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield db
    finally:
        db.close()
        outer.rollback()
        connection.close()
        engine.dispose()


def _apply_870(session) -> None:
    """Migration 870's index and guard change, inside the test's transaction."""
    sql = MIGRATION.read_text(encoding="utf-8")
    body = sql[sql.index("DROP INDEX public.ux_actor_sector_primary;"):sql.index("\nCOMMENT ON COLUMN")]
    session.connection().connection.cursor().execute(body)
    assert promote.several_primary_sectors(session)


def _actor(session):
    """An organization whose one sector is its primary, one of the main sectors;
    returns (actor_id, its primary, a main sector it lacks)."""
    row = session.execute(text(
        "SELECT x.actor_id::text AS actor_id, s.code FROM actor_sector x "
        "JOIN sector s ON s.sector_id = x.sector_id WHERE x.is_primary AND s.code = ANY(:main) "
        "AND NOT EXISTS (SELECT 1 FROM actor_sector y WHERE y.actor_id = x.actor_id "
        "AND y.sector_id <> x.sector_id) ORDER BY x.actor_id LIMIT 1"),
        {"main": list(MAIN)}).mappings().first()
    if row is None:
        pytest.skip("no organization with one primary sector in the test database")
    return row["actor_id"], row["code"], next(c for c in MAIN if c != row["code"])


def _links(session, actor_id) -> dict[str, bool]:
    return {r["code"]: bool(r["is_primary"]) for r in session.execute(text(
        "SELECT s.code, x.is_primary FROM actor_sector x JOIN sector s ON s.sector_id = x.sector_id "
        "WHERE x.actor_id = CAST(:a AS uuid)"), {"a": actor_id}).mappings()}


def _source(session) -> str:
    return session.execute(text("SELECT source_id::text FROM actor_sector LIMIT 1")).scalar_one()


def _duplicate(primary: str, *others: str):
    return SimpleNamespace(normalized_payload={"primary_sector": primary},
                           sector_codes=[primary, *others])


@needs_db
def test_before_870_the_duplicates_primary_is_added_as_an_other_sector(session):
    assert not promote.several_primary_sectors(session)
    actor_id, primary, lacking = _actor(session)
    added = promote._merge_actor_sectors(session, actor_id=actor_id,
                                         staged=_duplicate(lacking), source_id=_source(session))
    assert added == [lacking]
    assert _links(session, actor_id) == {primary: True, lacking: False}


@needs_db
def test_after_870_the_duplicates_primary_becomes_primary_too(session):
    _apply_870(session)
    actor_id, primary, lacking = _actor(session)
    added = promote._merge_actor_sectors(session, actor_id=actor_id,
                                         staged=_duplicate(lacking), source_id=_source(session))
    assert added == [lacking]
    assert _links(session, actor_id) == {primary: True, lacking: True}
    # The same sector merges: nothing new the second time.
    assert promote._merge_actor_sectors(session, actor_id=actor_id, staged=_duplicate(lacking),
                                        source_id=_source(session)) == []


@needs_db
def test_after_870_an_other_sector_that_was_the_duplicates_primary_becomes_primary(session):
    _apply_870(session)
    actor_id, primary, other = _actor(session)
    session.execute(text(
        "INSERT INTO actor_sector (actor_id,sector_id,source_id,match_strength,match_reason,"
        "is_primary) SELECT CAST(:a AS uuid), sector_id, CAST(:s AS uuid), 'moderate', "
        "'test: an other sector', false FROM sector WHERE code = :code"),
        {"a": actor_id, "s": _source(session), "code": other})
    assert _links(session, actor_id) == {primary: True, other: False}
    added = promote._merge_actor_sectors(session, actor_id=actor_id,
                                         staged=_duplicate(other), source_id=_source(session))
    assert added == [other]
    assert _links(session, actor_id) == {primary: True, other: True}
    # Nothing else about a sector link changes: a primary never goes back to other.
    with pytest.raises(Exception, match="append-only"), session.begin_nested():
        session.execute(text(
            "UPDATE actor_sector SET is_primary = false WHERE actor_id = CAST(:a AS uuid)"),
            {"a": actor_id})


@needs_db
def test_only_a_duplicate_adds_a_primary_a_sector_of_the_record_itself_stays_other(session):
    _apply_870(session)
    actor_id, primary, lacking = _actor(session)
    # Several unranked sectors bring no primary: added as other sectors.
    unranked = SimpleNamespace(normalized_payload={}, sector_codes=[lacking, primary])
    promote._merge_actor_sectors(session, actor_id=actor_id, staged=unranked,
                                 source_id=_source(session))
    assert _links(session, actor_id) == {primary: True, lacking: False}


@needs_db
def test_a_new_organization_made_of_two_copies_keeps_both_primaries_after_870(session):
    actor_id = session.execute(text(
        "SELECT a.actor_id::text FROM actor a WHERE NOT EXISTS (SELECT 1 FROM actor_sector x "
        "WHERE x.actor_id = a.actor_id) LIMIT 1")).scalar()
    if actor_id is None:
        pytest.skip("no organization without sectors in the test database")
    copies = SimpleNamespace(
        normalized_payload={"primary_sector": "WATER", "primary_sector_codes": ["WATER", "ENERGY"]},
        sector_codes=["WATER", "ENERGY", "AI"])
    with session.begin_nested() as before:
        promote._append_actor_sectors(session, actor_id=actor_id, staged=copies,
                                      source_id=_source(session))
        assert _links(session, actor_id) == {"WATER": True, "ENERGY": False, "AI": False}
        before.rollback()
    _apply_870(session)
    promote._append_actor_sectors(session, actor_id=actor_id, staged=copies,
                                  source_id=_source(session))
    assert _links(session, actor_id) == {"WATER": True, "ENERGY": True, "AI": False}


@needs_db
def test_before_870_an_other_sector_is_never_updated_even_with_no_primary(session):
    # The old guard refuses every update: the merge must not try one (it would fail).
    assert not promote.several_primary_sectors(session)
    actor_id = session.execute(text(
        "SELECT a.actor_id::text FROM actor a WHERE NOT EXISTS (SELECT 1 FROM actor_sector x "
        "WHERE x.actor_id = a.actor_id) LIMIT 1")).scalar()
    if actor_id is None:
        pytest.skip("no organization without sectors in the test database")
    unranked = SimpleNamespace(normalized_payload={}, sector_codes=["WATER", "ENERGY"])
    promote._append_actor_sectors(session, actor_id=actor_id, staged=unranked,
                                  source_id=_source(session))
    assert _links(session, actor_id) == {"WATER": False, "ENERGY": False}
    assert promote._merge_actor_sectors(session, actor_id=actor_id, staged=_duplicate("ENERGY"),
                                        source_id=_source(session)) == []
    assert _links(session, actor_id) == {"WATER": False, "ENERGY": False}
    # A sector it lacks becomes its one primary.
    assert promote._merge_actor_sectors(session, actor_id=actor_id, staged=_duplicate("AI"),
                                        source_id=_source(session)) == ["AI"]
    assert _links(session, actor_id) == {"WATER": False, "ENERGY": False, "AI": True}
