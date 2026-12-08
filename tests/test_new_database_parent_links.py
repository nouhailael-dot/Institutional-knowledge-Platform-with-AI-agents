"""Migration 010 (parent links): a unit is linked to the organization its Parent Organization
or Operated By names, in any loading order, never by guess (meeting of 8 Dec 2026).

Runs only when PARENT_LINKS_TEST_DATABASE_URL names a LOCAL copy of the new database with
migrations 000-006, 009 and 010 and the rehearsal sample (UC Davis); skipped otherwise. Every
scenario runs inside one transaction that is rolled back.
"""
import os
from pathlib import Path

import pytest

URL = os.environ.get("PARENT_LINKS_TEST_DATABASE_URL")
SCENARIOS = Path(__file__).parent / "sql" / "new_database_010_parent_links.sql"


@pytest.mark.skipif(not URL, reason="needs PARENT_LINKS_TEST_DATABASE_URL (local copy)")
def test_parent_link_rule_scenarios():
    import psycopg
    assert "127.0.0.1" in URL or "localhost" in URL, "local databases only"
    notices = []
    with psycopg.connect(URL) as conn:
        conn.add_notice_handler(lambda d: notices.append(d.message_primary))
        try:
            conn.execute(SCENARIOS.read_text(encoding="utf-8"))
        finally:
            conn.rollback()
    passed = [n for n in notices if n.startswith("ok  ")]
    assert len(passed) == 25, notices
