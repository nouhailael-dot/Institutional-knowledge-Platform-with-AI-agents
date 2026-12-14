"""Data Feed: templates, safe parsing, row checks, preview, confirmation, Review.

Most tests need nothing but this checkout. The end-to-end tests stage into a
disposable local database (DATAFEED_TEST_DATABASE_URL ending in
``_datafeed_test``) through the real backend command, and remove what they
staged afterwards.
"""

from __future__ import annotations

import io
import json
import os
import time
import zipfile
from pathlib import Path

import pytest
from openpyxl import Workbook, load_workbook

from src.datafeed import contract, parse, reference, templates, validate
from src.datafeed.service import DataFeedError, DataFeedService

VOCAB = reference.vocabularies(None)


def filled_xlsx(record_type: str, rows: list[dict[str, str]]) -> bytes:
    """The official template with rows typed into it, by header (no required mark)."""
    wb = load_workbook(io.BytesIO(templates.build_xlsx(record_type, VOCAB)))
    ws = wb[contract.SHEET_NAMES[record_type]]
    columns = {contract.header_key(c.value): c.column for c in ws[1]}
    for r, row in enumerate(rows, 2):
        for header, value in row.items():
            ws.cell(row=r, column=columns[contract.header_key(header)], value=value)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def csv_bytes(record_type: str, rows: list[dict[str, str]], *, sep=",", encoding="utf-8-sig"):
    headers = [f.template_header for f in contract.fields(record_type)]
    by_key = {contract.header_key(h): i for i, h in enumerate(headers)}
    lines = [sep.join(headers)]
    for row in rows:
        cells = [""] * len(headers)
        for header, value in row.items():
            cells[by_key[contract.header_key(header)]] = value
        lines.append(sep.join(f'"{c}"' if sep in c or '"' in c else c for c in cells))
    return ("\r\n".join(lines) + "\r\n").encode(encoding)


ACTOR = {"Official name": "Prairie Water Lab Inc.", "Website": "https://prairiewaterlab-test.org",
         "Organization Category": "Company / Corporate Organization", "Category Type": "SME",
         "Description": "A company that builds water sensors for farms.", "Sector": "Water",
         "City": "Wichita", "State": "Kansas",
         "Source URL": "https://prairiewaterlab-test.org/about"}


# ------------------------------------------------------------------ templates
def test_templates_follow_the_contract_and_carry_their_identity():
    for record_type in contract.RECORD_TYPES:
        wb = load_workbook(io.BytesIO(templates.build_xlsx(record_type, VOCAB)))
        assert wb.sheetnames == ["Instructions", contract.SHEET_NAMES[record_type], "Field Guide",
                                 "Examples", "Lists"]
        assert wb["Lists"].sheet_state == "veryHidden"
        assert [c.value for c in wb["Lists"][1]][:3] == ["ghus-datafeed", record_type,
                                                         contract.TEMPLATE_VERSION]
        data = wb[contract.SHEET_NAMES[record_type]]
        headers = [c.value for c in data[1]]
        assert headers == [f.template_header for f in contract.fields(record_type)]
        assert not any(any(c.value for c in row) for row in data.iter_rows(min_row=2))
        assert all(r[0].value.startswith("Column") or r[0].value for r in wb["Field Guide"].iter_rows())
        names = [r[0].value for r in wb["Examples"].iter_rows(min_row=3)]
        assert names and all(n.startswith("EXAMPLE - ") for n in names)
        csv_headers = templates.build_csv(record_type).decode("utf-8-sig").strip().split(",")
        assert csv_headers == headers


def test_required_columns_are_marked_and_internal_columns_never_offered():
    actor = [f.template_header for f in contract.fields("actor")]
    assert "Name *" in actor and "Category *" in actor and "Sector *" in actor
    every = " ".join(f.key for t in contract.RECORD_TYPES for f in contract.fields(t))
    for internal in ("actor_id", "created_at", "updated_at", "verification", "run_id",
                     "status", "actor_type", "pointer", "rankings", "published_stage_or_trl"):
        assert internal not in every.split()


def test_dropdowns_cover_every_controlled_column_and_type_follows_category():
    wb = load_workbook(io.BytesIO(templates.build_xlsx("actor", VOCAB)))
    rules = wb["Organizations"].data_validations.dataValidation
    formulas = [r.formula1 for r in rules]
    assert any(f.startswith("INDIRECT(") for f in formulas)          # Category Type
    assert not any(f.startswith("=") for f in formulas)
    names = set(wb.defined_names)
    for category in VOCAB["actor_categories"]:
        assert templates.range_name(category["label"]) in names
    offered = [f for f in contract.fields("actor") if f.kind == "enum"
               and (f.vocab == "category_types" or VOCAB.get(f.vocab))]
    assert len(rules) == len(offered)          # topics come from the database only


# ------------------------------------------------------------------ parsing
def test_a_filled_template_and_its_csv_read_the_same():
    from_xlsx = parse.parse_upload("a.xlsx", filled_xlsx("actor", [ACTOR]), "actor")
    from_csv = parse.parse_upload("a.csv", csv_bytes("actor", [ACTOR]), "actor")
    assert from_xlsx.template["template_version"] == contract.TEMPLATE_VERSION
    assert parse.check_headers(from_xlsx, "actor") == []
    assert parse.check_headers(from_csv, "actor") == []
    assert from_xlsx.rows[0]["row_number"] == 2
    picked = {k: v for k, v in from_xlsx.rows[0]["values"].items() if v}
    assert picked == {k: v for k, v in from_csv.rows[0]["values"].items() if v}


def test_semicolon_and_windows_csv_are_read_and_said():
    parsed = parse.parse_upload("a.csv", csv_bytes("actor", [{**ACTOR, "City": "Mérida"}],
                                                   sep=";", encoding="cp1252"), "actor")
    assert any("';'" in n for n in parsed.notes)
    assert any("Windows-1252" in n for n in parsed.notes)
    assert parsed.rows[0]["values"]["City"] == "Mérida"


@pytest.mark.parametrize("name, data, message", [
    ("a.txt", b"x", ".xlsx or a .csv"),
    ("a.csv", b"", "empty"),
    ("a.csv", b"x" * (parse.MAX_BYTES + 1), "5 MB"),
    ("a.xlsx", b"not a zip", "not a valid .xlsx"),
    ("a.csv", b"a,b\x00,c", "binary"),
], ids=["extension", "empty", "too-large", "not-a-workbook", "binary-csv"])
def test_unsafe_or_wrong_files_are_refused(name, data, message):
    with pytest.raises(parse.UploadRefused, match=message):
        parse.parse_upload(name, data, "actor")


