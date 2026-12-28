"""Ask on the new database (branch new-database, 4 Dec 2026): connection setting,
the index text and the counting-question instructions."""
import datetime
import hashlib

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


class _FakeIndex:
    """search_doc as a dict, behind a connection that records what is written."""
    def __init__(self, rows):
        self.rows, self.written, self.committed = rows, [], False
    def __enter__(self):
        return self
    def __exit__(self, *exc):
        return False
    def cursor(self):
        return self
    def execute(self, sql, params=None):
        self.last = sql
        if not sql.lstrip().startswith("SELECT"):
            self.written.append((sql.split()[0], params))
    def fetchall(self):                      # record_id, doc_text, content_sha256
        return [(rid, text, sha) for rid, (text, sha) in self.rows.items()]
    def commit(self):
        self.committed = True


def test_the_free_refresh_updates_the_text_and_never_calls_voyage(monkeypatch):
    # 14 Dec 2026: the sector renames reach Ask's text and keyword index at no cost.
    from src import embed
    monkeypatch.setattr(embed, "_get_client", lambda: (_ for _ in ()).throw(AssertionError("paid call")))
    docs = [{"entity_id": "a", "doc_text": "Primary sector: Health"},      # renamed
            {"entity_id": "b", "doc_text": "Primary sector: Water"},       # unchanged
            {"entity_id": "c", "doc_text": "Primary sector: Energy"}]      # not indexed yet
    monkeypatch.setattr(embed, "assemble_all", lambda: docs)
    sha = lambda text: hashlib.sha256(text.encode("utf-8")).hexdigest()
    index = _FakeIndex({"a": ("Primary sector: Healthcare", sha("Primary sector: Healthcare")),
                        "b": ("Primary sector: Water", sha("Primary sector: Water")),
                        "gone": ("a rejected record", sha("a rejected record"))})
    monkeypatch.setattr(embed, "get_connection", lambda: index)

    dry = embed.refresh_text()
    assert dry == {"apply": False, "records": 3, "text_changed": 1, "added_without_vector": 1,
                   "dropped": 1, "still_to_embed": 2}
    assert index.written == [] and not index.committed

    embed.refresh_text(apply=True)
    kinds = [(k, p[-1] if k == "UPDATE" else p[0]) for k, p in index.written]
    assert kinds == [("UPDATE", "a"), ("INSERT", "c"), ("DELETE", ["gone"])]
    assert index.committed
    # The vector and its fingerprint are left alone, so the next paid build re-embeds "a" and "c".
    for kind, params in index.written[:2]:
        assert len(params) == 3

    # A second dry run after the free refresh: no text left to change, but the paid build
    # still has "a" (its old vector) and "c" (no vector) to embed.
    after = _FakeIndex({"a": ("Primary sector: Health", sha("Primary sector: Healthcare")),
                        "b": ("Primary sector: Water", sha("Primary sector: Water")),
                        "c": ("Primary sector: Energy", None)})
    monkeypatch.setattr(embed, "get_connection", lambda: after)
    assert embed.refresh_text() == {"apply": False, "records": 3, "text_changed": 0, "added_without_vector": 0,
                                    "dropped": 0, "still_to_embed": 2}
