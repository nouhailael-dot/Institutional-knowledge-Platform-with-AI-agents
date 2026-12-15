"""Data Feed staging: the backend's checks, and staging into the Review queues.

The checks run everywhere. The staging tests need a disposable local database
(``V2_DATAFEED_TEST_DATABASE_URL`` ending in ``_datafeed_test``) and roll every
test back, so the database is left as it was.
"""

from __future__ import annotations

import json
import os
import uuid

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from agents.datafeed import stage_import as feed

NOW = "2026-10-26T10:00:00+00:00"


def actor_row(n=2, **payload):
    base = {"name": "Prairie Water Lab Inc.", "website": "https://prairiewaterlab-test.org",
            "actor_category": "company", "category_type": "small_mid_size",
            "description": "A company that builds water sensors.", "country": "United States",
            "state": "KS", "state_code": "KS", "city": "Wichita", "location_city": "Wichita",
            "primary_sector": "WATER", "sector_codes": ["WATER"],
            "source_url": "https://prairiewaterlab-test.org/about"}
    base.update(payload)
    return {"row_number": n, "payload": base, "original": {"Official name": base["name"]},
            "match": {"kind": "new"}}


def batch(record_type="actor", rows=None, **extra):
    data = {"contract": feed.CONTRACT, "template_version": "2026-10-26.1",
            "record_type": record_type, "method": "upload", "import_name": "Test import",
            "file_name": "GHUS_Actors_Template.xlsx", "file_sha256": "a" * 64,
            "uploaded_by": "Test Uploader", "attestation": {"source": True},
            "submitted_at": NOW,
            "rows": [actor_row()] if rows is None else rows}
    data.update(extra)
    return data


# ------------------------------------------------------------------ checks
def test_batch_key_is_the_file_for_uploads_and_the_records_for_manual_entry():
    assert feed.batch_key(batch()) == feed.batch_key(batch(import_name="Renamed"))
    assert feed.batch_key(batch()) != feed.batch_key(batch(file_sha256="b" * 64))
    manual = batch(method="manual", file_sha256=None, file_name=None)
    assert feed.batch_key(manual) == feed.batch_key(dict(manual))
    changed = batch(method="manual", file_sha256=None, rows=[actor_row(name="Other Org Inc.")])
    assert feed.batch_key(manual) != feed.batch_key(changed)


def test_natural_keys():
    assert feed.natural_key("actor", {"website": "https://www.x-test.org/"}) == "actor|x-test.org"
    assert feed.natural_key("actor", {"website": "https://x-test.org/about"}) == "actor|x-test.org"
    # 8 Dec 2026, the one duplicate rule: the whole host, and a deeper page is one unit.
    assert feed.natural_key("actor", {"website": "https://www.x-test.org/a"}) == "actor|x-test.org/a"
    assert feed.natural_key("actor", {"website": "https://kyl.asu.edu"}) == "actor|kyl.asu.edu"
    assert feed.natural_key("actor", {"name": "No Site Co", "state_code": "tx"}) == \
        "actor|no-site-co|TX"
    assert feed.natural_key("event", {"name": "AgTech Summit", "start_date": "2027-03-04"}) == \
        "agtech-summit|2027-03-04"
    assert feed.natural_key("person", {"name": "Ana Ruiz", "affiliation": "Univ. of X"}) == \
        "ana-ruiz|univ-of-x"


@pytest.mark.parametrize("change, message", [
    ({"contract": "other/1"}, "unsupported batch contract"),
    ({"record_type": "hub"}, "record_type"),
    ({"method": "email"}, "method"),
    ({"import_name": ""}, "import name"),
    ({"file_sha256": "short"}, "SHA-256"),
    ({"rows": []}, "no records"),
])
def test_header_refusals(change, message):
    with pytest.raises(feed.DataFeedRefused, match=message):
        feed.check_header(batch(**change))


def test_a_verified_map_result_keeps_its_ai_mapped_origin():
    # Explore and Map's Verify sends checked results through the Data Feed
    # (28 Oct 2026); they were found by the mapping pipeline, not imported.
    assert feed.METHODS["map"] == "claude_discovered"
    assert feed.FACT_ORIGINS["map"] == "newly_found"
    mapped = batch(method="map", file_name=None, file_sha256=None, admission="verified",
                   attestation={"source": True, "authorized": True},
                   import_name="Explore and Map: water reuse in California")
    feed.check_header(mapped)
    reason = feed.import_reason(mapped, 3)
    assert "Explore and Map result" in reason and "record 3" in reason
    assert "GHUS source" not in reason


def test_actor_checks_use_the_catalog_and_the_light_pull_rules():
    ok = actor_row()["payload"]
    assert feed.check_actor(ok, method="upload", submitted_at=NOW) == []
    wrong_pair = {**ok, "actor_category": "university_academic"}
    assert any("is not a type of" in p
               for p in feed.check_actor(wrong_pair, method="upload", submitted_at=NOW))
    no_note = {**ok, "category_type": "not_applicable"}
    assert any("one-line note" in p for p in feed.check_actor(no_note, method="upload",
                                                               submitted_at=NOW))
    no_link = {**ok, "website": "", "source_url": ""}
    assert any("Website or a Source URL" in p
               for p in feed.check_actor(no_link, method="upload", submitted_at=NOW))
    undated = {**ok, "light_pull_values": {"recent_activity": {"description": "Opened a lab"}}}
    assert any("date" in p for p in feed.check_actor(undated, method="upload", submitted_at=NOW))
    ranked = {**ok, "light_pull_values": {"rankings": "QS 2026 #12"}}
    assert any("cannot be supplied" in p
               for p in feed.check_actor(ranked, method="upload", submitted_at=NOW))
    dated = {**ok, "light_pull_values": {"recent_activity": {"description": "Opened a lab",
                                                             "date": "2026-05-01"}}}
    assert feed.check_actor(dated, method="upload", submitted_at=NOW) == []