def _zip(parts: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return out.getvalue()


def test_macros_external_links_and_compression_bombs_are_refused():
    base = {"[Content_Types].xml": b"<x/>", "xl/workbook.xml": b"<x/>"}
    with pytest.raises(parse.UploadRefused, match="macros"):
        parse.check_container(_zip({**base, "xl/vbaProject.bin": b"x"}))
    with pytest.raises(parse.UploadRefused, match="macros"):
        parse.check_container(_zip({**base, "xl/externalLinks/externalLink1.xml": b"x"}))
    with pytest.raises(parse.UploadRefused, match="compressed suspiciously|60 MB"):
        parse.check_container(_zip({**base, "xl/worksheets/sheet1.xml": b"A" * (8 * 1024 * 1024)}))


def test_formulas_are_never_evaluated_and_are_reported_on_their_row():
    data = filled_xlsx("actor", [{**ACTOR, "Official name": '=SUM(A1:A3)'}])
    parsed = parse.parse_upload("a.xlsx", data, "actor")
    row = parsed.rows[0]
    result = validate.RowChecker("actor", VOCAB).check(row["row_number"], row["values"])
    assert any("starts like a formula" in e for e in result["errors"])
    assert not any("is required" in e for e in result["errors"])
    assert parse.formula_like("@SUM(A1)") and parse.formula_like("+cmd")
    assert not parse.formula_like("-12.5") and not parse.formula_like("Plain text")


def test_headers_must_match_the_selected_template_version():
    parsed = parse.parse_upload("e.xlsx", filled_xlsx("event", []), "actor")
    problems = parse.check_headers(parsed, "actor")
    assert any("Events template" in p for p in problems)
    renamed = csv_bytes("actor", [ACTOR]).replace(b"Name *,", b"Org name,", 1)
    problems = parse.check_headers(parse.parse_upload("a.csv", renamed, "actor"), "actor")
    assert "Unknown column 'Org name'. Headers must not be renamed." in problems
    assert any(p.startswith("Missing columns: Name *") for p in problems)
    old = parse.parse_upload("a.xlsx", filled_xlsx("actor", [ACTOR]), "actor")
    old.template["template_version"] = "2026-01-01.1"
    assert any("Download the current template" in p for p in parse.check_headers(old, "actor"))


# ------------------------------------------------------------------ row checks
def check(record_type, row, number=2):
    values = {h: "" for h in (f.template_header for f in contract.fields(record_type))}
    for header, value in row.items():
        values[next(h for h in values if contract.header_key(h) == contract.header_key(header))] = value
    return validate.RowChecker(record_type, VOCAB).check(number, values)


def test_a_valid_actor_becomes_the_staged_payload():
    result = check("actor", {**ACTOR, "Recent activity": "Pilot with K-State",
                             "Recent activity date": "2026-05-14",
                             "Company: ownership and size": "Private, 25 employees"})
    assert result["errors"] == []
    p = result["payload"]
    assert (p["actor_category"], p["category_type"], p["state_code"], p["primary_sector"]) == \
        ("company", "small_mid_size", "KS", "WATER")
    assert p["country"] == "USA"                     # implied by a US state, and said; one form (24 Nov 2026)
    assert any("Country was empty" in w for w in result["warnings"])
    assert p["light_pull_values"] == {
        "recent_activity": {"description": "Pilot with K-State", "date": "2026-05-14"},
        "ownership_and_size": "Private, 25 employees"}


def test_category_and_type_must_belong_together():
    result = check("actor", {**ACTOR, "Organization Category": "University / Academic Institution"}, 12)
    assert ("Row 12: Category is University / Academic Institution, but Category Type "
            "'SME' belongs to Company / Corporate Organization.") in result["errors"]
    result = check("actor", {**ACTOR, "Category Type": "Not Applicable"})
    assert any("needs a one-line Classification Note" in e for e in result["errors"])
    result = check("actor", {**ACTOR, "Category Type": ""})
    assert result["errors"] == [] and "category_type" not in result["payload"]
    assert any("Pending Classification" in w for w in result["warnings"])


def test_required_fields_types_and_lists():
    result = check("actor", {"Website": "not a web page", "Organization Category": "Bakery",
                             "Sector": "Space"})
    errors = " ".join(result["errors"])
    assert "Name is required" in errors
    assert "Website is not a web address" in errors
    assert "Category 'Bakery' is not an allowed value" in errors
    assert "Sector 'Space' is not an allowed value" in errors


def test_geography_is_normalised_and_the_region_is_never_trusted():
    assert check("actor", {**ACTOR, "State": "ks"})["payload"]["state_code"] == "KS"
    result = check("actor", {**ACTOR, "State": "TX", "Region": "Northeast"})
    assert any("does not match the State TX" in e and "South Central / Texas Gulf" in e
               for e in result["errors"])
    assert check("actor", {**ACTOR, "State": "TX", "Region": "South Central / Texas Gulf"})[
        "errors"] == []
    result = check("actor", {**ACTOR, "State": "Atlantis"})
    assert any("is not a US state" in e for e in result["errors"])
    result = check("actor", {**ACTOR, "State": "", "Country": "Morocco"})
    assert result["errors"] == [] and any("outside the US" in w for w in result["warnings"])


def test_light_pull_boxes_belong_to_their_category_and_activity_needs_a_date():
    result = check("actor", {**ACTOR, "University: public or private": "Public"})
    assert any("is only for University / Academic Institution" in e for e in result["errors"])
    # The record is saved without the undated activity (GHUS, 29 Nov 2026).
    result = check("actor", {**ACTOR, "Recent activity": "Opened a lab"})
    assert result["errors"] == [] and any("no date" in w for w in result["warnings"])
    assert "recent_activity" not in (result["payload"].get("light_pull_values") or {})
    long = " ".join(["One sentence."] * 4)
    assert any("1-3 sentences" in e for e in check("actor", {**ACTOR, "Description": long})["errors"])


def test_classification_evidence_columns_are_required_where_the_rules_need_them():
    assert any("Description is required" in e
               for e in check("actor", {**ACTOR, "Description": ""})["errors"])
    startup = {**ACTOR, "Organization Category": "Startup / Emerging Technology Company",
               "Category Type": "University Spinout"}
    # Information not found does not stop a record (GHUS, 29 Nov 2026): a warning, not an error.
    bare = check("actor", startup)
    assert bare["errors"] == [] and any("development stage" in w for w in bare["warnings"])
    ok = check("actor", {**startup, "Startup: development stage": "Pilot with two utilities"})
    assert ok["errors"] == [] and ok["payload"]["development_stage"] == "Pilot with two utilities"
    assert any("only for Startup" in e for e in check(
        "actor", {**ACTOR, "Startup: development stage": "Seed"})["errors"])
    lab = {**ACTOR, "Organization Category": "National Laboratory", "Category Type": "Government-Direct"}
    lab_checked = check("actor", lab)
    assert lab_checked["errors"] == [] and any("formal designation" in w for w in lab_checked["warnings"])


def test_parent_needs_its_relationship_and_example_rows_are_refused():
    result = check("actor", {**ACTOR, "Parent organization": "University of Arizona"})
    assert any("Link Type is required" in e for e in result["errors"])
    result = check("actor", {**ACTOR, "Official name": "EXAMPLE - Prairie Water Lab"})
    assert any("example row" in e for e in result["errors"])


def test_event_dates_and_identity():
    event = {"Event name": "Great Plains Water Summit", "Event type": "Summit",
             "Start date": "2027-04-02", "End date": "2027-04-03",
             "Official event URL": "https://gpws-test.org", "Format": "Online"}
    result = check("event", event)
    assert result["errors"] == []
    assert result["payload"]["location"] == "Online"
    assert any("no confirmed host" in w for w in result["warnings"])
    result = check("event", {**event, "End date": "2027-04-01"})
    assert any("is before the Start date" in e for e in result["errors"])
    # The templates ask for MM/DD/YYYY; it is stored as ISO, like an Excel date cell.
    result = check("event", {**event, "Start date": "04/02/2027", "End date": "4/3/2027"})
    assert result["errors"] == []
    assert (result["payload"]["start_date"], result["payload"]["end_date"]) == (
        "2027-04-02", "2027-04-03")
    result = check("event", {**event, "Start date": "02/30/2027"})
    assert any("is not a date: use MM/DD/YYYY" in e for e in result["errors"])
    result = check("event", {**event, "Event type": "Party"})
    assert any("Event type 'Party' is not an allowed value" in e for e in result["errors"])


def test_people_need_an_organisation_a_checkable_link_and_a_real_linkedin():
    person = {"First name": "Ana", "Last name": "Ruiz", "Organization": "University of Arizona",
              "Public LinkedIn URL": "https://www.linkedin.com/in/ana-test",
              "Expertise": "groundwater; aquifer recharge"}
    result = check("person", person)
    assert result["errors"] == []
    assert result["payload"]["name"] == "Ana Ruiz"
    assert result["payload"]["research_area"] == "groundwater; aquifer recharge"
    result = check("person", {**person, "Public LinkedIn URL": "https://example.org/ana"})
    assert any("not a linkedin.com address" in e for e in result["errors"])
    result = check("person", {"First name": "Ana", "Last name": "Ruiz", "Organization": "University of Arizona"})
    assert any("so the record can be checked" in e for e in result["errors"])
    assert any("Profile incomplete" in w for w in check("person", {
        **person, "Public LinkedIn URL": "", "Source URL": "https://a.edu/x"})["warnings"])


def test_the_same_record_twice_in_one_file_is_merged_and_gains_the_other_sector():
    """8 Dec 2026, the one duplicate rule: a copy is merged into the first row, not
    sent back for correction; a sector only the copy had is added, never swapped."""
    rows = [check("actor", ACTOR, 2),
            check("actor", {**ACTOR, "Official name": "Prairie Water Lab",
                            "Website": "https://www.prairiewaterlab-test.org/",
                            "Sector": "Energy", "City": ""}, 7)]
    validate.file_duplicates("actor", rows)
    first, copy = rows
    assert copy["errors"] == [] and copy["merged_into"] == 2
    assert first["payload"]["primary_sector"] == "WATER"
    assert first["payload"]["sector_codes"] == ["WATER", "ENERGY"]
    assert "sectors added: ENERGY" in first["warnings"][-1]
    assert first["payload"]["city"] == "Wichita"            # the first row's values stay
    # "It will have both become primary" (8 Dec 2026): each copy's primary sector.
    assert first["payload"]["primary_sector_codes"] == ["WATER", "ENERGY"]
    assert "primary sectors: WATER, ENERGY" in first["warnings"][-1]


def test_copies_under_the_same_primary_sector_bring_one_primary():
    rows = [check("actor", ACTOR, 2),
            check("actor", {**ACTOR, "Official name": "Prairie Water Lab",
                            "Other Sectors": "Energy"}, 3)]
    validate.file_duplicates("actor", rows)
    assert rows[1]["merged_into"] == 2
    assert rows[0]["payload"]["sector_codes"] == ["WATER", "ENERGY"]
    assert "primary_sector_codes" not in rows[0]["payload"]   # Energy was only an other sector


def test_rows_that_may_be_one_record_are_both_kept_and_flagged():
    # The same name on two different websites: perhaps two places - Review decides.
    rows = [check("actor", ACTOR, 2),
            check("actor", {**ACTOR, "Website": "https://prairie-water-lab.example"}, 3)]
    validate.file_duplicates("actor", rows)
    assert not rows[1].get("merged_into") and rows[1]["errors"] == []
    assert "may be the same record as row 2" in rows[1]["warnings"][-1]


# ------------------------------------------------------------------ service
class FakeBridge:
    configured = True
    database_url = ""

    def __init__(self):
        self.checked, self.staged = [], []

    def check(self, batch):
        self.checked.append(batch)
        return {"status": "checked", "rows": [
            {"row_number": r["row_number"], "errors": [], "warnings": [],
             "outcome": "would_stage"} for r in batch["rows"]], "already_imported_run_id": None}

    def stage(self, batch):
        self.staged.append(batch)
        out = {"status": "staged", "run_id": "00000000-0000-0000-0000-00000000abcd",
               "staged": len(batch["rows"]), "already_awaiting_review": 0,
               "rows": [{"row_number": r["row_number"], "outcome": "staged"}
                        for r in batch["rows"]]}
        if batch.get("admission") == "directory":
            if batch["record_type"] == "actor" and batch.get("ai_enrichment", True):
                out["admissions_pending"] = True
            else:
                out["admissions"] = [{"row_number": r["row_number"], "outcome": "stored"}
                                     for r in batch["rows"]]
        return out

    def start_enrich_then_admit(self, run_id, max_usd, log_path):
        self.enriched = (run_id, max_usd)
        return 4242


@pytest.fixture
def service(tmp_path):
    return DataFeedService(bridge=FakeBridge(), connect=None, preview_dir=tmp_path / "previews")


def test_preview_then_explicit_confirmation_stages_only_valid_rows(service):
    bad = {**ACTOR, "Official name": "", "Website": "https://other-test.org"}
    preview = service.validate_upload("actor", "kansas.xlsx", filled_xlsx("actor", [ACTOR, bad]))
    assert preview["counts"]["total"] == 2 and preview["counts"]["needs_correction"] == 1
    assert preview["can_confirm"] and preview["file"]["name"] == "kansas.xlsx"
    assert len(preview["file"]["sha256"]) == 64
    assert service.bridge.staged == []                               # nothing yet
    with pytest.raises(DataFeedError, match="would be left out"):
        service.confirm(preview["preview_id"], uploaded_by="Test Uploader", attest_source=True, admission="review", import_name="Kansas", accept_left_out=False)
    result = service.confirm(preview["preview_id"], uploaded_by="Test Uploader", attest_source=True, admission="review", import_name="Kansas", accept_left_out=True)
    assert result["staged"] == 1 and result["left_out"] == 1
    batch = service.bridge.staged[0]
    assert [r["row_number"] for r in batch["rows"]] == [2]
    assert batch["rows_total"] == 2 and batch["rows_invalid"] == 1
    assert batch["uploaded_by"] == "Test Uploader" and batch["file_name"] == "kansas.xlsx"
    assert batch["admission"] == "review" and batch["attestation"]["source"] is True
    assert "Compass import" in batch["attestation"]["text"]
    assert batch["rows"][0]["original"]["Name *"] == "Prairie Water Lab Inc."
    with pytest.raises(DataFeedError, match="expired"):
        service.preview(preview["preview_id"])                         # deleted once staged


def test_the_uploader_is_named_confirms_the_source_and_attests_for_verified(service):
    preview = service.validate_upload("actor", "a.csv", csv_bytes("actor", [ACTOR]))
    pid = preview["preview_id"]
    with pytest.raises(DataFeedError, match="Give your name"):
        service.confirm(pid, import_name="K", accept_left_out=False, attest_source=True)
    with pytest.raises(DataFeedError, match="GHUS source"):
        service.confirm(pid, import_name="K", accept_left_out=False, uploaded_by="Ana")
    with pytest.raises(DataFeedError, match="authorized GHUS staff"):
        service.confirm(pid, import_name="K", accept_left_out=False, uploaded_by="Ana",
                        attest_source=True, admission="verified")
    done = service.confirm(pid, import_name="K", accept_left_out=False, uploaded_by="Ana",
                           attest_source=True, admission="verified", attest_authorized=True)
    batch = service.bridge.staged[-1]
    assert batch["admission"] == "verified" and batch["attestation"]["authorized"] is True
    assert done["admission"] == "verified" and done["uploaded_by"] == "Ana"
    events = service.validate_manual("event", [{"name": "Water Summit", "event_type": "Summit",
                                                "start_date": "2027-04-02",
                                                "website": "https://ws-test.org"}])
    with pytest.raises(DataFeedError, match="Only organizations"):
        service.confirm(events["preview_id"], import_name="E", accept_left_out=False,
                        uploaded_by="Ana", attest_source=True, admission="verified",
                        attest_authorized=True)


def test_a_map_card_merged_from_copies_keeps_each_copys_primary_sector(service):
    card = {"name": "Prairie Water Lab Inc.", "website": "https://prairiewaterlab-test.org",
            "actor_category": "Company / Corporate Organization", "category_type": "SME",
            "description": "A company that builds water sensors for farms.",
            "primary_sector": "Water", "additional_sectors": "Energy; Mining",
            "city": "Wichita", "state_code": "Kansas",
            "source_url": "https://prairiewaterlab-test.org/about",
            "map_primary_sectors": ["Water", "Energy"]}
    preview = service.validate_manual("actor", [card], method="map")
    assert preview["rows"][0]["payload"]["primary_sector_codes"] == ["WATER", "ENERGY"]
    # Only Explore and Map sends it; a primary the card does not have is left out.
    with pytest.raises(DataFeedError, match="Unknown fields"):
        service.validate_manual("actor", [card], method="manual")
    odd = service.validate_manual("actor", [{**card, "map_primary_sectors": ["Water", "Health"]}],
                                  method="map")
    assert "primary_sector_codes" not in odd["rows"][0]["payload"]


def test_a_copy_merged_in_the_preview_is_not_sent_on_its_own(service):
    copy = {**ACTOR, "Official name": "Prairie Water Lab", "Sector": "Energy"}
    preview = service.validate_upload("actor", "a.csv", csv_bytes("actor", [ACTOR, copy]))
    assert [r["status"] for r in preview["rows"]] == ["new", "merged"]
    assert preview["counts"]["valid"] == 1 and preview["counts"]["merged"] == 1
    assert preview["counts"]["needs_correction"] == 0
    assert preview["rows"][1]["merged_into"] == preview["rows"][0]["row_number"]
    assert [r["row_number"] for r in service.bridge.checked[-1]["rows"]] == [
        preview["rows"][0]["row_number"]]
    service.confirm(preview["preview_id"], import_name="Merged", accept_left_out=False,
                    uploaded_by="Test Uploader", attest_source=True, attest_authorized=True)
    sent = service.bridge.staged[-1]["rows"]
    assert len(sent) == 1 and sent[0]["payload"]["sector_codes"] == ["WATER", "ENERGY"]


def test_a_preview_needs_a_name_and_expires(service, monkeypatch):
    preview = service.validate_upload("actor", "a.csv", csv_bytes("actor", [ACTOR]))
    with pytest.raises(DataFeedError, match="name"):
        service.confirm(preview["preview_id"], uploaded_by="Test Uploader", attest_source=True, import_name=" ", accept_left_out=False)
    path = service.preview_dir / f"{preview['preview_id']}.json"
    old = time.time() - 25 * 3600
    os.utime(path, (old, old))
    with pytest.raises(DataFeedError, match="expired"):
        service.preview(preview["preview_id"])
    with pytest.raises(DataFeedError, match="Unknown preview"):
        service.preview("../../etc/passwd")


def test_manual_entry_uses_the_same_checks(service):
    preview = service.validate_manual("event", [{
        "name": "Great Plains Water Summit", "event_type": "Summit", "start_date": "2027-04-02",
        "website": "https://gpws-test.org"}])
    assert preview["method"] == "manual" and preview["counts"]["valid"] == 1
    with pytest.raises(DataFeedError, match="Unknown fields"):
        service.validate_manual("event", [{"event_id": "x"}])
    with pytest.raises(DataFeedError, match="At most"):
        service.validate_manual("event", [{}] * 51)


def test_wrong_columns_stop_at_the_header(service):
    preview = service.validate_upload("person", "a.xlsx", filled_xlsx("actor", [ACTOR]))
    assert preview["header_problems"] and not preview["rows"] and not preview["can_confirm"]


def test_unconfigured_staging_still_checks_but_cannot_send(tmp_path):
    bridge = FakeBridge()
    bridge.configured = False
    service = DataFeedService(bridge=bridge, connect=None, preview_dir=tmp_path)
    preview = service.validate_upload("actor", "a.csv", csv_bytes("actor", [ACTOR]))
    assert preview["counts"]["valid"] == 1 and not preview["can_confirm"]
    assert any("staging is not configured" in n for n in preview["notes"])


def test_routes(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from backend import datafeed_routes
    from backend.app import app

    service = DataFeedService(bridge=FakeBridge(), connect=None, preview_dir=tmp_path)
    monkeypatch.setattr(datafeed_routes, "datafeed_service", lambda: service)
    client = TestClient(app)
    catalog = client.get("/api/datafeed/catalog").json()
    assert catalog["template_version"] == contract.TEMPLATE_VERSION
    xlsx = client.get("/api/datafeed/templates/actor.xlsx")
    assert xlsx.status_code == 200 and "GHUS_Organizations_Template.xlsx" in xlsx.headers[
        "content-disposition"]
    assert client.get("/api/datafeed/templates/event.csv").content.decode("utf-8-sig").startswith(
        "Name *")
    assert client.get("/api/datafeed/templates/hub.xlsx").status_code == 400
    response = client.post("/api/datafeed/validate", data={"record_type": "actor"},
                           files={"file": ("a.csv", csv_bytes("actor", [ACTOR]), "text/csv")})
    preview = response.json()
    assert response.status_code == 200 and preview["counts"]["valid"] == 1
    done = client.post(f"/api/datafeed/previews/{preview['preview_id']}/confirm",
                       json={"import_name": "Route test", "uploaded_by": "Test Uploader",
                             "attest_source": True, "attest_authorized": True}).json()
    assert done["staged"] == 1 and done["admission"] == "directory"   # the default since 3 Nov
    assert client.post("/api/datafeed/validate", data={"record_type": "actor"},
                       files={"file": ("a.txt", b"x", "text/plain")}).status_code == 400


# ------------------------------------------------------------------ end to end (isolated DB)
URL = os.environ.get("DATAFEED_TEST_DATABASE_URL", "")
BACKEND = Path(os.environ.get("GHUS_DATAFEED_PROJECT_ROOT")
               or Path(__file__).resolve().parents[1] / "ghus-backend")
needs_db = pytest.mark.skipif(
    not URL or "127.0.0.1:55432" not in URL or not URL.endswith("_datafeed_test")
    or not (BACKEND / "agents" / "datafeed" / "stage_import.py").is_file(),
    reason="DATAFEED_TEST_DATABASE_URL (*_datafeed_test) and the backend checkout are required")


@pytest.fixture
def live(tmp_path):
    import psycopg

    from src.datafeed.bridge import DataFeedBridge

    bridge = DataFeedBridge(project_root=BACKEND, database_url=URL)
    service = DataFeedService(bridge=bridge, preview_dir=tmp_path)
    reference.clear_cache()
    runs: list[str] = []
    yield service, runs
    conninfo = URL.replace("postgresql+psycopg://", "postgresql://")
    with psycopg.connect(conninfo, autocommit=True) as c:      # remove what the test staged
        for run in runs:
            sources = [r[0] for r in c.execute(
                "SELECT q.source_id FROM person_review_queue q JOIN staged_record s "
                "USING (staged_record_id) WHERE s.run_id = %s::uuid", (run,)).fetchall()]
            # The run's staged rows and queue rows go with it (ON DELETE CASCADE).
            c.execute("DELETE FROM scrape_run WHERE run_id = %s::uuid", (run,))
            c.execute("DELETE FROM source WHERE source_id = ANY(%s)", (sources,))


@needs_db
def test_end_to_end_upload_matches_stages_and_appears_in_review(live):
    service, runs = live
    suffix = str(int(time.time() * 1000))
    rows = [{**ACTOR, "Official name": f"Prairie Water Lab {suffix} Inc.",
             "Website": f"https://pwl-{suffix}.org", "Source URL": f"https://pwl-{suffix}.org/a"},
            {"Official name": "ADM", "Website": "https://www.adm.com",
             "Organization Category": "Company / Corporate Organization", "Category Type": "Public Company",
             "Description": "An agricultural processing and food ingredient company.",
             "Sector": "Agriculture", "State": "IL"},
            {**ACTOR, "Official name": f"Water Unit {suffix}", "Website": f"https://wu-{suffix}.org",
             "Organization Category": "Research Center / Institute / Laboratory", "Category Type": "",
             "Parent organization": "3M Research Laboratories", "Relationship to parent": "Unit of"}]
    data = filled_xlsx("actor", rows)
    preview = service.validate_upload("actor", f"e2e-{suffix}.xlsx", data)
    statuses = [r["status"] for r in preview["rows"]]
    # ADM may already wait in Review from an earlier import: then it is not sent again.
    assert statuses[0] == "new" and statuses[2] == "new", preview["rows"]
    assert statuses[1] in ("existing", "waiting")
    assert preview["backend_checked"]
    assert preview["rows"][1]["match"]["name"] == "ADM (Archer Daniels Midland)"
    assert preview["rows"][2]["payload"]["parent_connection"]["relationship_type"] == "unit_of"
    result = service.confirm(preview["preview_id"], uploaded_by="Test Uploader", attest_source=True, admission="review", import_name=f"E2E {suffix}",
                             accept_left_out=False)
    runs.append(result["run_id"])
    assert result["status"] == "staged" and result["staged"] == (3 if statuses[1] == "existing" else 2)

    # The same file again is not staged twice.
    again = service.validate_upload("actor", f"e2e-{suffix}.xlsx", data)
    assert again["already_imported_run_id"] == result["run_id"] and not again["can_confirm"]
    assert {r["status"] for r in again["rows"]} <= {"waiting", "existing"}

    # History and per-record status. A Review import is hidden from Import History
    # since the Directory decision (3 Nov 2026); its counts still work underneath.
    assert result["run_id"] not in {i["run_id"] for i in service.history()}
    item = next(i for i in _history_with_review(service) if i["run_id"] == result["run_id"])
    assert (item["import_name"], item["counts"]["pending"], item["status"]) == (
        f"E2E {suffix}", result["staged"], "Awaiting Review")
    assert {r["status"] for r in service.import_records(result["run_id"])} == {"Awaiting Review"}

    # Review lists them under their own Data Feed run, with the match offered.
    from src.review.postgres_source import PostgresReviewSource

    source = PostgresReviewSource(URL.replace("+psycopg", ""))
    candidates, _ = source.fetch_candidates()
    mine = [c for c in candidates if c["source_run_id"] == f"datafeed:{result['run_id']}"]
    assert len(mine) == result["staged"]
    assert all(c["source_description"] == f"Data Feed import: E2E {suffix} · e2e-{suffix}.xlsx"
               for c in mine)
    for candidate in mine:
        assert candidate["payload"]["_record_origin"] == "ghus_uploaded_doc"
    adm = next((c for c in mine if c["payload"]["name"] == "ADM"), None)
    if adm is not None:
        assert adm["agent_metadata"]["top_matches"][0]["name"] == "ADM (Archer Daniels Midland)"


@needs_db
def test_end_to_end_people_and_events(live):
    service, runs = live
    suffix = str(int(time.time() * 1000))
    people = service.validate_manual("person", [{
        "first_name": "Ana", "last_name": f"Ruiz {suffix}", "role": "Professor of Hydrology",
        "affiliation": "University of Arizona", "linkedin_url": f"https://www.linkedin.com/in/ana-{suffix}",
        "expertise": "groundwater", "sectors": "Water"}])
    assert people["counts"]["valid"] == 1, people["rows"]
    staged = service.confirm(people["preview_id"], uploaded_by="Test Uploader", attest_source=True, admission="review", import_name=f"People {suffix}",
                             accept_left_out=False)
    runs.append(staged["run_id"])
    events = service.validate_upload("event", "ev.csv", csv_bytes("event", [{
        "Event name": f"Water Summit {suffix}", "Event type": "Summit", "Start date": "2027-04-02",
        "End date": "2027-04-01", "Official event URL": "https://ws-test.org"}, {
        "Event name": f"Water Forum {suffix}", "Event type": "Forum", "Start date": "2027-05-02",
        "Official event URL": "https://wf-test.org"}]))
    assert [r["status"] for r in events["rows"]] == ["invalid", "new"]
    staged = service.confirm(events["preview_id"], uploaded_by="Test Uploader", attest_source=True, admission="review", import_name=f"Events {suffix}",
                             accept_left_out=True)
    runs.append(staged["run_id"])
    item = next(i for i in _history_with_review(service) if i["run_id"] == staged["run_id"])
    assert item["rows_invalid"] == 1 and item["staged"] == 1 and item["rows_total"] == 2


def test_json_preview_is_never_served():
    # Previews live under .datafeed/, which the static mount (frontend/) never serves.
    from src.datafeed import service as module

    assert "frontend" not in str(module.ROOT / ".datafeed")
    assert json.loads(json.dumps(contract.as_payload()))["template_version"]


# ------------------------------------------------------------------ Review labelling
def test_review_names_a_data_feed_record_honestly():
    from src.review.postgres_source import PostgresReviewSource
    from src.review.store import derive_review_reason

    assert derive_review_reason({"data_feed": {"import_name": "K"}, "score_band": "review",
                                 "source_table": "search_candidate"}) == "data_feed"
    assert derive_review_reason({"data_feed": {}, "top_matches": [{"entity_id": "a"}],
                                 "review_kind": "rubric_band"}) == "possible_duplicate"
    assert derive_review_reason({"source_table": "search_candidate",
                                 "score_band": "review"}) == "borderline_score"

    row = {"run_source": "ghus_data_feed", "run_id": "r1", "run_import_name": "Kansas",
           "run_file_name": None}
    payload = {"data_feed": {"method": "manual", "match": {"kind": "existing", "entity_id": "a",
                                                           "name": "ADM", "score": 1.0}}}
    record = {"agent_metadata": {"facts": [{"fact_key": "website", "read_from": "discovery_page",
                                            "source_origin": "newly_found"}]},
              "evidence": [{"url": "https://x.org"}], "source_run_id": "discovery:r1"}
    out = PostgresReviewSource._datafeed(row, payload, record)
    assert out["source_run_id"] == "datafeed:r1"
    assert out["source_description"] == "Data Feed import: Kansas · manual entry"
    assert out["agent_metadata"]["top_matches"][0]["name"] == "ADM"
    assert out["duplicate_state"] == "possible_duplicate"
    assert out["agent_metadata"]["facts"][0]["source_origin"] == "ghus_manual"
    # A discovery candidate is left exactly as it was.
    untouched = {"agent_metadata": {}, "source_run_id": "discovery:r2"}
    assert PostgresReviewSource._datafeed({"run_source": "open_web_search"}, {}, untouched) \
        is untouched


def test_derived_values_are_not_reported_missing():
    result = check("actor", ACTOR)                    # no Country typed; a US state implies it
    assert "Country" not in result["missing"]


def test_files_made_before_the_rename_still_read():
    """Old templates say Actor Category and Company / Corporate Actor, on a sheet named Actors."""
    from src.datafeed import contract
    from src.datafeed.reference import lookup, vocabularies

    assert contract.header_key("Actor Category *") == contract.header_key("Organization Category")
    assert contract.LEGACY_SHEET_NAMES["actor"] == "Actors"
    item = lookup(vocabularies()["actor_categories"], "Company / Corporate Actor")
    assert item["code"] == "company" and item["label"] == "Company / Corporate Organization"


def test_the_uploaded_file_is_kept_with_its_import(tmp_path):
    from src.datafeed.service import DataFeedService

    service = DataFeedService(bridge=object.__new__(__import__("src.datafeed.bridge", fromlist=["DataFeedBridge"]).DataFeedBridge),
                              connect=lambda: None, preview_dir=tmp_path / "previews")
    run = "11111111-2222-4333-8444-555555555555"
    (tmp_path / "previews").mkdir()
    service._upload_path("a" * 32).write_bytes(b"cells")
    assert service.original_file(run) is None
    service._keep_original({"preview_id": "a" * 32, "file": {"name": "../My file.xlsx"}}, run)
    kept = service.original_file(run)
    assert kept.read_bytes() == b"cells" and kept.name == f"{run}__My file.xlsx"
    assert not service._upload_path("a" * 32).exists()
    assert service.original_file("../etc") is None



def _offline_service(tmp_path):
    bridge = object.__new__(__import__("src.datafeed.bridge", fromlist=["DataFeedBridge"]).DataFeedBridge)
    (tmp_path / "previews").mkdir(exist_ok=True)
    service = DataFeedService(bridge=bridge, connect=lambda: None, preview_dir=tmp_path / "previews")
    service.connect = None  # the reference lists, without a database
    return service


def test_a_hand_typed_import_is_kept_as_the_filled_template(tmp_path):
    service = _offline_service(tmp_path)
    run = "11111111-2222-4333-8444-555555555555"
    preview = {"preview_id": "b" * 32, "record_type": "person", "method": "manual", "file": None,
               "rows": [{"row_number": 2, "values": {"First name": "Ana", "Last name": "Ruiz",
                                                     "Organization": "University of Arizona"}}]}
    service._keep_original(preview, run, "Arizona people")
    kept = service.original_file(run)
    assert kept.name == f"{run}__Arizona people.xlsx"
    parsed = parse.parse_upload(kept.name, kept.read_bytes(), "person")
    assert parse.check_headers(parsed, "person") == []
    values = {contract.header_key(k): v for k, v in parsed.rows[0]["values"].items() if v}
    assert values == {"first name": "Ana", "last name": "Ruiz", "organization": "University of Arizona"}


def test_the_example_import_file_reads_back_and_is_never_imported(tmp_path):
    data, name = _offline_service(tmp_path).example_file()
    assert name == "Example - Kansas water organizations.xlsx"
    parsed = parse.parse_upload(name, data, "actor")
    assert parse.check_headers(parsed, "actor") == [] and len(parsed.rows) == 5
    checker = validate.RowChecker("actor", VOCAB)
    results = [checker.check(r["row_number"], r["values"]) for r in parsed.rows]
    assert all(any("example row" in e for e in r["errors"]) for r in results)


def test_a_directory_import_is_stored_and_organizations_are_completed_first(service):
    """GHUS, 3 Nov 2026: Data Feed records are stored in the directory; nothing goes to Review."""
    preview = service.validate_upload("actor", "a.csv", csv_bytes("actor", [ACTOR]))
    with pytest.raises(DataFeedError, match="authorized GHUS staff"):
        service.confirm(preview["preview_id"], import_name="K", accept_left_out=False,
                        uploaded_by="Ana", attest_source=True)
    done = service.confirm(preview["preview_id"], import_name="K", accept_left_out=False,
                           uploaded_by="Ana", attest_source=True, attest_authorized=True)
    batch = service.bridge.staged[-1]
    assert batch["admission"] == "directory" and batch["attestation"]["authorized"] is True
    assert "stored in the Ecosystem Directory" in batch["attestation"]["text"]
    # Complete and Update (2 Dec 2026): stored, then each organization is read like an
    # update, within a capped spend ($1 per organization).
    assert done["enriching"] == {"started": True, "max_usd": 1.0}
    assert service.bridge.enriched == ("00000000-0000-0000-0000-00000000abcd", 1.0)
    people = service.validate_manual("person", [{"first_name": "Ana", "last_name": "Ruiz",
                                                 "affiliation": "University of Arizona",
                                                 "linkedin_url": "https://www.linkedin.com/in/ana-t"}])
    stored = service.confirm(people["preview_id"], import_name="P", accept_left_out=False,
                             uploaded_by="Ana", attest_source=True, attest_authorized=True)
    assert stored["stored"] == 1 and stored["enriching"] is None and stored["not_stored"] == []


def test_the_completion_ceiling_is_the_same_in_the_platform_and_the_backend():
    import ast
    from pathlib import Path

    from src.datafeed import service as module

    backend = (Path(__file__).resolve().parents[1] / "ghus-backend" / "agents" / "datafeed"
               / "stage_import.py").read_text(encoding="utf-8")
    values = {node.targets[0].id: ast.literal_eval(node.value)
              for node in ast.parse(backend).body
              if isinstance(node, ast.Assign) and len(node.targets) == 1
              and getattr(node.targets[0], "id", "") in ("COMPLETION_USD", "COMPLETION_MAX_USD")}
    assert values == {"COMPLETION_USD": module.COMPLETION_USD,
                      "COMPLETION_MAX_USD": module.COMPLETION_MAX_USD}
    assert module.enrichment_cap(10, "actor") == 10.0 and module.enrichment_cap(3, "person") == 1.8
    assert module.enrichment_cap(1000, "event") == 20.0


def test_ai_enrichment_runs_only_when_the_uploader_ticks_it(service):
    """GHUS, 5 Nov 2026: "Complete information with AI enrichment" is the uploader's choice."""
    preview = service.validate_upload("actor", "a.csv", csv_bytes("actor", [ACTOR]))
    service.bridge.enriched = None
    done = service.confirm(preview["preview_id"], import_name="K", accept_left_out=False,
                           uploaded_by="Ana", attest_source=True, attest_authorized=True,
                           ai_enrichment=False)
    assert service.bridge.staged[-1]["ai_enrichment"] is False
    assert done["enriching"] is None and service.bridge.enriched is None
    ticked = service.validate_upload("actor", "b.csv", csv_bytes("actor", [ACTOR]))
    done = service.confirm(ticked["preview_id"], import_name="K2", accept_left_out=False,
                           uploaded_by="Ana", attest_source=True, attest_authorized=True,
                           ai_enrichment=True)
    assert service.bridge.staged[-1]["ai_enrichment"] is True
    assert done["enriching"]["started"] is True


def _history_with_review(service):
    """Import History as it was before 3 Nov 2026, Review imports included."""
    from src.datafeed import service as module

    kept = module.HISTORY_ADMISSIONS
    module.HISTORY_ADMISSIONS = ("directory", "review", "verified")
    try:
        return service.history()
    finally:
        module.HISTORY_ADMISSIONS = kept


def test_import_history_lists_only_imports_stored_in_the_directory():
    from datetime import datetime

    from src.datafeed import service as module

    def row(run, admission):
        return (run, "actor", datetime(2026, 11, 4), {"import_name": run, "admission": admission,
                                                      "method": "upload"},
                {}, 0, 0, 0, 0, 0, False)

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params):
            class R:
                def fetchall(_):
                    return [row("old-review", "review"), row("old-verified", "verified"),
                            row("new-directory", "directory"), row("no-admission", None)]
            return R()

    service = module.DataFeedService(bridge=None, connect=lambda: Conn())
    assert [i["run_id"] for i in service.history()] == ["new-directory"]


def test_cards_saved_from_explore_and_map_are_not_listed_as_imports():
    """GHUS, 23 Nov 2026: a map save goes straight to the Directory; it is not an import."""
    from datetime import datetime

    from src.datafeed import service as module

    def row(run, meta):
        return (run, "event", datetime(2026, 11, 23), {"admission": "directory", **meta},
                {}, 0, 0, 0, 0, 0, False)

    class Conn:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def execute(self, sql, params):
            class R:
                def fetchall(_):
                    return [row("spreadsheet", {"import_name": "Spring list", "method": "upload"}),
                            row("typed", {"import_name": "Manual entry 11/23/2026", "method": "manual"}),
                            row("map-save", {"import_name": "Explore and Map: African Diaspora events",
                                             "method": "map"}),
                            row("older-map-save", {"import_name": "Explore and Map: Water labs",
                                                   "method": "manual"}),
                            row("not-from-the-page", {"import_name": "Sent some other way"})]
            return R()

    service = module.DataFeedService(bridge=None, connect=lambda: Conn())
    # Only what was done on the Data Feed page: an uploaded sheet, or records typed in.
    assert [i["run_id"] for i in service.history()] == ["spreadsheet", "typed"]
    from src.map_agent.save import import_name
    assert import_name("Anything").startswith(module.MAP_IMPORT_PREFIX)      # the two stay in step


def test_import_history_shows_when_the_database_cannot_be_reached(monkeypatch, tmp_path):
    """5 Nov 2026: a connection timeout made the tab an error page; it now shows the
    last list read (or none, so the page shows its example import) and says so."""
    from fastapi.testclient import TestClient

    from backend import datafeed_routes
    from backend.app import app

    class Service:
        fail = False

        def history(self):
            if self.fail:
                raise TimeoutError("connection timeout expired")
            return [{"run_id": "r1", "import_name": "Spring list"}]

    service = Service()
    monkeypatch.setattr(datafeed_routes, "datafeed_service", lambda: service)
    monkeypatch.setattr(datafeed_routes, "_last_history", None)
    client = TestClient(app)
    service.fail = True
    assert client.get("/api/datafeed/history").json() == {"imports": [], "unavailable": True}
    service.fail = False
    assert client.get("/api/datafeed/history").json() == {
        "imports": [{"run_id": "r1", "import_name": "Spring list"}]}
    service.fail = True
    assert client.get("/api/datafeed/history").json() == {
        "imports": [{"run_id": "r1", "import_name": "Spring list"}], "unavailable": True}


def test_the_templates_carry_the_directory_columns_and_ghus_notes():
    """GHUS feedback, 11 Nov 2026: each Data Feed sheet has the columns the
    Ecosystem Directory shows, and GHUS Notes has a column to go into."""
    from src.datafeed import contract

    keys = {t: {f.key for f in contract.fields(t)} for t in contract.RECORD_TYPES}
    for record_type in contract.RECORD_TYPES:
        assert "ghus_notes" in keys[record_type]
    assert {"primary_technical_focus", "technical_approach", "current_activities",
            "funding_summary"} <= keys["actor"]
    assert {"access_type", "sponsoring_orgs"} <= keys["event"]
    # 29 Nov 2026: no column without a place in the database and on the platform.
    assert not {"technology_ip_notes", "key_constraints", "primary_lifecycle_role"} & keys["actor"]
    assert not {"orcid", "department"} & keys["person"]
    # A file from the 2 Nov template still reads.
    assert "2026-11-02.1" in contract.ACCEPTED_TEMPLATE_VERSIONS


def test_an_event_without_an_exact_date_is_not_refused():
    """12 Nov 2026: Beyond Africa (Explore and Map found only '2026') was never
    saved, because an event's start date was required. A date not known yet is
    Not Found on the record, not a reason to refuse it."""
    from src.datafeed import contract

    start = next(f for f in contract.fields("event") if f.key == "start_date")
    assert start.required is False
    from src.map_agent.save import _us_day
    assert _us_day("2026") == ""   # a year alone is never turned into a day



# ------------------------------------------------ links in the sheets (13 Nov 2026)

def test_a_web_address_without_https_is_accepted():
    for typed in ("beyondafrica.org", "www.afrotech.com", "afrotech.com/2026/agenda"):
        result = check("actor", {**ACTOR, "Website": typed})
        assert not any("Website" in e for e in result["errors"]), typed
        assert result["payload"]["website"] == "https://" + typed


def test_a_link_inserted_on_a_cell_is_read_as_its_address():
    """Excel's Insert Link: the cell shows words, the link opens the page."""
    wb = load_workbook(io.BytesIO(filled_xlsx("actor", [{**ACTOR, "Website": "Their website",
                                                         "GHUS Notes": "Met at the summit"}])))
    ws = wb[contract.SHEET_NAMES["actor"]]
    columns = {contract.header_key(c.value): c.column for c in ws[1]}
    ws.cell(row=2, column=columns[contract.header_key("Website")]).hyperlink = "https://prairiewaterlab-test.org"
    ws.cell(row=2, column=columns[contract.header_key("GHUS Notes")]).hyperlink = "https://example.org/report"
    out = io.BytesIO(); wb.save(out)
    parsed = parse.parse_upload("a.xlsx", out.getvalue(), "actor")
    row = parsed.rows[0]
    result = validate.RowChecker("actor", VOCAB).check(row["row_number"], row["values"])
    assert result["payload"]["website"] == "https://prairiewaterlab-test.org"
    assert result["payload"]["ghus_notes"] == "Met at the summit (https://example.org/report)"
    assert not any("formula" in e for e in result["errors"])


def test_a_hyperlink_formula_is_read_never_run():
    assert parse.hyperlink_formula('=HYPERLINK("https://afrotech.com","AfroTech")') ==         ("https://afrotech.com", "AfroTech")
    assert parse.hyperlink_formula('=HYPERLINK(A1,"x")') is None           # not a plain address
    assert parse.hyperlink_formula('=HYPERLINK("javascript:alert(1)")') is None
    result = check("actor", {**ACTOR, "Website": '=HYPERLINK("https://prairiewaterlab-test.org","Site")'})
    assert result["payload"]["website"] == "https://prairiewaterlab-test.org"
    assert not any("formula" in e for e in result["errors"])
    still = check("actor", {**ACTOR, "Description": "=SUM(A1:A3)"})
    assert any("starts like a formula" in e for e in still["errors"])


def test_the_directory_columns_and_ghus_notes_reach_the_record():
    """13 Nov 2026: the columns added on 12 Nov were in the sheets but never saved."""
    actor = check("actor", {**ACTOR, "GHUS Notes": "Met at the summit", "Funding": "NSF grant",
                            "Technical Focus": "Soil sensors"})
    assert {k: actor["payload"].get(k) for k in
            ("ghus_notes", "funding_summary", "primary_technical_focus")} == \
        {"ghus_notes": "Met at the summit", "funding_summary": "NSF grant",
         "primary_technical_focus": "Soil sensors"}
    event = check("event", {"Event name": "X Summit", "Official event URL": "https://x-summit.org",
                            "Organizer": "X Org", "Access": "Free", "Sponsors": "A; B", "GHUS Notes": "n"})
    assert (event["payload"]["access_type"], event["payload"]["sponsoring_orgs"],
            event["payload"]["organizer"], event["payload"]["ghus_notes"]) == ("Free", "A; B", "X Org", "n")
    person = check("person", {"First name": "Ana", "Last name": "Ruiz", "Professional title": "Professor",
                              "Organization": "University of Arizona",
                              "Public LinkedIn URL": "https://www.linkedin.com/in/ana", "GHUS Notes": "n"})
    assert ("orcid" not in person["payload"], person["payload"]["ghus_notes"]) == (True, "n")


# ------------------------- organizations not in the Directory yet (13 Nov 2026)

def test_missing_organizations_are_kept_with_the_import_for_the_team(tmp_path):
    from src.datafeed.service import DataFeedService

    service = DataFeedService(preview_dir=tmp_path / "previews")
    service.originals_dir = tmp_path / "originals"
    run = "11111111-2222-4333-8444-555555555555"
    service._keep_missing_organizations(run, ["University Mohammed 6 Polytechnic GHUS"])
    assert service.missing_organizations(run) == ["University Mohammed 6 Polytechnic GHUS"]
    assert service.missing_organizations("22222222-2222-4333-8444-555555555555") == []
    service._keep_missing_organizations("not-a-run", ["X"])      # never a bad file name
    assert not (tmp_path / "originals" / "not-a-run.organizations-missing.json").exists()


@needs_db
def test_a_withdrawn_import_leaves_review_and_history_and_the_same_file_can_be_sent_again(live):
    """GHUS, 13 Nov 2026: 'UM6P GHUS Team Information' was taken back to be imported
    again, so the team could see it stored straight in the Directory."""
    import subprocess
    import sys

    service, runs = live
    suffix = str(int(time.time() * 1000))
    data = filled_xlsx("person", [{
        "First name": "Salma", "Last name": f"Withdraw {suffix}", "Organization": "University of Arizona",
        "Public LinkedIn URL": f"https://www.linkedin.com/in/salma-{suffix}"}])
    first = service.validate_upload("person", f"team-{suffix}.xlsx", data)
    assert first["counts"]["valid"] == 1, first["rows"]
    staged = service.confirm(first["preview_id"], uploaded_by="Test Uploader", attest_source=True,
                             admission="review", import_name=f"Team {suffix}", accept_left_out=False)
    runs.append(staged["run_id"])
    assert staged["run_id"] in {i["run_id"] for i in _history_with_review(service)}
    assert service.validate_upload("person", f"team-{suffix}.xlsx", data)["already_imported_run_id"]

    env = {**os.environ, "DATABASE_URL": URL, "DATAFEED_WRITES_ENABLED": "true"}
    command = [sys.executable, "-m", "agents.datafeed.stage_import", "--withdraw",
               staged["run_id"], "--by", "Test Uploader"]
    check = subprocess.run(command, cwd=BACKEND, env=env, capture_output=True, text=True)
    assert json.loads(check.stdout.splitlines()[-1])["waiting"] == 1, check.stderr[-800:]
    done = subprocess.run([*command, "--live"], cwd=BACKEND, env=env, capture_output=True, text=True)
    outcome = json.loads(done.stdout.splitlines()[-1])
    assert (outcome["withdrawn"], outcome["is_withdrawn"]) == (1, True), done.stderr[-800:]

    assert staged["run_id"] not in {i["run_id"] for i in _history_with_review(service)}
    again = service.validate_upload("person", f"team-{suffix}.xlsx", data)
    assert not again["already_imported_run_id"] and again["can_confirm"], again
    assert [r["status"] for r in again["rows"]] == ["new"]


def test_withdrawing_an_import_takes_its_records_off_the_review_page(monkeypatch, tmp_path):
    """GHUS, 13 Nov 2026: 'Withdraw this import' in Import History. The backend
    rejects its waiting records; the Review page's own copy drops them at once,
    and the person signed in is the one named as withdrawing it."""
    from fastapi.testclient import TestClient

    import backend.app as app_module
    from backend import datafeed_routes
    from src.identity import acting_as, done
    from src.review.store import ReviewStore

    run = "5b0c2f9e-7c1a-4d2b-9e3f-2a1b0c9d8e7f"
    store = ReviewStore(tmp_path / "review.sqlite3")
    with store.connect() as db:
        for index, (source_run, status) in enumerate((
                (f"datafeed:{run}", "pending_review"), (f"datafeed:{run}", "pending_review"),
                (f"datafeed:{run}", "approved"), ("datafeed:other", "pending_review"))):
            db.execute(
                "INSERT INTO review_candidate (candidate_id,source_run_id,source_index,"
                "source_description,entity_type,display_name,original_payload,reviewed_payload,"
                "evidence,agent_metadata,duplicate_state,status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (f"c{index}", source_run, str(index), "Data Feed import: UM6P · team.xlsx",
                 "person", f"Person {index}", "{}", "{}", "[]", "{}", "new", status, 1.0))
    asked = []

    class Service:
        def withdraw(self, run_id, *, by):
            asked.append((run_id, by))
            return {"run_id": run_id, "withdrawn": 2, "is_withdrawn": True}

    monkeypatch.setattr(datafeed_routes, "datafeed_service", lambda: Service())
    monkeypatch.setattr(app_module, "review_store", lambda: store)
    token = acting_as("Zahra")
    try:
        answer = TestClient(app_module.app).post(f"/api/datafeed/imports/{run}/withdraw").json()
    finally:
        done(token)
    assert answer["left_review"] == 2
    with store.connect() as db:
        left = {r[0]: (r[1], r[2]) for r in db.execute(
            "SELECT candidate_id, status, folded_into FROM review_candidate")}
    assert left == {"c0": ("pending_review", "withdrawn_import"),
                    "c1": ("pending_review", "withdrawn_import"),
                    "c2": ("approved", None), "c3": ("pending_review", None)}
    assert asked and asked[0][0] == run


