"""A Deep Pull is reviewed as one record before anything is written (7 Dec 2026):
verified (with edits), or rejected - never written straight from the check."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from agents.collection.actor_updates import (
    ActorUpdateError,
    apply_check,
    clean_edits,
    pending_deep_check,
    reject_check,
)

NOW = datetime(2026, 12, 7, 12, tzinfo=UTC)
ACTOR = "11111111-1111-1111-1111-111111111111"
CONFIG = {"actor_updates": {"check_valid_hours": 24}}


def _check(runs, check_id, *, actor=ACTOR, depth="deep", created=NOW, **extra):
    record = {
        "check_id": check_id, "created_at": created.isoformat(), "read_at": created.isoformat(),
        "actor_id": actor, "actor_name": "Acme Water", "actor_category": "company",
        "topic_id": "22222222-2222-2222-2222-222222222222", "topic_code": "WATER",
        "topic_name": "Water", "depth": depth, "fields": ["collaborations", "scale"],
        "pages_read": ["https://acme.example/"], "cost_usd": 0.4,
        "findings": [
            {"field": "collaborations", "outcome": "new", "group": "new",
             "proposed": {"value": "Water Tech Alliance", "source_url": "https://acme.example/p"},
             "_evidence": {"collection_state": "found", "value": "Water Tech Alliance"}},
            {"field": "scale", "outcome": "not_found", "group": "missing", "proposed": None,
             "_evidence": {"collection_state": "not_found"}},
        ],
        "written_fields": [], "applied_run_id": None, **extra,
    }
    path = runs / f"{check_id}.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    stamp = created.timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_edits_are_only_this_checks_boxes_trimmed_and_empty_means_left_out():
    fields = ["collaborations", "scale"]
    assert clean_edits({"scale": " 120 researchers ", "collaborations": "  "}, fields) == {
        "scale": "120 researchers", "collaborations": None}
    assert clean_edits({"scale": ["A", " ", "B "]}, fields) == {"scale": ["A", "B"]}
    with pytest.raises(ActorUpdateError, match="Not in this Deep Pull: events"):
        clean_edits({"events": "x"}, fields)
    with pytest.raises(ActorUpdateError, match="must be text"):
        clean_edits({"scale": 5}, fields)


def test_a_rejected_deep_pull_is_never_written(tmp_path):
    a = "a" * 32
    path = _check(tmp_path, a)
    assert reject_check(a, reviewer="", runs_dir=tmp_path)["ok"] is False
    answer = reject_check(a, reviewer="Ismail", reason="Wrong organization", runs_dir=tmp_path, now=NOW)
    assert answer["ok"] and answer["rejected"]["by"] == "Ismail"
    assert json.loads(path.read_text())["rejected"]["reason"] == "Wrong organization"
    # Applying it afterwards writes nothing, before any database work.
    refused = apply_check(None, a, runs_dir=tmp_path, config=CONFIG, now=NOW)
    assert refused["ok"] is False and "rejected" in refused["error"]


def test_a_written_deep_pull_can_no_longer_be_rejected(tmp_path):
    b = "b" * 32
    _check(tmp_path, b, written_fields=["collaborations"], applied_run_id="r")
    answer = reject_check(b, reviewer="Ismail", runs_dir=tmp_path)
    assert answer["ok"] is False and "already written" in answer["error"]


def test_edits_need_a_reviewer_and_a_deep_pull(tmp_path):
    c, d = "c" * 32, "d" * 32
    _check(tmp_path, c)
    _check(tmp_path, d, depth="light")
    no_name = apply_check(None, c, runs_dir=tmp_path, config=CONFIG, now=NOW,
                          edits={"scale": "120"}, reviewer=" ")
    assert no_name["ok"] is False and "name of the person" in no_name["error"]
    light = apply_check(None, d, runs_dir=tmp_path, config=CONFIG, now=NOW,
                        edits={"scale": "120"}, reviewer="Ismail")
    assert light["ok"] is False and "Only a Deep Pull" in light["error"]
    unknown = apply_check(None, c, runs_dir=tmp_path, config=CONFIG, now=NOW,
                          edits={"events": "x"}, reviewer="Ismail")
    assert unknown["ok"] is False and "Not in this Deep Pull" in unknown["error"]


def test_the_deep_pull_waiting_for_a_decision_is_found_again(tmp_path):
    _check(tmp_path, "1" * 32, created=NOW - timedelta(hours=3))
    _check(tmp_path, "2" * 32, created=NOW - timedelta(hours=1))           # the newest
    _check(tmp_path, "3" * 32, created=NOW - timedelta(minutes=5), depth="light")
    _check(tmp_path, "4" * 32, created=NOW - timedelta(minutes=5), rejected={"by": "x"})
    _check(tmp_path, "5" * 32, created=NOW - timedelta(minutes=5), written_fields=["scale"])
    _check(tmp_path, "6" * 32, created=NOW - timedelta(minutes=5),
           actor="99999999-9999-9999-9999-999999999999")
    _check(tmp_path, "7" * 32, created=NOW - timedelta(hours=30))          # expired
    check = pending_deep_check(ACTOR, runs_dir=tmp_path, config=CONFIG, now=NOW)["check"]
    assert check["check_id"] == "2" * 32
    assert check["topic"] == {"code": "WATER", "name": "Water"}
    assert check["decide_by"].startswith("2026-12-08T11:00")
    # What Review shows: the boxes, never the internal evidence.
    assert [f["field"] for f in check["findings"]] == ["collaborations", "scale"]
    assert all(not k.startswith("_") for f in check["findings"] for k in f)
    nothing = pending_deep_check("99999999-0000-0000-0000-000000000000", runs_dir=tmp_path,
                                 config=CONFIG, now=NOW)
    assert nothing == {"ok": True, "check": None}