def test_classification_evidence_is_what_the_person_supplied_and_is_checked_now():
    ok = actor_row()["payload"]
    assert feed.classification_evidence(ok) == {"main_job": ok["description"]}
    startup = {**ok, "actor_category": "startup", "category_type": "university_spinout"}
    # Information not found does not stop a record (GHUS, 29 Nov 2026).
    assert feed.check_actor(startup, method="upload", submitted_at=NOW) == []
    staged = {**startup, "development_stage": "Pilot deployments with two utilities"}
    assert feed.check_actor(staged, method="upload", submitted_at=NOW) == []
    assert feed.classification_evidence(staged)["startup_origin"] == "university_spinout"
    lab = {**ok, "actor_category": "national_laboratory", "category_type": "government_direct"}
    assert feed.check_actor(lab, method="upload", submitted_at=NOW) == []
    designated = {**lab, "light_pull_values": {"formal_national_designation":
                                               "DOE national laboratory"}}
    assert feed.check_actor(designated, method="upload", submitted_at=NOW) == []
    assert any("Description is required" in p
               for p in feed.check_actor({**ok, "description": ""}, method="upload",
                                         submitted_at=NOW))
    # Without a type the record waits for one in Review; nothing is classified here.
    assert feed.check_actor({**ok, "category_type": None}, method="upload", submitted_at=NOW) == []


def test_pipeline_keys_cannot_be_supplied():
    with pytest.raises(feed.DataFeedRefused, match="cannot be supplied"):
        feed._text_fields({"_auto_accept_reasons": ["x"]})


def test_person_checks():
    ok = {"name": "Ana Ruiz", "affiliation": "University of Arizona",
          "source_url": "https://www.arizona.edu/people/ana"}
    assert feed.check_person(ok) == []
    assert any("institution" in p for p in feed.check_person({**ok, "affiliation": "Professor"}))
    assert any("linkedin.com" in p
               for p in feed.check_person({**ok, "linkedin_url": "https://example.org/ana"}))
    assert any("required" in p for p in feed.check_person({**ok, "source_url": ""}))


def test_event_checks():
    ok = {"name": "Water Summit", "start_date": "2027-04-02", "end_date": "2027-04-03",
          "website": "https://watersummit-test.org"}
    assert feed.check_event(ok) == []
    assert any("before the start" in p for p in feed.check_event({**ok, "end_date": "2027-04-01"}))
    assert any("not a date" in p for p in feed.check_event({**ok, "start_date": "04/02/2027"}))
    # An exact date not known yet is no reason to refuse an event (12 Nov 2026).
    assert not any("Start date" in p for p in feed.check_event({**ok, "start_date": ""}))


# ------------------------------------------------------------------ staging (database)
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


@needs_db
def test_actor_is_staged_for_review_with_its_origin_and_provenance(session):
    boxes = {"funding_signal": "USDA grant of $1.2M (2025)"}
    result = feed.stage_batch(session, batch(rows=[actor_row(light_pull_values=boxes)]))
    assert result["status"] == "staged" and result["staged"] == 1
    row = session.execute(text(
        "SELECT c.score_band, c.review_status, c.provider, c.record_preview, sr.status, "
        "sr.source_name, sr.stats FROM search_candidate c JOIN scrape_run sr USING (run_id) "
        "WHERE c.candidate_id = CAST(:id AS uuid)"), {"id": result["rows"][0]["source_id"]}
    ).mappings().one()
    preview = row["record_preview"]
    assert (row["score_band"], row["review_status"], row["status"]) == ("review", "pending",
                                                                       "succeeded")
    assert row["source_name"] == "ghus_data_feed"
    assert preview["_record_origin"] == "ghus_uploaded_doc"
    assert preview["data_feed"]["file_name"] == "GHUS_Actors_Template.xlsx"
    assert preview["data_feed"]["uploaded_by"] == "Test Uploader"
    assert preview["data_feed"]["admission"] == "review"
    assert preview["data_feed"]["attestation"]["source"] is True
    assert preview["data_feed"]["original_values"] == {"Official name": "Prairie Water Lab Inc."}
    evidence = preview["light_pull_evidence"]["funding_signal"]
    assert evidence["source_origin"] == "uploaded_document"
    assert evidence["value"] == "USDA grant of $1.2M (2025)"
    assert row["stats"]["datafeed"]["staged"] == 1


@needs_db
def test_the_same_batch_twice_is_staged_once(session):
    first = feed.stage_batch(session, batch())
    again = feed.stage_batch(session, batch())
    assert again["status"] == "already_imported" and again["run_id"] == first["run_id"]
    count = session.execute(text(
        "SELECT count(*) FROM search_candidate WHERE provider = 'ghus_data_feed' "
        "AND record_preview->'data_feed'->>'batch_key' = :key"), {"key": first["batch_key"]}
    ).scalar()
    assert count == 1