def test_only_an_import_with_nothing_stored_can_be_withdrawn(tmp_path):
    from src.datafeed.service import DataFeedService

    service = DataFeedService(bridge=FakeBridge(), connect=None, preview_dir=tmp_path)
    with pytest.raises(DataFeedError, match="Unknown import"):
        service.withdraw("not-a-run", by="Zahra")
    with pytest.raises(DataFeedError, match="Sign in"):
        service.withdraw("5b0c2f9e-7c1a-4d2b-9e3f-2a1b0c9d8e7f", by="")


def test_an_uploaded_file_is_kept_even_when_sending_it_fails(tmp_path):
    """GHUS, 13 Nov 2026: 'UM6P GHUS Team Information' offered no Excel to download.
    Its sending failed part-way, and the file was kept only after a full success.
    It is now kept before sending, under its fingerprint, and found from the import."""
    service = _offline_service(tmp_path)
    sha = "ab" * 32
    run = "11111111-2222-4333-8444-555555555555"
    preview = {"preview_id": "c" * 32, "file": {"name": "GHUS_People_Template (2).xlsx", "sha256": sha}}
    service._upload_path("c" * 32).write_bytes(b"cells")
    service._keep_upload(preview)                       # before the records are sent
    assert service.original_file(run) is None           # no database to say which file
    kept = service.original_file(run, sha)              # Import History knows the fingerprint
    assert kept.read_bytes() == b"cells"
    assert kept.name.split("__", 1)[1] == "GHUS_People_Template _2_.xlsx"   # safe characters only
    service._keep_upload(preview)                       # kept once
    assert len(list(service.originals_dir.glob(f"sha-{sha}__*"))) == 1
    assert service.original_file(run, "not-a-fingerprint") is None



