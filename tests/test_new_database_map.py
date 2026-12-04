"""Explore and Map's reading side on the new database (branch new-database, 4 Dec 2026):
the "already in the Directory?" matching and the Data Feed's own connection."""
import inspect
import re

from src.datafeed import matching, service


def test_matching_reads_the_new_tables_only():
    source = inspect.getsource(matching.Matcher)
    for table in ("organization o", "event e", "person p", "record r", "relationship m"):
        assert table in source
    assert not re.search(r"FROM actor\b|JOIN actor\b|actor_person|compass\.|merged_into_actor_id", source)


def test_a_merged_record_is_never_a_match_and_a_deleted_one_is_flagged():
    source = inspect.getsource(matching)
    assert matching._NOT_MERGED == "r.merged_into IS NULL"
    assert "r.deleted_at IS NOT NULL" in inspect.getsource(matching.Matcher.flag)
    # A parent organization is never a deleted record.
    assert "r.deleted_at IS NULL" in inspect.getsource(matching.Matcher.parent)
    assert "_NOT_MERGED" in source


def test_the_data_feed_connection_gets_the_schema_and_stays_read_only():
    source = inspect.getsource(service.readonly_connector)
    assert "apply_session_settings(conn)" in source
    assert "default_transaction_read_only=on" in source and "conn.read_only = True" in source