@needs_db
def test_a_record_already_waiting_in_review_is_not_staged_again(session):
    feed.stage_batch(session, batch())
    second = feed.stage_batch(session, batch(file_sha256="c" * 64, import_name="Second file",
                                             rows=[actor_row(), actor_row(3, name="New Org Inc.",
                                                   website="https://neworg-test.org")]))
    outcomes = [r["outcome"] for r in second["rows"]]
    assert outcomes == ["already_awaiting_review", "staged"]
    assert "Test import" in second["rows"][0]["warnings"][0]


@needs_db
def test_a_failing_row_stages_nothing(session):
    before = session.execute(text("SELECT count(*) FROM scrape_run")).scalar()
    bad = actor_row(3, actor_category="not_a_category")
    with pytest.raises(feed.DataFeedRefused, match="failed the checks"):
        feed.stage_batch(session, batch(rows=[actor_row(), bad]))
    assert session.execute(text("SELECT count(*) FROM scrape_run")).scalar() == before


@needs_db
def test_duplicate_rows_inside_one_batch_are_refused(session):
    checked = feed.check_batch(session, batch(rows=[actor_row(2), actor_row(5)]))
    assert checked["rows"][1]["errors"] == ["Same record as row 2."]


@needs_db
def test_event_is_staged_with_its_dates_and_suggested_match(session):
    existing = session.execute(text("SELECT event_id::text, name FROM event LIMIT 1")).one()
    row = {"row_number": 2, "payload": {
        "name": "Great Plains Water Summit", "start_date": "2027-04-02",
        "end_date": "2027-04-03", "event_type": "summit", "website": "https://gpws-test.org",
        "sector_codes": ["WATER"], "recurring_pattern": "annual", "event_format": "hybrid"},
        "original": {}, "match": {"kind": "possible", "entity_id": existing[0],
                                  "name": existing[1], "score": 0.91}}
    result = feed.stage_batch(session, batch("event", rows=[row], file_name="ev.csv"))
    queue = session.execute(text(
        "SELECT q.status, q.review_kind, q.candidate_event_id::text, q.shared_start_date::text, "
        "s.normalized_payload FROM event_review_queue q JOIN staged_record s USING "
        "(staged_record_id) WHERE q.event_review_id = CAST(:id AS uuid)"),
        {"id": result["rows"][0]["source_id"]}).one()
    assert queue[:4] == ("pending", "fuzzy_match", existing[0], "2027-04-02")
    assert queue[4]["end_date"] == "2027-04-03" and queue[4]["_record_origin"] == \
        "ghus_uploaded_doc"


@needs_db
def test_person_is_staged_with_a_candidate_source(session):
    row = {"row_number": 2, "payload": {
        "name": "Ana Ruiz Test", "role": "Professor of Hydrology",
        "affiliation": "University of Arizona", "linkedin_url": "https://www.linkedin.com/in/ana-test",
        "department": "Department of Hydrology", "expertise": ["groundwater"],
        "research_area": "groundwater", "source_url": "https://www.arizona.edu/ana-test",
        "sector_codes": ["WATER"]}, "original": {}, "match": {"kind": "new"}}
    result = feed.stage_batch(session, batch("person", rows=[row], method="manual",
                                             file_sha256=None, file_name=None))
    queue = session.execute(text(
        "SELECT q.status, q.public_profile_url, src.trust_tier, src.source_type, "
        "s.normalized_payload FROM person_review_queue q JOIN source src USING (source_id) "
        "JOIN staged_record s ON s.staged_record_id = q.staged_record_id "
        "WHERE q.person_review_id = CAST(:id AS uuid)"), {"id": result["rows"][0]["source_id"]}
    ).one()
    assert queue[:4] == ("pending", "https://www.linkedin.com/in/ana-test", "candidate",
                         "ghus_manual_entry")
    facts = queue[4]["facts"]
    assert facts["department"] == "Department of Hydrology"
    assert facts["evidence"]["department"]["source_origin"] == "ghus_manual"
    assert queue[4]["_record_origin"] == "ghus_manual"


@needs_db
def test_check_mode_writes_nothing(tmp_path):
    path = tmp_path / "batch.json"
    path.write_text(json.dumps(batch(file_sha256=uuid.uuid4().hex * 2)), encoding="utf-8")
    engine = create_engine(URL)
    with engine.connect() as c:
        before = c.execute(text("SELECT count(*) FROM search_candidate")).scalar()
    os.environ["DATABASE_URL"] = URL
    try:
        assert feed.main(["--batch", str(path)]) == 0
        os.environ.pop("DATAFEED_WRITES_ENABLED", None)
        assert feed.main(["--batch", str(path), "--live"]) == 2
    finally:
        os.environ.pop("DATABASE_URL", None)
    with engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM search_candidate")).scalar() == before
    engine.dispose()


# ------------------------------------------------------------------ uploader and Verified
def test_a_verified_import_needs_an_actor_batch_a_named_uploader_and_both_attestations():
    ok = batch(admission="verified", attestation={"source": True, "authorized": True})
    feed.check_header(ok)
    for change, message in [
        ({"record_type": "event"}, "only organizations"),
        ({"uploaded_by": " "}, "uploader's name"),
        ({"attestation": {"source": True}}, "attestation"),
        ({"admission": "auto"}, "review, verified or directory"),
    ]:
        with pytest.raises(feed.DataFeedRefused, match=message):
            feed.check_header({**ok, **change})