# ------------------------- the sheets use the platform's names (29 Nov 2026)

def test_the_sheets_use_the_platforms_names_and_older_files_still_read():
    actor = [f.header for f in contract.fields("actor")]
    for name in ("Name", "Other Names", "Category", "Category Type", "Classification Note",
                 "Other Sectors", "Parent Organization", "Link Type", "Technical Focus",
                 "Current Activities", "International / Africa / Morocco Connection",
                 "Association: Member Types"):
        assert name in actor, name
    assert [f.header for f in contract.fields("person")][:8] == [
        "First Name", "Last Name", "Title", "Organization", "Public Profile", "LinkedIn", "Email",
        "Bio"]
    event = [f.header for f in contract.fields("event")]
    assert {"Name", "Event Type", "Start Date", "Topic", "Website", "Scale"} <= set(event)
    assert not any("," in f.header for t in contract.RECORD_TYPES for f in contract.fields(t))
    # A file from the 12 Nov template: old headers read as today's, retired columns ignored.
    for record_type, old, new in (("actor", "Official name", "Name"), ("actor", "Organization Category", "Category"),
                                  ("person", "Public LinkedIn URL", "LinkedIn"),
                                  ("event", "Official event URL", "Website"), ("event", "Themes", "Topic")):
        assert contract.header_key(old, record_type) == contract.header_key(new)
    assert contract.is_retired("ORCID", "person") and contract.is_retired("Key constraints", "actor")
    assert "2026-11-12.1" in contract.ACCEPTED_TEMPLATE_VERSIONS


