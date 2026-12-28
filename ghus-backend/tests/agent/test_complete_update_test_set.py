"""The Complete and Update test set's scoring (GHUS, 7 Dec 2026)."""

from __future__ import annotations

import json

from scripts import complete_update_test_set as ts


def test_a_value_matches_on_its_words_numbers_and_dates():
    assert ts.matches("2027-04-28", "2027-04-28T00:00:00")
    assert not ts.matches("2027-04-27", "2027-04-28")
    assert ts.matches("Gaylord Palms Resort, Orlando", "Gaylord Palms")
    assert not ts.matches("Phoenix", "Tempe")
    assert not ts.matches("$1 million gift from the Morrison family", "$2 million gift")
    assert ts.matches({"entries": [{"funder": "California Department of Water Resources"}]},
                      "California Department of Water Resources")


def test_a_run_is_scored_against_the_checked_answers(tmp_path, capsys):
    results = {"code": "x", "records": {
        "event-01": {"type": "event", "name": "E", "cost_usd": 0.1, "fields": {
            "city": {"value": "Orlando"}, "venue": {"value": "Hilton"},
            "end_date": {"value": None}, "audience": {"value": None}, "organizer": {"value": "X"}}}}}
    (tmp_path / "r.json").write_text(json.dumps(results), encoding="utf-8")
    ts.sheet(type("A", (), {"results": str(tmp_path / "r.json"), "out": str(tmp_path / "c.xlsx")}))
    from openpyxl import load_workbook

    wb = load_workbook(tmp_path / "c.xlsx")
    ws = wb["Check"]
    verdicts = {"city": ("Correct", None), "venue": ("Wrong", "Gaylord Palms"),
                "end_date": ("Missed", "2027-04-28"), "audience": ("Correctly empty", None),
                "organizer": ("Can't tell", None)}
    for row in ws.iter_rows(min_row=2):
        verdict, right = verdicts[row[3].value]
        row[9].value, row[10].value = verdict, right
    wb.save(tmp_path / "c.xlsx")
    assert ts.answer_key(str(tmp_path / "c.xlsx")) == {
        ("event-01", "audience"): "", ("event-01", "city"): "Orlando",
        ("event-01", "end_date"): "2027-04-28", ("event-01", "venue"): "Gaylord Palms"}
    ts.score(type("A", (), {"checked": str(tmp_path / "c.xlsx"), "results": str(tmp_path / "r.json"),
                            "out": str(tmp_path / "s.json")}))
    summary = json.loads((tmp_path / "s.json").read_text())["summary"]["event"]
    assert (summary["correct"], summary["wrong"], summary["missed"], summary["correctly_empty"]) == (1, 1, 1, 1)
    assert summary["right_when_written"] == 0.5 and summary["found_of_what_exists"] == 0.333


def test_an_organizations_run_keeps_its_record_check_and_what_an_import_would_hold(monkeypatch):
    from types import SimpleNamespace

    from agents.collection import light_pull_candidates
    from agents.collection.light_pull_reader import LightRead

    text = "Partnership with UM6P on desalination pilots in Morocco since 2024."
    read = LightRead(pages=["https://x.org/"])
    for key in ("international_connection", "um6p_ocp_connection"):
        read.evidence[key] = {"collection_state": "found", "value": text, "source_url": "https://x.org/",
                              "quotes": [text]}
    read.evidence["ownership_and_size"] = {
        "collection_state": "found", "value": "40 employees", "source_url": "https://x.org/",
        "quotes": ["The lab employs 40 people."],
        "disagreement": [{"value": "55 employees", "source_url": "https://news.example/x",
                          "quote": "X employs 55 people."}]}
    read.record_check = {"identity": {"status": "confirmed", "writable": True},
                         "website": {"status": "ok"}}
    read.followups = [{"step": "own_site", "boxes": ["funding_signal"], "found": []}]
    reader = SimpleNamespace(read=lambda **kw: read)
    monkeypatch.setattr(light_pull_candidates, "_reader",
                        lambda config, cap, reader_class=None: (reader, SimpleNamespace(spent_usd=0.1), "m"))
    done = ts._run_actor({"name": "X", "website": "https://x.org"}, {})
    assert done["record_check"]["website"]["status"] == "ok"
    assert done["fields"]["international_connection"]["value"] == text
    repeat = done["fields"]["um6p_ocp_connection"]
    assert repeat["value"] is None and repeat["proposed"] == text
    assert "international_connection" in repeat["note"]
    assert done["steps"] == [{"step": "own_site", "boxes": ["funding_signal"], "found": []}]
    disputed = done["fields"]["ownership_and_size"]           # V3: to Review, not written
    assert disputed["outcome"] == "disputed" and disputed["value"] is None
    assert disputed["proposed"] == "40 employees" and "55 employees" in disputed["note"]
    assert "disputed" in ts.REVIEWED


def test_without_spend_nothing_is_read(capsys):
    assert ts.main(["run", "--out", "unused.json", "--only", "person"]) == 0
    out = capsys.readouterr().out
    assert "Dry run" in out and "5 records" in out