def test_every_live_import_names_its_uploader_and_confirms_the_source():
    feed.check_uploader(batch())
    with pytest.raises(feed.DataFeedRefused, match="uploader's name"):
        feed.check_uploader(batch(uploaded_by=None))
    with pytest.raises(feed.DataFeedRefused, match="GHUS source"):
        feed.check_uploader(batch(attestation={}))


def test_only_new_typed_actors_are_admitted_as_verified(monkeypatch):
    from agents.review import admission

    calls = []

    def fake(session, decision, *, import_verification=None):
        calls.append((decision, import_verification))
        if decision["source_ref"]["id"] == "c4":
            raise admission.AdmissionConflict("frozen entity resolution found a match")
        return {"canonical_entity_id": "a-" + decision["source_ref"]["id"],
                "promotion_action": "created"}

    monkeypatch.setattr(admission, "apply_review_decision", fake)

    class _Session:
        def rollback(self):
            pass

    b = batch(admission="verified", attestation={"source": True, "authorized": True}, rows=[
        actor_row(2), actor_row(3, category_type=None), actor_row(4), actor_row(5)])
    b["rows"][2]["match"] = {"kind": "existing", "entity_id": "x"}
    result = {"batch_key": "k", "rows": [
        {"row_number": n, "outcome": "staged", "source_table": "search_candidate",
         "source_id": f"c{i}"} for i, n in ((1, 2), (2, 3), (3, 4), (4, 5))]}
    result["rows"][3]["source_id"] = "c4"
    out = {o["row_number"]: o for o in feed.admit_verified(_Session(), b, result)}
    assert out[2]["outcome"] == "approved_verified" and out[2]["entity_id"] == "a-c1"
    assert out[3]["outcome"] == "awaiting_review" and "Category Type" in out[3]["reason"]
    assert out[4]["outcome"] == "awaiting_review" and "already be on the map" in out[4]["reason"]
    assert out[5]["outcome"] == "awaiting_review" and "Admission refused" in out[5]["reason"]
    decision, verification = calls[0]
    assert decision["reviewer"] == "Test Uploader" and decision["decision_kind"] == "new"
    assert decision["idempotency_key"] == "datafeed-import:k:2"
    assert verification["by"] == "Test Uploader"
    assert "GHUS_Actors_Template.xlsx, row 2" in verification["reason"]
    assert "authorized GHUS staff" in verification["reason"]


# ------------------------------------------------------------------ directory (3 Nov 2026)
def _final_check(monkeypatch, verdicts=None):
    """The one duplicate rule's answer per staged record (8 Dec 2026), new by default."""
    from agents.review import admission

    monkeypatch.setattr(admission, "directory_route",
                        lambda session, kind, table, source_id: (verdicts or {}).get(
                            source_id, ("new", None)))


def test_a_directory_import_needs_both_attestations_for_every_record_type():
    for record_type in ("actor", "event", "person"):
        ok = batch(record_type=record_type, admission="directory",
                   attestation={"source": True, "authorized": True})
        feed.check_header(ok)
        with pytest.raises(feed.DataFeedRefused, match="attestation"):
            feed.check_header({**ok, "attestation": {"source": True}})


def test_a_directory_import_stores_every_record_and_updates_a_matching_one(monkeypatch):
    from agents.review import admission

    calls = []

    def fake(session, decision, *, import_verification=None):
        calls.append((decision, import_verification))
        if decision["source_ref"]["id"] == "c4":
            raise admission.AdmissionValidationError("category_type 'x' is not a type")
        return {"canonical_entity_id": "a-" + decision["source_ref"]["id"],
                "promotion_action": "created"}

    monkeypatch.setattr(admission, "apply_review_decision", fake)
    _final_check(monkeypatch, {"c3": ("same", "x-1")})

    class _Session:
        def rollback(self):
            pass

    b = batch(admission="directory", attestation={"source": True, "authorized": True}, rows=[
        actor_row(2), actor_row(3, category_type=None), actor_row(4), actor_row(5)])
    b["rows"][2]["match"] = {"kind": "existing", "entity_id": "x-1"}
    result = {"batch_key": "k", "rows": [
        {"row_number": n, "outcome": "staged", "source_table": "search_candidate",
         "source_id": f"c{i}"} for i, n in ((1, 2), (2, 3), (3, 4), (4, 5))]}
    result["rows"][3]["source_id"] = "c4"
    out = {o["row_number"]: o for o in feed.admit_directory(_Session(), b, result)}
    # Nothing waits in Review: stored, or a matching record updated, or refused with why.
    assert out[2]["outcome"] == "stored" and out[3]["outcome"] == "stored"   # no type: stored
    assert out[4]["outcome"] == "matched_existing"
    assert out[5]["outcome"] == "not_stored" and "refused" in out[5]["reason"]
    first, verification = calls[0]
    assert first["decision_kind"] == "new" and verification["by"] == "Test Uploader"
    assert first["idempotency_key"] == "datafeed-directory:k:2"
    same, same_verification = calls[2]
    assert same["decision_kind"] == "same_existing" and same["target_id"] == "x-1"
    assert same_verification is None