def test_an_old_template_with_retired_columns_is_accepted_with_a_note():
    headers = ["First name *", "Last name *", "Professional title", "Organization *", "Department",
               "Official biography URL", "Public LinkedIn URL", "Short professional bio", "ORCID",
               "GHUS Notes", "Expertise", "City", "State", "Country", "Sector", "Source URL"]
    row = ["Ana", "Ruiz", "Professor", "University of Arizona", "Hydrology", "", 
           "https://www.linkedin.com/in/ana-test", "", "0000-0002-1825-0097", "", "", "", "", "USA", "Water", ""]
    data = ("\ufeff" + ",".join(headers) + "\r\n" + ",".join(row) + "\r\n").encode("utf-8")
    parsed = parse.parse_upload("old.csv", data, "person")
    assert parse.check_headers(parsed, "person") == []
    assert any("ORCID" in n and "ignored" in n for n in parsed.notes)
    result = validate.RowChecker("person", VOCAB).check(2, parsed.rows[0]["values"])
    assert result["errors"] == [] and "orcid" not in result["payload"]


# ------------------------- each template matches its table (1 Dec 2026)

# The tables' own columns on Supabase after migration 860 (read on 1 Dec 2026).
TABLE_COLUMNS = {
    "actor": {"name", "alt_names", "website", "actor_category", "category_type", "category_note",
              "description", "city", "state_code", "region_code", "country", "ghus_notes",
              "primary_technical_focus", "technical_approach", "current_activities",
              "funding_summary", "published_stage_or_trl"},
    "person": {"full_name", "title", "email", "bio", "linkedin_url", "ghus_notes",
               "research_area", "public_profile_url"},
    "event": {"name", "event_type", "website", "recurring_pattern", "sponsoring_orgs",
              "description", "thematic_focus", "expected_attendance", "access_type",
              "start_date", "end_date", "ghus_notes", "venue", "city", "state_code", "country",
              "event_format", "registration_url", "organizer"},
}


