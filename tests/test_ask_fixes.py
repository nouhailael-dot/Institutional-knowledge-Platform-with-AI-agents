"""Ask Compass fixes A, C, D and E (30 Nov 2026), from the Ask tests of 27 Nov.

A: with a document, the database is searched with its passages too.
C: record status, event dates and place are read live; follow-ups keep the
   records named earlier; the instructions cover status, past events, non-US,
   groups and earlier records.
D/E: one citation per record, the document once in the Sources list.
"""

import datetime
from contextlib import contextmanager
from pathlib import Path

from src import generate, retrieve

TODAY = datetime.date(2026, 11, 30)


def hit(name, kind="actor", eid="00000000-0000-0000-0000-000000000001", text="", **extra):
    return {"entity_id": eid, "entity_type": kind, "name": name, "doc_text": text, **extra}


# ------------------------------------------------------------------ A
def test_a_document_passages_join_the_database_search(monkeypatch):
    searched = []

    def vector(text, limit=20):
        searched.append(text)
        return [hit("Soil Lab")] if "soil" in text else []

    monkeypatch.setattr(retrieve, "vector_search", vector)
    monkeypatch.setattr(retrieve, "keyword_search", lambda q, limit=20: [])
    passages = ["soil health and phosphate " * 200, "precision irrigation", "", "fourth", "fifth"]
    found = retrieve.retrieve_for_document("Who could we work with on this?", passages)
    assert [h["name"] for h in found] == ["Soil Lab"]
    # the question, then at most three non-empty passages, each cut to size
    assert searched[0] == "Who could we work with on this?"
    assert len(searched) == 1 + retrieve.DOC_PASSAGES
    assert all(len(t) <= retrieve.PASSAGE_CHARS for t in searched[1:])


# ------------------------------------------------------------------ C: live facts
def test_an_event_is_past_or_upcoming_by_its_dates_not_the_stored_word():
    when = retrieve._when
    assert when(datetime.date(2026, 9, 23), None, None, TODAY) == "2026-09-23 (past)"
    assert when(datetime.date(2027, 3, 9), datetime.date(2027, 3, 11), None, TODAY) \
        == "2027-03-09 to 2027-03-11 (upcoming)"
    assert when(None, None, datetime.date(2026, 12, 9), TODAY) == "2026-12-09 (upcoming)"
    assert when(None, None, None, TODAY) == "date not confirmed"
    # an event that is running today is not past
    assert when(datetime.date(2026, 11, 29), datetime.date(2026, 11, 30), None, TODAY).endswith("(upcoming)")


class _Cursor:
    def __init__(self, tables):
        self.tables, self.description, self._rows = tables, None, []

    def execute(self, sql, params):
        table = "actor" if "FROM organization" in sql else "event"
        cols, rows = self.tables[table]
        self.description = [type("C", (), {"name": c})() for c in cols]
        self._rows = rows

    def fetchall(self):
        return self._rows

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _fake_db(monkeypatch, tables):
    class Conn:
        def cursor(self):
            return _Cursor(tables)

    @contextmanager
    def connect():
        yield Conn()

    monkeypatch.setattr(retrieve, "get_connection", connect)


def test_status_dates_and_place_are_read_now_not_from_the_index(monkeypatch):
    org, ev = "00000000-0000-0000-0000-00000000000a", "00000000-0000-0000-0000-00000000000b"
    _fake_db(monkeypatch, {
        "actor": (["id", "status", "city", "state_code", "country"],
                  [(org, "verified", "Davis", "CA", "USA")]),
        "event": (["id", "status", "start_date", "end_date", "next_date", "venue", "city",
                   "state_code", "country"],
                  [(ev, "parked", datetime.date(2026, 9, 23), None, datetime.date(2026, 9, 23),
                    None, "Tampa", "FL", "USA")]),
    })
    hits = [hit("UC Davis", eid=org, text="Name: UC Davis\nRecord status: 🅿️ Parked\nLocation: old"),
            hit("Water Summit", kind="event", eid=ev, text="Event: Water Summit\nNext date: 2026-09-23"),
            hit("A map card", parked=True, text="from a map"),
            hit("Brief — passage 2", kind="uploaded_document", eid="doc::1", text="passage")]
    out = retrieve.with_live_facts(hits, today=TODAY)
    assert out[0]["doc_text"].splitlines()[:2] == ["Record status: Verified", "Location: Davis, CA, USA"]
    assert "Parked" not in out[0]["doc_text"] and "old" not in out[0]["doc_text"]
    assert out[0]["status"] == "verified"
    assert "When: 2026-09-23 (past)" in out[1]["doc_text"]
    assert "Next date" not in out[1]["doc_text"]
    assert out[1]["doc_text"].startswith("Record status: Parked (in Compass, not yet verified")
    assert out[2:] == hits[2:]                       # map cards and passages untouched