def test_people_and_events_are_stored_without_the_organization_verification_label(monkeypatch):
    from agents.review import admission

    calls = []
    monkeypatch.setattr(admission, "apply_review_decision",
                        lambda s, d, *, import_verification=None: calls.append((d, import_verification))
                        or {"canonical_entity_id": "p-1"})
    _final_check(monkeypatch)
    b = batch(record_type="person", admission="directory",
              attestation={"source": True, "authorized": True},
              rows=[{"row_number": 2, "payload": {"name": "Ana Ruiz"}, "match": {"kind": "new"}}])
    result = {"batch_key": "k", "rows": [{"row_number": 2, "outcome": "staged",
                                          "source_table": "person_review_queue", "source_id": "q1"}]}
    out = feed.admit_directory(type("S", (), {"rollback": lambda self: None})(), b, result)
    assert out[0]["outcome"] == "stored"
    decision, verification = calls[0]
    assert decision["entity_type"] == "person" and verification is None
    assert decision["source_ref"] == {"table": "person_review_queue", "id": "q1"}


def test_a_possible_duplicate_is_never_added_twice(monkeypatch):
    from agents.review import admission

    def fake(session, decision, *, import_verification=None):
        raise admission.AdmissionConflict(
            "frozen entity resolution found an existing or ambiguous match; choose same existing or defer")

    monkeypatch.setattr(admission, "apply_review_decision", fake)
    _final_check(monkeypatch)
    b = batch(record_type="person", admission="directory",
              attestation={"source": True, "authorized": True},
              rows=[{"row_number": 2, "payload": {"name": "Ana Ruiz"}, "match": {"kind": "new"}}])
    result = {"batch_key": "k", "rows": [{"row_number": 2, "outcome": "staged",
                                          "source_table": "person_review_queue", "source_id": "q1"}]}
    out = feed.admit_directory(type("S", (), {"rollback": lambda self: None})(), b, result)
    assert out[0]["outcome"] == "possible_duplicate" and "not added twice" in out[0]["reason"]


def test_a_record_the_writer_holds_for_review_is_not_reported_as_stored(monkeypatch):
    # 30 Nov 2026: the Everglades REC matched University of Florida by its ufl.edu
    # address; the writer held it for review and returned UF's id, which was reported
    # as "matched_existing", so the map card said "In the directory".
    from agents.review import admission

    monkeypatch.setattr(admission, "apply_review_decision",
                        lambda s, d, *, import_verification=None: {
                            "canonical_entity_id": "uf-1", "promotion_action": "queued_for_review"})
    _final_check(monkeypatch, {"c1": ("same", "uf-1")})
    b = batch(admission="directory", attestation={"source": True, "authorized": True},
              rows=[actor_row(2)])
    b["rows"][0]["match"] = {"kind": "existing", "entity_id": "uf-1"}
    result = {"batch_key": "k", "rows": [{"row_number": 2, "outcome": "staged",
                                          "source_table": "search_candidate", "source_id": "c1"}]}
    out = feed.admit_directory(type("S", (), {"rollback": lambda self: None})(), b, result)
    assert out[0]["outcome"] == "possible_duplicate" and "not added twice" in out[0]["reason"]
    assert "entity_id" not in out[0]


def test_the_final_check_decides_a_directory_import_not_the_preview(monkeypatch):
    """8 Dec 2026, the one duplicate rule: the preview's match only suggests. A record
    the rule calls the same as one in the Directory updates it even if the preview
    said new; one it calls maybe the same waits for a person even if the preview
    said existing; one it calls new is created even if the preview said existing."""
    from agents.review import admission

    calls = []
    monkeypatch.setattr(admission, "apply_review_decision",
                        lambda s, d, *, import_verification=None: calls.append((d, import_verification))
                        or {"canonical_entity_id": d.get("target_id") or "new-1",
                            "promotion_action": "created"})
    _final_check(monkeypatch, {"c1": ("same", "a-9"), "c2": ("possible", "a-7"),
                               "c3": ("new", None)})
    b = batch(admission="directory", attestation={"source": True, "authorized": True},
              rows=[actor_row(2), actor_row(3), actor_row(4)])
    b["rows"][0]["match"] = {"kind": "new"}
    b["rows"][1]["match"] = {"kind": "existing", "entity_id": "a-7"}
    b["rows"][2]["match"] = {"kind": "existing", "entity_id": "a-8"}
    result = {"batch_key": "k", "rows": [
        {"row_number": n, "outcome": "staged", "source_table": "search_candidate",
         "source_id": f"c{i}"} for i, n in ((1, 2), (2, 3), (3, 4))]}
    out = {o["row_number"]: o for o in feed.admit_directory(
        type("S", (), {"rollback": lambda self: None})(), b, result)}
    assert out[2]["outcome"] == "matched_existing" and out[2]["entity_id"] == "a-9"
    assert out[3]["outcome"] == "possible_duplicate" and "not added twice" in out[3]["reason"]
    assert out[4]["outcome"] == "stored"
    assert [d["decision_kind"] for d, _ in calls] == ["same_existing", "new"]
    assert calls[0][0]["target_id"] == "a-9" and calls[0][1] is None
    assert "target_id" not in calls[1][0] and calls[1][1]["by"] == "Test Uploader"