def test_every_column_a_template_names_is_a_column_of_its_table():
    for record_type, table in (("actor", "actor"), ("person", "person"), ("event", "event")):
        for field in contract.fields(record_type):
            if field.target.startswith(table + "."):
                column = field.target.split(".", 1)[1].split()[0].split(";")[0]
                assert column in TABLE_COLUMNS[record_type], (record_type, field.header, column)
    # Every person and event column a person can fill has its template column.
    named = {r: {f.target.split(".", 1)[1].split()[0] for f in contract.fields(r)
                 if f.target.startswith(r + ".")} for r in ("person", "event")}
    assert TABLE_COLUMNS["event"] - named["event"] == set()
    assert TABLE_COLUMNS["person"] - named["person"] == set()


def test_a_startups_stage_or_trl_is_the_tables_column():
    headers = [f.header for f in contract.fields("actor")]
    assert "Startup: Stage or TRL" in headers and "Startup: Development Stage" not in headers
    assert headers.index("Startup: Stage or TRL") == headers.index(
        "Startup: Founding Year and Location") + 1
    # A 29 Nov file's header still reads.
    assert contract.header_key("Startup: Development Stage", "actor") == contract.header_key(
        "Startup: Stage or TRL")
    startup = {**ACTOR, "Organization Category": "Startup / Emerging Technology Company",
               "Category Type": "University Spinout", "Startup: Stage or TRL": "TRL 6"}
    result = check("actor", startup)
    assert result["errors"] == []
    assert result["payload"]["development_stage"] == "TRL 6"
    assert result["payload"]["light_pull_values"]["published_stage_or_trl"] == {
        "stage": "TRL 6", "evidence": "TRL 6"}
    assert "published_stage_or_trl" not in (check("actor", ACTOR)["payload"].get(
        "light_pull_values") or {})


PERSON = {"First Name": "Ana", "Last Name": "Ruiz", "Organization": "University of Arizona",
          "LinkedIn": "https://www.linkedin.com/in/ana-test"}


def test_people_have_email_and_no_sector():
    headers = [f.header for f in contract.fields("person")]
    assert "Email" in headers and "Sector" not in headers
    ok = check("person", {**PERSON, "Email": "a.ruiz@arizona.edu"})
    assert ok["errors"] == [] and ok["payload"]["email"] == "a.ruiz@arizona.edu"
    assert "sector_codes" not in ok["payload"]
    assert any("not an email address" in e
               for e in check("person", {**PERSON, "Email": "ana at arizona"})["errors"])
    assert contract.is_retired("Sector", "person") and not contract.is_retired("Sector", "event")
    assert "2026-11-29.1" in contract.ACCEPTED_TEMPLATE_VERSIONS