def test_the_index_place_stays_when_the_live_record_has_none(monkeypatch):
    ev = "00000000-0000-0000-0000-00000000000b"
    _fake_db(monkeypatch, {"actor": ([], []), "event": (
        ["id", "status", "start_date", "end_date", "next_date", "venue", "city", "state_code", "country"],
        [(ev, "parked", None, None, None, None, None, None, None)])})
    out = retrieve.with_live_facts([hit("E", kind="event", eid=ev, text="Location: Phoenix, AZ")], today=TODAY)
    assert "Location: Phoenix, AZ" in out[0]["doc_text"]
    assert "When: date not confirmed" in out[0]["doc_text"]


def test_a_failed_live_read_still_answers_from_the_index(monkeypatch):
    @contextmanager
    def broken():
        raise RuntimeError("no database")
        yield

    monkeypatch.setattr(retrieve, "get_connection", broken)
    hits = [hit("UC Davis", text="Record status: 🅿️ Parked")]
    assert retrieve.with_live_facts(hits, today=TODAY) == hits


# ------------------------------------------------------------------ C/D: instructions
def test_the_instructions_cover_every_problem_found_on_27_nov():
    rules = generate._system()
    assert TODAY.isoformat()[:4] in rules and "{today}" not in rules
    for words in ("Call a record verified only when its status is Verified",
                  "never call it upcoming",
                  "leave non-US records out",
                  "aggregate",
                  "Never say a record named earlier is missing",
                  'Do not add "(source: …)"',
                  "never cite passage numbers"):
        assert words in rules, words
    assert "verified database of" not in rules


def test_sources_in_the_prompt_say_where_they_come_from():
    text = generate._format_context([
        hit("Brief — passage 3", kind="uploaded_document", text="p"),
        hit("Mosaic", earlier=True),
        hit("GroGuru", parked=True, map="AI for agriculture")])
    assert "[SOURCE 1] Your document (excerpt)" in text and "passage 3" not in text
    assert "Mosaic (actor) — NAMED EARLIER" in text
    assert 'FROM A SAVED MAP, not in Compass; the map "AI for agriculture"' in text


# ------------------------------------------------------------------ E: Sources list, follow-ups
def test_the_sources_list_shows_the_document_once_and_each_record_once():
    from backend import app as app_module
    rows = app_module._sources([
        hit("Brief.pdf — passage 1", kind="uploaded_document", text="one"),
        hit("Brief.pdf — passage 4", kind="uploaded_document", text="four"),
        hit("Mosaic", status="parked"), hit("Mosaic", status="parked"),
        hit("Mosaic", parked=True, map="m")], doc_name="Brief.pdf")
    assert [(r["name"], r["entity_type"], r["parked"]) for r in rows] == [
        ("Brief.pdf", "uploaded_document", False), ("Mosaic", "actor", False), ("Mosaic", "actor", True)]
    assert rows[1]["status"] == "parked"


def test_a_follow_up_finds_the_records_named_earlier_again(monkeypatch):
    from backend import app as app_module
    asked = []

    def by_names(names):
        asked.append(names)
        return [hit(n) for n in names]

    monkeypatch.setattr(app_module, "by_names", by_names)
    monkeypatch.setattr(app_module, "_ask_visible", lambda hits: hits)
    turns = [{"q": "who?", "a": "...", "s": ["Mosaic", "FIPR"]}, {"q": "and?", "a": "..."}]
    out = app_module._earlier_records(turns, [hit("fipr")])
    assert asked == [["Mosaic"]]                     # already found this turn: not asked again
    assert [(h["name"], h["earlier"]) for h in out] == [("Mosaic", True)]


def test_the_ask_page_sends_earlier_sources_and_never_says_verified_database():
    page = Path("frontend/index.html").read_text(encoding="utf-8")
    assert "s:(t.sources||[]).filter(s=>!s.parked&&!fromDocument(s))" in page
    assert "verified database" not in page.lower()