@needs_db
def test_a_map_event_without_an_exact_date_is_staged_and_verified_with_edits_and_notes(session):
    """GHUS feedback, 11 Nov 2026, end to end on the test database: Beyond Africa
    (date '2026' only) is saved from a map, then verified in Review with an end
    date, audience and GHUS Notes. Each part was refused or lost before."""
    from agents.review.admission import apply_review_decision

    row = {"row_number": 2, "payload": {
        "name": "BeyondAfrica Conference Test", "event_type": "conference",
        "website": "https://beyondafrica-test.org", "sector_codes": ["AI"],
        "event_format": "in_person", "ghus_notes": "Zahra attended in Austin."},
        "original": {}, "match": {"kind": "new"}}
    staged = feed.stage_batch(session, batch("event", rows=[row], method="map",
                                             file_name=None, file_sha256=None))
    assert staged["rows"][0]["outcome"] == "staged"
    session.commit()  # staging and the later decision are separate transactions
    done = apply_review_decision(session, {
        "entity_type": "event", "decision_kind": "new",
        "source_ref": {"table": "event_review_queue", "id": staged["rows"][0]["source_id"]},
        "reviewer": "zahra@ghus.example", "idempotency_key": "beyond-africa-test",
        "edited_payload": {"end_date": "2026-11-21", "audience": "Founders and investors",
                           "event_format": "In person"},
        "ghus_notes": "Zahra attended in Austin.",
    })
    event_id = done["canonical_entity_id"]
    event = session.execute(text("SELECT start_date, end_date, ghus_notes, event_type FROM event "
                                 "WHERE event_id = CAST(:id AS uuid)"), {"id": event_id}).one()
    assert event.start_date is None and str(event.end_date) == "2026-11-21"
    assert event.ghus_notes == "Zahra attended in Austin."
    assert event.event_type == "Conference"
    facts = dict(session.execute(text(
        "SELECT fact_key, fact_value::text FROM event_fact WHERE event_id = CAST(:id AS uuid)"),
        {"id": event_id}).all())
    assert "Founders and investors" in facts.get("audience", "")


@needs_db
def test_rejecting_with_no_reason_is_accepted_by_the_database(session):
    """Reject is Reject, then Yes (12 Nov 2026): recorded as Other: No reason given,
    which the database's fixed list accepts."""
    from agents.review.admission import apply_review_decision

    row = {"row_number": 2, "payload": {
        "name": "AfroTech Conference Test", "event_type": "conference",
        "website": "https://afrotech-test.org", "sector_codes": ["AI"]},
        "original": {}, "match": {"kind": "new"}}
    staged = feed.stage_batch(session, batch("event", rows=[row], method="map",
                                             file_name=None, file_sha256=None))
    session.commit()
    done = apply_review_decision(session, {
        "entity_type": "event", "decision_kind": "reject",
        "source_ref": {"table": "event_review_queue", "id": staged["rows"][0]["source_id"]},
        "reviewer": "zahra@ghus.example", "idempotency_key": "afrotech-reject-test",
        "edited_payload": {}, "rejection_reason": "Other", "rejection_reason_other": "No reason given",
    })
    assert done["status"] in ("rejected", "rejected_by_reviewer")


@needs_db
def test_an_event_created_by_a_parallel_run_is_not_created_twice(session):
    """12 Nov 2026: runs go side by side (one per person); creation takes a lock
    and looks one last time for the same record made by another run."""
    from agents.discovery.promote import _insert_event, created_meanwhile, insert_source

    source = insert_source(session, source_url="https://parallel-test.org",
                           fetched_at="2026-11-12T10:00:00+00:00", description="parallel test")
    payload = {"name": "Parallel Run Summit Test", "start_date": "2027-03-04", "website": "https://parallel-test.org"}
    assert created_meanwhile(session, "event", payload) is None
    made = _insert_event(session, dict(payload), source)
    assert created_meanwhile(session, "event", {**payload, "name": "parallel run summit test"}) == made
    # Another edition (another date) is another event.
    assert created_meanwhile(session, "event", {**payload, "start_date": "2028-03-04"}) is None
    # Only recent records count: an old one is left to the normal duplicate check.
    session.execute(text("UPDATE event SET created_at = now() - interval '2 days' "
                         "WHERE event_id = CAST(:id AS uuid)"), {"id": made})
    assert created_meanwhile(session, "event", payload) is None


@needs_db
def test_a_person_whose_organization_is_not_in_the_directory_is_stored_and_flagged(session):
    """GHUS, 13 Nov 2026: a person is no longer refused because their organization
    is not in the directory. The person is stored, unlinked, with the
    organization's name kept; the outcome names it for the team to look up."""
    org = "Organization Not In Directory Test 7f3a"
    row = {"row_number": 2, "payload": {
        "name": "Ana Test Ruiz", "role": "Director", "affiliation": org,
        "linkedin_url": "https://www.linkedin.com/in/ana-test-ruiz-7f3a",
        "source_url": "https://www.linkedin.com/in/ana-test-ruiz-7f3a"},
        "original": {}, "match": {"kind": "new"}}
    imported = batch("person", rows=[row], method="manual", file_name=None, file_sha256=None,
                     admission="directory", attestation={"source": True, "authorized": True})
    staged = feed.stage_batch(session, imported)
    session.commit()
    outcomes = feed.admit_directory(session, imported, staged)
    assert [o["outcome"] for o in outcomes] == ["stored"], outcomes
    assert outcomes[0]["organization_missing"] == org
    person = outcomes[0]["entity_id"]
    links = session.execute(text("SELECT count(*) FROM actor_person WHERE person_id = CAST(:p AS uuid)"),
                            {"p": person}).scalar()
    assert links == 0                                   # nothing invented, nothing linked
    kept = session.execute(text(
        "SELECT fact_value::text FROM person_fact WHERE person_id = CAST(:p AS uuid) "
        "AND fact_key = 'affiliation_not_in_directory'"), {"p": person}).scalar()
    assert org in kept
    assert session.execute(text("SELECT count(*) FROM actor WHERE name = :n"), {"n": org}).scalar() == 0
    # The Directory shows it from that fact (src/browse.py load_people, same expression).
    shown = session.execute(text(
        "SELECT f.fact_value #>> '{}' FROM person_fact f WHERE f.person_id = CAST(:p AS uuid) "
        "AND f.fact_key = 'affiliation_not_in_directory' ORDER BY f.created_at DESC LIMIT 1"),
        {"p": person}).scalar()
    assert shown == org


@needs_db
def test_a_person_held_in_review_whose_organization_is_not_in_the_directory_can_be_verified(session):
    """13 Nov 2026: Verify on such a person in Review failed with 'exited with code 1'."""
    from agents.review.admission import apply_review_decision

    org = "Organization Not In Directory Review Test 9c1e"
    row = {"row_number": 2, "payload": {
        "name": "Omar Test Bennani", "role": "Research Analyst", "affiliation": org,
        "linkedin_url": "https://www.linkedin.com/in/omar-test-bennani-9c1e",
        "source_url": "https://www.linkedin.com/in/omar-test-bennani-9c1e"},
        "original": {}, "match": {"kind": "new"}}
    staged = feed.stage_batch(session, batch("person", rows=[row], method="upload",
                                             file_name="team.xlsx", file_sha256="ab" * 32))
    session.commit()
    done = apply_review_decision(session, {
        "entity_type": "person", "decision_kind": "new",
        "source_ref": {"table": "person_review_queue", "id": staged["rows"][0]["source_id"]},
        "reviewer": "zahra@ghus.example", "idempotency_key": "omar-review-test",
        "edited_payload": {},
    })
    assert done["status"] == "approved"
    assert done["organization_missing"] == org


@needs_db
def test_people_and_events_a_ghus_person_verifies_are_verified_not_parked(session):
    """GHUS, 13 Nov 2026: four people verified in Review showed 'Parked' in the
    Directory. A record a GHUS person decided on is Verified; one an agent found is
    still parked until someone checks it. The one-time correction fixes the
    records created before, and only those."""
    from agents.discovery.promote import _insert_person, insert_source
    from agents.enrichment.decisions import mark_reviewed_records_verified
    from agents.review.admission import apply_review_decision

    def status(table, column, entity_id):
        return session.execute(text(f"SELECT record_status FROM {table} WHERE {column} = "
                                    "CAST(:id AS uuid)"), {"id": entity_id}).scalar()

    tag = uuid.uuid4().hex[:8]
    person_row = {"row_number": 2, "payload": {
        "name": f"Leila Zq{tag} Verified", "role": "Program Manager", "affiliation": f"Unlisted Institute Zq{tag}",
        "linkedin_url": f"https://www.linkedin.com/in/leila-zq-{tag}",
        "source_url": f"https://www.linkedin.com/in/leila-zq-{tag}"},
        "original": {}, "match": {"kind": "new"}}
    event_row = {"row_number": 2, "payload": {
        "name": f"Qzx Verified Gathering {tag}", "event_type": "conference",
        "website": f"https://qzx-gathering-{tag}.org", "sector_codes": ["AI"]},
        "original": {}, "match": {"kind": "new"}}
    made = {}
    for kind, row, table in (("person", person_row, "person_review_queue"),
                             ("event", event_row, "event_review_queue")):
        staged = feed.stage_batch(session, batch(kind, rows=[row], method="manual",
                                                 file_name=None, file_sha256=None))
        session.commit()
        done = apply_review_decision(session, {
            "entity_type": kind, "decision_kind": "new",
            "source_ref": {"table": table, "id": staged["rows"][0]["source_id"]},
            "reviewer": "zahra@ghus.example", "idempotency_key": f"verified-{kind}-{tag}",
            "edited_payload": {}})
        made[kind] = done["canonical_entity_id"]
    assert status("person", "person_id", made["person"]) == "verified"
    assert status("event", "event_id", made["event"]) == "verified"

    # Records verified before the fix were left parked; an agent's own finding stays parked.
    session.execute(text("UPDATE person SET record_status = 'parked' WHERE person_id = CAST(:id AS uuid)"),
                    {"id": made["person"]})
    session.execute(text("UPDATE event SET record_status = 'parked' WHERE event_id = CAST(:id AS uuid)"),
                    {"id": made["event"]})
    source = insert_source(session, source_url="https://agent-found-4d2a.org",
                           fetched_at="2026-11-13T10:00:00+00:00", description="agent test")
    found_by_agent = _insert_person(session, {"name": "Agent Found 4d2a", "role": "Analyst"}, source,
                                    confidence=0.9)
    dry = mark_reviewed_records_verified(session)
    assert made["person"] in dry["person_ids"] and made["event"] in dry["event_ids"]
    assert found_by_agent not in dry["person_ids"]
    assert status("person", "person_id", made["person"]) == "parked"      # a dry run writes nothing
    mark_reviewed_records_verified(session, live=True)
    assert status("person", "person_id", made["person"]) == "verified"
    assert status("event", "event_id", made["event"]) == "verified"
    assert status("person", "person_id", found_by_agent) == "parked"


@needs_db
def test_an_organization_a_ghus_person_approves_as_new_is_verified_not_parked(session, monkeypatch):
    """GHUS, 23 Nov 2026: organizations approved as new in Review stayed Parked, with
    a "verify this organization" item nobody decided. The approval is that check: the
    organization is Verified at once, under the reviewer's name. The one-time
    correction verifies those approved before, and leaves agent finds Parked."""
    from agents.enrichment.decisions import mark_reviewed_records_verified
    from agents.review import admission

    def status(actor_id):
        return session.execute(text(
            "SELECT COALESCE(to_jsonb(a)->>'status', to_jsonb(a)->>'record_status') FROM actor a "
            "WHERE actor_id = CAST(:id AS uuid)"), {"id": actor_id}).scalar()

    def verify_item(actor_id):
        return session.execute(text(
            "SELECT status FROM review_item WHERE entity_id = CAST(:id AS uuid) "
            "AND review_kind = 'verify_actor'"), {"id": actor_id}).scalar()

    tag = uuid.uuid4().hex[:8]

    # Two clearly different organizations, so neither matches the other.
    unlike = {1: dict(name=f"Qzv{tag} Water Sensors", city="Wichita", location_city="Wichita",
                      state="KS", state_code="KS", description="A company that builds water sensors."),
              2: dict(name=f"Brightmoor{tag} Robotics Guild", city="Boise", location_city="Boise",
                      state="ID", state_code="ID",
                      description="A nonprofit network of farm robotics makers.")}

    def approve(n):
        row = actor_row(website=f"https://site{n}-{tag}.org",
                        source_url=f"https://site{n}-{tag}.org/about", **unlike[n])
        staged = feed.stage_batch(session, batch(rows=[row], method="manual", file_name=None,
                                                 file_sha256=None, import_name=f"Qzv {tag} {n}"))
        session.commit()
        first = staged["rows"][0]
        return admission.apply_review_decision(session, {
            "entity_type": "actor", "decision_kind": "new",
            "source_ref": {"table": first.get("source_table") or "search_candidate", "id": first["source_id"]},
            "reviewer": "zahra@ghus.example", "idempotency_key": f"verified-actor-{tag}-{n}",
            "edited_payload": {}})

    done = approve(1)
    assert done["status"] == "approved" and done["verified"] is True
    assert status(done["canonical_entity_id"]) == "verified"
    assert verify_item(done["canonical_entity_id"]) == "approved"

    # One approved before the fix: Parked, its verify item still pending.
    monkeypatch.setattr(admission, "_verify_approved_new_actor", lambda *_: False)
    before = approve(2)["canonical_entity_id"]
    assert status(before) == "parked" and verify_item(before) == "pending"
    dry = mark_reviewed_records_verified(session)
    assert before in dry["actor_ids"] and done["canonical_entity_id"] not in dry["actor_ids"]
    assert status(before) == "parked"                                   # a dry run writes nothing
    mark_reviewed_records_verified(session, live=True)
    assert status(before) == "verified" and verify_item(before) == "approved"
    decided_by = session.execute(text(
        "SELECT decided_by FROM actor_verification_event WHERE actor_id = CAST(:id AS uuid) "
        "ORDER BY recorded_at DESC LIMIT 1"), {"id": before}).scalar()
    assert decided_by == "zahra@ghus.example"


class _FakeSession:
    """Answers the two queries known_ids makes, as the live database does after 820."""

    def __init__(self, topic_table_exists):
        self.topic_table_exists, self.sql = topic_table_exists, []

    def execute(self, statement, params=None):
        sql = str(statement)
        self.sql.append(sql)

        class Result:
            def __init__(self, rows):
                self.rows = rows

            def scalar(self):
                return self.rows[0]

            def scalars(self):
                return self.rows
        if "to_regclass" in sql:
            return Result([self.topic_table_exists])
        return Result(list(params["ids"]))


def test_topic_ids_are_checked_against_the_sectors_after_migration_820():
    # 29 Nov 2026: every Verify with a topic failed on 'relation "topic" does not exist'.
    water = "63471230-55f6-4c65-820f-d6d9d90abd2c"
    after = _FakeSession(topic_table_exists=False)
    assert feed.known_ids(after, "topic", [water]) == {water}
    assert "FROM topic " not in after.sql[-1] and "FROM sector" in after.sql[-1]
    before = _FakeSession(topic_table_exists=True)
    feed.known_ids(before, "topic", [water])
    assert "FROM topic t" in before.sql[-1]
    actors = _FakeSession(topic_table_exists=False)
    feed.known_ids(actors, "actor", [water])
    assert "FROM actor WHERE" in actors.sql[-1]


def test_a_startups_stage_or_trl_is_supplied_as_its_published_words():
    """The actor table's Stage or TRL (migration 860), from the template (1 Dec 2026)."""
    ok = actor_row()["payload"]
    startup = {**ok, "actor_category": "startup", "category_type": "university_spinout",
               "development_stage": "TRL 6",
               "light_pull_values": {"published_stage_or_trl": {"stage": "TRL 6",
                                                                "evidence": "TRL 6"}}}
    assert feed.check_actor(startup, method="upload", submitted_at=NOW) == []
    company = {**ok, "light_pull_values": {"published_stage_or_trl": {"stage": "TRL 6",
                                                                      "evidence": "TRL 6"}}}
    assert any("startup" in p for p in feed.check_actor(company, method="upload",
                                                         submitted_at=NOW))
    estimated = {**startup, "light_pull_values": {"published_stage_or_trl": {"stage": "TRL 6"}}}
    assert any("published evidence" in p for p in feed.check_actor(
        estimated, method="upload", submitted_at=NOW))
