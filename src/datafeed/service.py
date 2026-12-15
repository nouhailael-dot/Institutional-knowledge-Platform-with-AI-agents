"""Data Feed: check -> preview -> explicit confirmation -> staged for Review.

A preview holds the values read from a file (or typed in the form), every
row's problems, and what each record may already be on the map. It is kept
server-side under ``.datafeed/previews`` (never in a served or versioned
directory) for at most PREVIEW_TTL, and deleted once its records are staged.
The uploaded file itself is never kept: only its name, size and SHA-256.

Nothing is staged until a person confirms a preview; rows with errors are never
staged and the confirmation says how many are left out.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.datafeed import contract, matching, parse, reference, templates, validate
from src.datafeed.bridge import DataFeedBridge, DataFeedBridgeError

ROOT = Path(__file__).resolve().parents[2]
PREVIEW_TTL = 24 * 3600
BATCH_CONTRACT = "ghus-datafeed-batch/1"
_PREVIEW_ID = re.compile(r"^[0-9a-f]{32}$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
MAX_MANUAL_ROWS = 50
# What the uploader confirms, recorded word for word with the import.
ATTESTATIONS = {
    "source": "I confirm these records come from a GHUS source (a GHUS file, a Compass "
              "import or a Notion CRM export copied into the GHUS template).",
    "verified": "I confirm these records come from a GHUS source, that I am authorized GHUS "
                "staff, and that I verify the organizations in this import.",
    # Explore and Map's Verify (28 Oct 2026): web results a reviewer checked.
    "map": "I confirm that I am authorized GHUS staff, that I checked these records' sources, "
           "and that I verify the organizations among them.",
    # Stored in the directory (GHUS decision, 3 Nov 2026).
    "directory": "I confirm these records come from a GHUS source, that I am authorized GHUS "
                 "staff, and that they may be stored in the Ecosystem Directory.",
}


# Complete and Update's ceiling per record (GHUS, 2 Dec 2026): an organization is read
# like an update (own site, public registers, searches); an event or a person reads
# its own pages and, when they are silent, one search.
# Set by GHUS on 3 Dec 2026: $1 per organization, $0.60 per event or person; the same
# figures as the backend's stage_import.COMPLETION_USD (tests/test_datafeed.py checks).
COMPLETION_USD = {"actor": 1.00, "event": 0.60, "person": 0.60}
COMPLETION_MAX_USD = 20.0  # GHUS, 3 Dec 2026


def enrichment_cap(count: int, record_type: str = "actor") -> float:
    """Complete and Update's ceiling for an import: at least $0.50, at most $20."""
    return round(min(COMPLETION_MAX_USD,
                     max(0.5, count * COMPLETION_USD.get(record_type, 0.60))), 2)
# The Excel file behind Import history's example card (page: EXAMPLE_IMPORT).
# Every name starts with "Example", so the file is refused if it is uploaded.
EXAMPLE_IMPORT_NAME = "Kansas water organizations"
EXAMPLE_IMPORT_ROWS = [
    {"Name": "Example Water Lab", "Category": "Research Center / Institute / Laboratory",
     "Description": "An example research lab on water quality.", "Sector": "Water", "State": "Kansas",
     "Website": "https://example.org/water-lab"},
    {"Name": "Example Irrigation Co.", "Category": "Company / Corporate Organization",
     "Description": "An example company selling irrigation equipment.", "Sector": "Agriculture",
     "State": "Kansas", "Website": "https://example.org/irrigation"},
    {"Name": "Example Aquifer Center", "Category": "Research Center / Institute / Laboratory",
     "Description": "An example centre studying the High Plains aquifer.", "Sector": "Water",
     "State": "Kansas", "Source URL": "https://example.org/aquifer"},
    {"Name": "Example Rural Water District", "Category": "Government Agency / Public Authority",
     "Description": "An example public water district.", "Sector": "Water", "State": "Kansas",
     "Website": "https://example.org/rural-water"},
    {"Name": "Example Water Coalition", "Category": "Association / Consortium / Network",
     "Description": "An example row left out: it has no Sector.", "State": "Kansas",
     "Website": "https://example.org/coalition"},
]
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
# What a record is, in the words the page uses.
STATUS_LABELS = {
    "invalid": "Needs correction", "new": "New record", "existing": "Matches an existing record",
    "possible": "Possible duplicate", "waiting": "Already waiting in Review",
    "deleted": "Matches a deleted record",
    # The same record as an earlier row of the file: merged into it (8 Dec 2026).
    "merged": "Merged into another row",
}


def _us_date(iso: str | None) -> str:
    try:
        y, m, d = str(iso)[:10].split("-")
        return f"{m}/{d}/{y}"
    except ValueError:
        return str(iso or "")


def pending_deletion_note(match: dict[str, Any]) -> str:
    """What a reviewer reads when a record matches one waiting for deletion (24 Nov 2026)."""
    gone = (match or {}).get("pending_deletion") or {}
    who = gone.get("deleted_by") or "someone"
    return (f"Matches '{match.get('name')}', which {who} deleted on {_us_date(gone.get('deleted_at'))}; "
            f"it waits in Pending Deletion until {_us_date(gone.get('purge_after'))}. {who} can restore "
            "it from Pending Deletion (on the Dashboard) so this record updates it. Until then this "
            "record is not stored.")


# The block Explore and Map adds to a record: card fields with no template column.
MAP_FACTS = "map_facts"
# Explore and Map: each primary sector of an organization merged from cards found under
# different sectors (8 Dec 2026), as sector names.
MAP_PRIMARY_SECTORS = "map_primary_sectors"


class DataFeedError(ValueError):
    """A request the Data Feed cannot carry out; the message is for the person."""


def readonly_connector(url: str | None = None) -> Callable[[], Any] | None:
    raw = url or os.environ.get("DATAFEED_DATABASE_URL") or ""
    if not raw:
        return None
    conninfo = raw.replace("postgresql+psycopg://", "postgresql://", 1)

    def connect():
        from src.db import apply_session_settings, connect_resilient

        conn = connect_resilient(conninfo, options="-c default_transaction_read_only=on",
                                 connect_timeout=15)
        apply_session_settings(conn)          # the new tables when DATABASE_SCHEMA is set
        conn.read_only = True
        return conn
    return connect


def _merged_primaries(payload: dict[str, Any], names: list[str], vocab) -> None:
    """A map card merged from copies found under different sectors: each copy's
    primary sector stays primary (8 Dec 2026), when every one is a GHUS sector of the
    record and the one saved as its sector is among them."""
    found = [reference.lookup(vocab.get("sectors") or [], name) for name in names]
    codes = list(dict.fromkeys(item["code"] for item in found if item))
    if (len(codes) > 1 and all(found) and payload.get("primary_sector") in codes
            and set(codes) <= set(payload.get("sector_codes") or [])):
        payload["primary_sector_codes"] = codes


class DataFeedService:
    def __init__(self, *, bridge: DataFeedBridge | None = None,
                 connect: Callable[[], Any] | None = None,
                 preview_dir: Path | None = None):
        self.bridge = bridge or DataFeedBridge()
        self.connect = connect if connect is not None else readonly_connector(
            self.bridge.database_url)
        self.preview_dir = preview_dir or ROOT / ".datafeed" / "previews"
        self.runs_dir = self.preview_dir.parent / "completion"
        # The files people uploaded, kept for Import history.
        self.originals_dir = Path(os.environ.get("GHUS_DATAFEED_ORIGINALS")
                                  or self.preview_dir.parent / "originals")

    # ------------------------------------------------------------------ catalog
    def vocabularies(self) -> dict[str, Any]:
        return reference.vocabularies(self.connect)

    def catalog(self) -> dict[str, Any]:
        return {**contract.as_payload(), "vocabularies": self.vocabularies(),
                "staging_configured": self.bridge.configured,
                "matching_available": self.connect is not None,
                "limits": {"max_bytes": parse.MAX_BYTES, "max_rows": parse.MAX_ROWS,
                           "max_manual_rows": MAX_MANUAL_ROWS},
                "status_labels": STATUS_LABELS}

    def template(self, record_type: str, extension: str) -> tuple[bytes, str, str]:
        if record_type not in contract.RECORD_TYPES:
            raise DataFeedError("Unknown record type.")
        if extension == "xlsx":
            return (templates.build_xlsx(record_type, self.vocabularies()),
                    templates.file_name(record_type, "xlsx"), XLSX)
        if extension == "csv":
            return (templates.build_csv(record_type), templates.file_name(record_type, "csv"),
                    "text/csv; charset=utf-8")
        raise DataFeedError("Templates are .xlsx or .csv.")

    def example_file(self) -> tuple[bytes, str]:
        """The Excel file of Import history's example import (never real data)."""
        return (templates.build_filled_xlsx("actor", self.vocabularies(), EXAMPLE_IMPORT_ROWS),
                f"Example - {EXAMPLE_IMPORT_NAME}.xlsx")

    # ------------------------------------------------------------------ check
    def validate_upload(self, record_type: str, file_name: str, data: bytes) -> dict[str, Any]:
        self._type(record_type)
        try:
            parsed = parse.parse_upload(file_name, data, record_type)
        except parse.UploadRefused as exc:
            raise DataFeedError(str(exc)) from exc
        header_problems = parse.check_headers(parsed, record_type)
        file_info = {"name": parsed.file_name, "size": parsed.size, "sha256": parsed.sha256,
                     "extension": parsed.extension}
        if header_problems:
            return self._save(record_type, "upload", [], file_info=file_info,
                              header_problems=header_problems, notes=parsed.notes)
        if not parsed.rows:
            raise DataFeedError("The file has no records below the header row.")
        result = self._preview(record_type, "upload",
                               [(r["row_number"], r["values"]) for r in parsed.rows],
                               file_info=file_info, notes=parsed.notes)
        self._upload_path(result["preview_id"]).write_bytes(data)
        return result

    def validate_manual(self, record_type: str, records: list[dict[str, Any]],
                        method: str = "manual") -> dict[str, Any]:
        """Check records typed by hand, or ("map") results verified in Explore and Map."""
        self._type(record_type)
        if not records:
            raise DataFeedError("Add at least one record.")
        if len(records) > MAX_MANUAL_ROWS:
            raise DataFeedError(f"At most {MAX_MANUAL_ROWS} records at a time by hand; "
                                "use a spreadsheet for more.")
        by_key = {f.key: f for f in contract.fields(record_type)}
        rows, extras, primaries = [], {}, {}
        for index, record in enumerate(records, 1):
            record = dict(record)
            # Explore and Map only: the card fields the template has no column for,
            # stored as sourced facts at admission (4 Nov 2026).
            facts = record.pop(MAP_FACTS, None) if method == "map" else None
            if isinstance(facts, dict) and facts:
                extras[index] = facts
            named = record.pop(MAP_PRIMARY_SECTORS, None) if method == "map" else None
            if isinstance(named, list) and named:
                primaries[index] = [str(n) for n in named]
            unknown = sorted(set(record) - set(by_key))
            if unknown:
                raise DataFeedError("Unknown fields: " + ", ".join(unknown))
            values = {by_key[k].header: str(v if v is not None else "") for k, v in record.items()}
            rows.append((index, values))
        return self._preview(record_type, method, rows, extras=extras, primaries=primaries)

    def _preview(self, record_type, method, rows, *, file_info=None, notes=None, extras=None,
                 primaries=None):
        vocab = self.vocabularies()
        checker = validate.RowChecker(record_type, vocab)
        results = [checker.check(number, values) for number, values in rows]
        for result in results:
            if (extras or {}).get(result["row_number"]) and isinstance(result.get("payload"), dict):
                result["payload"][MAP_FACTS] = extras[result["row_number"]]
            if (primaries or {}).get(result["row_number"]) and isinstance(result.get("payload"), dict):
                _merged_primaries(result["payload"], primaries[result["row_number"]], vocab)
        matcher_notes: list[str] = list(notes or [])
        # Rows of the file that are one record become one first, so the Directory is
        # checked once, with everything the copies said (the one duplicate rule).
        validate.file_duplicates(record_type, results)
        self._match(record_type, results, matcher_notes)
        backend = self._backend_check(record_type, method, results, file_info)
        if backend.get("message"):
            matcher_notes.append(backend["message"])
        return self._save(record_type, method, results, file_info=file_info,
                          notes=matcher_notes, backend=backend)

    def _match(self, record_type, results, notes) -> None:
        if self.connect is None:
            notes.append("Existing records could not be checked: no database is configured. "
                         "Review will check identity.")
            return
        try:
            with self.connect() as conn:
                matcher = matching.Matcher(conn)
                for result in results:
                    if result["errors"] or result.get("merged_into"):
                        continue
                    payload = result["payload"]
                    if record_type == "actor" and payload.get("parent_name"):
                        parent = matcher.parent(payload["parent_name"])
                        if parent.get("error"):
                            result["errors"].append(f"Row {result['row_number']}: "
                                                    f"{parent['error']}")
                            continue
                        payload["parent_connection"] = {
                            "relationship_type": payload.get("parent_relationship"),
                            "actor_id": parent["actor_id"], "confidence": "high"}
                        payload["parent_name"] = parent["name"]
                    if record_type == "person" and payload.get("affiliation"):
                        org = matcher.parent(payload["affiliation"])
                        if org.get("actor_id"):
                            payload["affiliation_actor_id"] = org["actor_id"]
                        else:
                            result["warnings"].append(
                                f"Row {result['row_number']}: the organization is not on the map "
                                "as written. A person is added only once their organization is "
                                "(add it with the Organizations feed, or Discovery), so Review will hold "
                                "this record until then.")
                    result["match"] = matcher.flag(record_type, getattr(matcher, record_type)(payload))
        except Exception as exc:  # noqa: BLE001 - say so; never guess a match
            notes.append("Existing records could not be checked just now "
                         f"({type(exc).__name__}). Review will check identity.")

    def _batch(self, record_type, method, results, file_info, *, import_name,
               uploaded_by=None, rows_invalid=0, admission="review",
               attestation=None) -> dict[str, Any]:
        return {
            "contract": BATCH_CONTRACT, "template_version": contract.TEMPLATE_VERSION,
            "record_type": record_type, "method": method, "import_name": import_name,
            "file_name": (file_info or {}).get("name"),
            "file_sha256": (file_info or {}).get("sha256"), "uploaded_by": uploaded_by,
            "admission": admission, "attestation": attestation or {},
            "submitted_at": datetime.now(UTC).isoformat(),
            "rows_total": len(results), "rows_invalid": rows_invalid,
            "rows": [{"row_number": r["row_number"], "payload": r["payload"],
                      "original": r["values"], "match": r.get("match") or {"kind": "new"},
                      "warnings": r["warnings"]} for r in results],
        }

    def _backend_check(self, record_type, method, results, file_info) -> dict[str, Any]:
        valid = [r for r in results if not r["errors"] and not r.get("merged_into")]
        if not valid:
            return {"checked": False}
        if not self.bridge.configured:
            return {"checked": False, "message": "The backend's own checks run when the "
                    "records are confirmed: staging is not configured here."}
        try:
            answer = self.bridge.check(self._batch(record_type, method, valid, file_info,
                                                   import_name="Preview"))
        except DataFeedBridgeError as exc:
            return {"checked": False, "message": f"The backend could not check the records: {exc}"}
        by_row = {r["row_number"]: r for r in answer.get("rows") or []}
        for result in valid:
            checked = by_row.get(result["row_number"]) or {}
            prefix = f"Row {result['row_number']}: "
            result["errors"] += [prefix + e for e in checked.get("errors") or []
                                 if not e.startswith("Same record as row")]
            result["warnings"] += [prefix + w for w in checked.get("warnings") or []]
            result["backend_outcome"] = checked.get("outcome")
        return {"checked": True, "already_imported_run_id": answer.get("already_imported_run_id")}

    # ------------------------------------------------------------------ previews
    def _save(self, record_type, method, results, *, file_info=None, header_problems=None,
              notes=None, backend=None) -> dict[str, Any]:
        rows = []
        for result in results:
            match = result.get("match") or {"kind": "new"}
            if result["errors"]:
                status = "invalid"
            elif result.get("merged_into"):
                status = "merged"
            elif result.get("backend_outcome") == "already_awaiting_review":
                status = "waiting"
            elif match.get("pending_deletion"):
                # Matched, and the match waits for deletion: the reviewer is told why.
                status = "deleted"
                note = f"Row {result['row_number']}: {pending_deletion_note(match)}"
                if note not in result["warnings"]:
                    result["warnings"].append(note)
            else:
                status = {"existing": "existing", "possible": "possible"}.get(match["kind"], "new")
            rows.append({"row_number": result["row_number"], "status": status,
                         "errors": result["errors"], "warnings": result["warnings"],
                         "missing": result["missing"], "match": match,
                         "merged_into": result.get("merged_into"),
                         "payload": result["payload"], "values": result["values"]})
        counts = {
            "total": len(rows),
            "valid": sum(r["status"] not in ("invalid", "merged") for r in rows),
            "merged": sum(r["status"] == "merged" for r in rows),
            "needs_correction": sum(r["status"] == "invalid" for r in rows),
            "possible_duplicates": sum(r["status"] == "possible" for r in rows),
            "existing_matches": sum(r["status"] == "existing" for r in rows),
            "new": sum(r["status"] == "new" for r in rows),
            "already_waiting": sum(r["status"] == "waiting" for r in rows),
            "deleted_matches": sum(r["status"] == "deleted" for r in rows),
            "missing_optional": sum(bool(r["missing"]) for r in rows
                                    if r["status"] not in ("invalid", "merged")),
        }
        backend = backend or {}
        stageable = counts["valid"] - counts["already_waiting"] - counts["deleted_matches"]
        preview = {
            "preview_id": uuid.uuid4().hex, "record_type": record_type, "method": method,
            "template_version": contract.TEMPLATE_VERSION, "file": file_info,
            "created_at": datetime.now(UTC).isoformat(),
            "header_problems": header_problems or [], "notes": notes or [],
            "counts": counts, "rows": rows,
            "already_imported_run_id": backend.get("already_imported_run_id"),
            "backend_checked": bool(backend.get("checked")),
            "staging_configured": self.bridge.configured,
            "can_confirm": bool(not header_problems and stageable > 0 and self.bridge.configured
                                and not backend.get("already_imported_run_id")),
        }
        self._store(preview)
        return preview

    def _path(self, preview_id: str) -> Path:
        if not _PREVIEW_ID.match(preview_id or ""):
            raise DataFeedError("Unknown preview.")
        return self.preview_dir / f"{preview_id}.json"

    def _upload_path(self, preview_id: str) -> Path:
        return self._path(preview_id).with_suffix(".upload")

    def _keep_original(self, preview: dict[str, Any], run_id: object, import_name: str = "") -> None:
        """The file, kept under its import for Import history.

        An upload keeps the file as it came; records typed by hand (or sent from
        Explore and Map) are kept as the filled template, so every import can be
        downloaded as an Excel sheet.
        """
        upload = self._upload_path(preview["preview_id"])
        keep = _UUID.match(str(run_id or "")) and not self.original_file(str(run_id))
        if upload.is_file():
            if keep:
                safe = re.sub(r"[^\w.\- ]", "_", Path((preview.get("file") or {}).get("name") or "import").name)
                self.originals_dir.mkdir(parents=True, exist_ok=True)
                upload.replace(self.originals_dir / f"{run_id}__{safe}")
            upload.unlink(missing_ok=True)
        elif keep and preview.get("method") != "upload":
            rows = [r["values"] for r in sorted(preview["rows"], key=lambda r: r["row_number"])]
            data = templates.build_filled_xlsx(preview["record_type"], self.vocabularies(), rows)
            safe = re.sub(r"[^\w.\- ]", "_", import_name or "Manual entry").strip() or "Manual entry"
            self.originals_dir.mkdir(parents=True, exist_ok=True)
            (self.originals_dir / f"{run_id}__{safe}.xlsx").write_bytes(data)

    def _keep_upload(self, preview: dict[str, Any]) -> None:
        """The uploaded file, kept on the disk before its records are sent (13 Nov 2026).

        It was kept only once the import had fully succeeded, so an import whose
        sending failed part-way (its records staged, the answer lost) kept no
        file, and Import History could not offer it. Kept under the file's
        SHA-256, which the import records, so it is found whatever happens next.
        """
        upload = self._upload_path(preview["preview_id"])
        sha = str((preview.get("file") or {}).get("sha256") or "")
        if not upload.is_file() or not _SHA256.match(sha) or self._file_by_sha(sha):
            return
        safe = re.sub(r"[^\w.\- ]", "_", Path((preview.get("file") or {}).get("name")
                                                 or "import").name)
        self.originals_dir.mkdir(parents=True, exist_ok=True)
        (self.originals_dir / f"sha-{sha}__{safe}").write_bytes(upload.read_bytes())

    def _file_by_sha(self, sha: str | None) -> Path | None:
        if not _SHA256.match(str(sha or "")) or not self.originals_dir.is_dir():
            return None
        return next(iter(sorted(self.originals_dir.glob(f"sha-{sha}__*"))), None)

    def _keep_missing_organizations(self, run_id: object, names: list[str]) -> None:
        """13 Nov 2026 (GHUS): organizations a file names that are not in the
        directory, kept with its import so Import History tells the whole team."""
        if not names or not _UUID.match(str(run_id or "")):
            return
        self.originals_dir.mkdir(parents=True, exist_ok=True)
        (self.originals_dir / f"{run_id}.organizations-missing.json").write_text(
            json.dumps(names, ensure_ascii=False), encoding="utf-8")

    def missing_organizations(self, run_id: str) -> list[str]:
        path = self.originals_dir / f"{run_id}.organizations-missing.json"
        try:
            names = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return [str(n) for n in names if str(n).strip()] if isinstance(names, list) else []

    def original_file(self, run_id: str, sha256: str | None = None) -> Path | None:
        if not _UUID.match(run_id or "") or not self.originals_dir.is_dir():
            return None
        kept = next(iter(sorted(self.originals_dir.glob(f"{run_id}__*"))), None)
        if kept is not None:
            return kept
        if sha256 is None and self.connect is not None:
            try:
                with self.connect() as conn:
                    row = conn.execute(
                        "SELECT config->'datafeed'->>'file_sha256' FROM scrape_run "
                        "WHERE run_id = %s::uuid AND source_name = 'ghus_data_feed'",
                        (run_id,)).fetchone()
                sha256 = row[0] if row else None
            except Exception:  # noqa: BLE001 - the database unreachable: no file offered
                sha256 = None
        return self._file_by_sha(sha256)

    def _store(self, preview: dict[str, Any]) -> None:
        self.preview_dir.mkdir(parents=True, exist_ok=True)
        now = time.time()
        for old in [*self.preview_dir.glob("*.json"), *self.preview_dir.glob("*.upload")]:
            if now - old.stat().st_mtime > PREVIEW_TTL:
                old.unlink(missing_ok=True)
        self._path(preview["preview_id"]).write_text(
            json.dumps(preview, ensure_ascii=False, default=str), encoding="utf-8")

    def preview(self, preview_id: str) -> dict[str, Any]:
        path = self._path(preview_id)
        if not path.is_file() or time.time() - path.stat().st_mtime > PREVIEW_TTL:
            raise DataFeedError("This preview has expired. Check the file again.")
        return json.loads(path.read_text(encoding="utf-8"))

    # ------------------------------------------------------------------ confirm
    @staticmethod
    def _claim_ownership(preview: dict, run_id, admitted: list[dict]) -> None:
        """The signed-in uploader owns the import and every record it *created*
        (accounts Phase 3). A record matched to an existing one keeps its owner.
        Records stored later by the background completion are traced through the
        import (its run id); nothing is claimed for them here."""
        from src.accounts import activity

        origin = "mapped" if preview.get("method") == "map" else "imported"
        if run_id:
            # The record type travels with the import's ownership, so records the
            # background completion stores later can be given the same owner.
            activity.claim("import", run_id, origin, source_ref=f"type:{preview.get('record_type')}")
        kind = preview.get("record_type")
        for item in admitted:
            if item.get("outcome") in ("stored", "approved_verified") and item.get("entity_id") \
                    and kind in ("actor", "person", "event"):
                activity.claim(kind, item["entity_id"], origin, source_ref=f"datafeed:{run_id}")

    def confirm(self, preview_id: str, *, import_name: str, accept_left_out: bool,
                uploaded_by: str | None = None, attest_source: bool = False,
                admission: str = "directory", attest_authorized: bool = False,
                ai_enrichment: bool = True) -> dict[str, Any]:
        """Send a checked preview, after the uploader's confirmation.

        Every import names its uploader and confirms the records come from a
        GHUS source. "verified" (organizations only) also needs the uploader's
        attestation that they are authorized GHUS staff verifying them: new
        actors are then admitted Verified through the approved admission path,
        labelled as an import; the rest wait in Review.

        "directory" (the default since 3 Nov 2026): every record is stored in the
        directory through the approved admission path, nothing waits in Review.
        Organizations are first completed by the Light Pull from their own pages
        (background, capped by ``enrichment_cap``), then stored - only when the
        uploader ticks "Complete and Update" (2 Dec 2026, every record type: empty
        fields filled and old values updated from the records' own pages, with the
        approved field definitions); otherwise they are stored at once as given.
        """
        preview = self.preview(preview_id)
        name = " ".join(str(import_name or "").split())
        if not 1 <= len(name) <= 120:
            raise DataFeedError("Give the import a name (up to 120 characters).")
        uploader = " ".join(str(uploaded_by or "").split())
        if not 1 <= len(uploader) <= 120:
            raise DataFeedError("Give your name: every import records who sent it.")
        if not attest_source:
            raise DataFeedError("Confirm that these records come from a GHUS source.")
        if admission not in ("review", "verified", "directory"):
            raise DataFeedError("Choose how the records are stored.")
        if admission == "directory" and not attest_authorized:
            raise DataFeedError("Storing records in the directory needs your confirmation that "
                                "you are authorized GHUS staff.")
        if admission == "verified":
            if preview["record_type"] != "actor":
                raise DataFeedError("Only organizations can be imported as Verified; events and "
                                    "people go to Review.")
            if not attest_authorized:
                raise DataFeedError("Importing as Verified needs your confirmation that you are "
                                    "authorized GHUS staff verifying these records.")
        if preview["header_problems"]:
            raise DataFeedError("Fix the file's columns and check it again.")
        if not preview["can_confirm"]:
            raise DataFeedError("There is nothing in this preview that can be sent to Review.")
        invalid = preview["counts"]["needs_correction"]
        if invalid and not accept_left_out:
            raise DataFeedError(f"{invalid} record(s) need correction and would be left out. "
                                "Confirm that, or correct the file and check it again.")
        # A record matching one waiting for deletion is not sent: it is listed with why.
        held_deleted = [{"row_number": r["row_number"], "outcome": "not_stored",
                         "reason": pending_deletion_note(r["match"])}
                        for r in preview["rows"] if r["status"] == "deleted"]
        send = [r for r in preview["rows"] if r["status"] not in ("invalid", "deleted", "merged")]
        results = [{"row_number": r["row_number"], "payload": r["payload"], "values": r["values"],
                    "match": r["match"], "warnings": r["warnings"]} for r in send]
        batch = self._batch(
            preview["record_type"], preview["method"], results, preview["file"],
            import_name=name, uploaded_by=uploader, rows_invalid=invalid, admission=admission,
            attestation={"source": True, "authorized": bool(attest_authorized and
                                                              admission in ("verified", "directory")),
                         "text": ATTESTATIONS["map" if preview["method"] == "map"
                                              else admission if admission in ("verified", "directory")
                                              else "source"]})
        batch["rows_total"] = preview["counts"]["total"]
        batch["ai_enrichment"] = bool(ai_enrichment)
        self._keep_upload(preview)
        try:
            outcome = self.bridge.stage(batch)
        except DataFeedBridgeError as exc:
            raise DataFeedError(str(exc)) from exc
        self._keep_original(preview, outcome.get("run_id"), name)
        self._path(preview_id).unlink(missing_ok=True)
        rows = outcome.get("rows") or []
        admitted = outcome.get("admissions") or []
        self._claim_ownership(preview, outcome.get("run_id"), admitted)
        enriching = None
        if outcome.get("admissions_pending") and outcome.get("run_id"):
            cap = enrichment_cap(outcome.get("staged", 0), preview.get("record_type") or "actor")
            try:
                self.bridge.start_enrich_then_admit(outcome["run_id"], cap,
                                                    self.runs_dir / f"{outcome['run_id']}.log")
                enriching = {"started": True, "max_usd": cap}
            except DataFeedBridgeError as exc:
                enriching = {"started": False, "error": str(exc)}
        missing = sorted({str(a["organization_missing"]).strip() for a in admitted
                          if str(a.get("organization_missing") or "").strip()})
        self._keep_missing_organizations(outcome.get("run_id"), missing)
        return {"status": outcome.get("status"), "run_id": outcome.get("run_id"),
                "organizations_missing": missing,
                "stored": sum(a.get("outcome") in ("stored", "matched_existing") for a in admitted),
                "not_stored": [a for a in admitted
                               if a.get("outcome") in ("not_stored", "possible_duplicate")] + held_deleted,
                "enriching": enriching,
                "import_name": name, "staged": outcome.get("staged", 0),
                "already_awaiting_review": outcome.get("already_awaiting_review", 0),
                "left_out": invalid, "admission": admission, "uploaded_by": uploader,
                "verified": sum(a.get("outcome") == "approved_verified" for a in admitted),
                "held_for_review": [a for a in admitted if a.get("outcome") != "approved_verified"],
                "rows": [{"row_number": r.get("row_number"), "outcome": r.get("outcome")}
                         for r in rows],
                # Where each stored record went (24 Nov 2026): "stored" = added as a new
                # record, "matched_existing" = it updated one already there; with its id.
                "placed": [{"row_number": a.get("row_number"), "outcome": a.get("outcome"),
                            "entity_id": a.get("entity_id")} for a in admitted
                           if a.get("outcome") in ("stored", "matched_existing", "approved_verified")]}

    # ------------------------------------------------------------------ history
    def history(self, limit: int = 100) -> list[dict[str, Any]]:
        if self.connect is None:
            return []
        with self.connect() as conn:
            rows = conn.execute(HISTORY_SQL, (limit, WITHDRAWN_REASON)).fetchall()
        out = []
        for r in rows:
            meta, stats = r[3] or {}, r[4] or {}
            # Import History lists imports stored in the Directory (GHUS decision,
            # 3 Nov 2026). Earlier imports sent to Review are hidden, not deleted:
            # their records stay in Review until decided.
            if meta.get("admission") not in HISTORY_ADMISSIONS:
                continue
            # Only what was done on the Data Feed page itself: an Excel sheet uploaded
            # there, or records entered there (GHUS, 23 Nov 2026). A card saved from
            # Explore and Map also goes to the Directory through the Data Feed's
            # admission, but it is not listed here; older saves are known by their name.
            if (meta.get("method") not in PAGE_METHODS
                    or str(meta.get("import_name") or "").startswith(MAP_IMPORT_PREFIX)):
                continue
            # Withdrawn to be imported again (13 Nov 2026): the new import is the one listed.
            if len(r) > 12 and r[11] and r[12] == r[11]:
                continue
            counts = {"pending": r[5], "approved_new": r[6], "matched_existing": r[7],
                      "rejected": r[8], "deferred": r[9]}
            pending = counts["pending"] + counts["deferred"]
            decided = counts["approved_new"] + counts["matched_existing"] + counts["rejected"]
            out.append({
                "run_id": r[0], "record_type": r[1], "uploaded_at": r[2].isoformat()
                if r[2] else None, "import_name": meta.get("import_name"),
                "method": meta.get("method"), "file_name": meta.get("file_name"),
                "uploaded_by": meta.get("uploaded_by"),
                "admission": meta.get("admission") or "review",
                "rows_total": stats.get("rows_total"), "rows_invalid": stats.get("rows_invalid"),
                "staged": stats.get("staged"),
                "already_awaiting_review": stats.get("already_awaiting_review"),
                "counts": counts,
                "status": ("Awaiting Review" if pending and not decided
                           else "Partly reviewed" if pending else "Reviewed"),
                "light_pull_read": r[10],
                "has_file": self.original_file(r[0], meta.get("file_sha256") or "") is not None,
                "organizations_missing": self.missing_organizations(str(r[0])),
                # Nothing of it is in the directory yet: it can be taken back and sent again.
                "can_withdraw": bool(counts["pending"]) and not (
                    counts["approved_new"] or counts["matched_existing"]),
            })
        return out

    def import_records(self, run_id: str) -> list[dict[str, Any]]:
        if not _UUID.match(run_id or "") or self.connect is None:
            raise DataFeedError("Unknown import.")
        with self.connect() as conn:
            rows = conn.execute(RECORDS_SQL, {"run": run_id}).fetchall()
        labels = {"pending": "Awaiting Review", "deferred": "Deferred in Review",
                  "rejected": "Rejected", "superseded": "Superseded",
                  "new": "Approved and inserted", "same_existing": "Matched to existing record",
                  "imported_verified": "Added to the map as Verified (import)"}
        return [{"row_number": r[0], "name": r[1], "status": labels.get(
            r[3] if r[2] == "approved" and r[3] else r[2], r[2]), "entity_id": r[4],
            "light_pull_read": bool(r[5])} for r in rows]

    def created_entities(self, run_id: str) -> list[str]:
        """Records this import created (not those matched to existing records), as
        recorded by Review's decisions, including those its background completion
        stored after the upload."""
        if not _UUID.match(run_id or "") or self.connect is None:
            return []
        with self.connect() as conn:
            rows = conn.execute(RECORDS_SQL, {"run": run_id}).fetchall()
        return [str(r[4]) for r in rows if r[3] in ("new", "imported_verified") and r[4]]

    # ------------------------------------------------------------------ completion
    def completion_estimate(self, run_id: str) -> dict[str, Any]:
        self._actor_import(run_id)
        try:
            return self.bridge.completion_estimate(run_id)
        except DataFeedBridgeError as exc:
            raise DataFeedError(str(exc)) from exc

    def start_completion(self, run_id: str, *, max_usd: float, confirmed: bool) -> dict[str, Any]:
        self._actor_import(run_id)
        if not confirmed:
            raise DataFeedError("Confirm the expected cost first.")
        if not 0 < max_usd <= 5:
            raise DataFeedError("The spending cap must be between $0.01 and $5.00.")
        estimate = self.completion_estimate(run_id)
        if not estimate.get("organisations"):
            raise DataFeedError("No record of this import can be completed: each has all its boxes, or has no website to read.")
        log = self.runs_dir / f"{run_id}.log"
        try:
            pid = self.bridge.start_completion(run_id, max_usd, log)
        except DataFeedBridgeError as exc:
            raise DataFeedError(str(exc)) from exc
        return {"started": True, "pid": pid, "organisations": len(estimate["organisations"]),
                "max_usd": max_usd}

    def withdraw(self, run_id: str, *, by: str) -> dict[str, Any]:
        """Withdraw an import whose records all still wait in Review (13 Nov 2026)."""
        if not _UUID.match(run_id or ""):
            raise DataFeedError("Unknown import.")
        if not str(by or "").strip():
            raise DataFeedError("Sign in to withdraw an import.")
        try:
            return self.bridge.withdraw(run_id, str(by).strip())
        except DataFeedBridgeError as exc:
            raise DataFeedError(str(exc)) from exc

    def _actor_import(self, run_id: str) -> None:
        if not _UUID.match(run_id or "") or self.connect is None:
            raise DataFeedError("Unknown import.")
        with self.connect() as conn:
            row = conn.execute("SELECT entity_type FROM scrape_run WHERE run_id = %s::uuid "
                               "AND source_name = 'ghus_data_feed'", (run_id,)).fetchone()
        if row is None:
            raise DataFeedError("Unknown import.")
        if row[0] != "actor":
            raise DataFeedError("Completing missing information uses the Light Pull reader, "
                                "which reads organizations. People and events are completed "
                                "in Review.")

    @staticmethod
    def _type(record_type: str) -> None:
        if record_type not in contract.RECORD_TYPES:
            raise DataFeedError("Choose Organizations, People or Events.")


# Per import: what Review has done with its records. Read only.
HISTORY_ADMISSIONS = ("directory",)
# The name every Explore and Map save arrives under (src.map_agent.save.import_name).
MAP_IMPORT_PREFIX = "Explore and Map: "
# How the Data Feed page itself sends records: a sheet, or records typed in. The
# only imports Import History lists.
PAGE_METHODS = ("upload", "manual")
# The reason the backend's withdraw step records (agents/datafeed/stage_import.py
# WITHDRAWN_REASON): an import whose records were all withdrawn is not listed.
WITHDRAWN_REASON = "Withdrawn from Import History to be imported again"

HISTORY_SQL = """
WITH runs AS (
    SELECT run_id, entity_type, started_at, config->'datafeed' AS meta, stats->'datafeed' AS stats
    FROM scrape_run WHERE source_name = 'ghus_data_feed' AND status = 'succeeded'
    ORDER BY started_at DESC LIMIT %s),
items AS (
    SELECT c.run_id, c.candidate_id AS id, c.review_status::text AS status, 'search_candidate' AS t,
           (c.record_preview ? 'light_pull_read') AS read
    FROM search_candidate c JOIN runs USING (run_id)
    UNION ALL
    SELECT s.run_id, q.event_review_id, q.status, 'event_review_queue', false
    FROM event_review_queue q JOIN staged_record s USING (staged_record_id) JOIN runs USING (run_id)
    UNION ALL
    SELECT s.run_id, q.person_review_id, q.status, 'person_review_queue', false
    FROM person_review_queue q JOIN staged_record s ON s.staged_record_id = q.staged_record_id
    JOIN runs ON runs.run_id = s.run_id),
decided AS (
    SELECT i.*, d.decision_kind, d.rejection_reason_other FROM items i
    LEFT JOIN LATERAL (SELECT decision_kind, rejection_reason_other FROM review_admission_decision d
                       WHERE d.source_row_id = i.id AND d.source_table = i.t
                       ORDER BY decided_at DESC LIMIT 1) d ON true)
SELECT r.run_id::text, r.entity_type, r.started_at, r.meta, r.stats,
       count(*) FILTER (WHERE d.status = 'pending'),
       count(*) FILTER (WHERE d.status = 'approved' AND d.decision_kind = 'new'),
       count(*) FILTER (WHERE d.status = 'approved' AND d.decision_kind = 'same_existing'),
       count(*) FILTER (WHERE d.status = 'rejected'),
       count(*) FILTER (WHERE d.status = 'deferred'),
       count(*) FILTER (WHERE d.read),
       count(d.id),
       count(*) FILTER (WHERE d.status = 'rejected' AND d.rejection_reason_other = %s)
FROM runs r LEFT JOIN decided d ON d.run_id = r.run_id
GROUP BY 1, 2, 3, 4, 5 ORDER BY r.started_at DESC
"""

RECORDS_SQL = """
WITH items AS (
    SELECT (c.record_preview->'data_feed'->>'row_number')::int AS row_number,
           c.record_preview->>'name' AS name, c.review_status::text AS status,
           c.candidate_id AS id, 'search_candidate' AS t,
           c.record_preview ? 'light_pull_read' AS read
    FROM search_candidate c WHERE c.run_id = %(run)s::uuid
    UNION ALL
    SELECT (s.normalized_payload->'data_feed'->>'row_number')::int, s.normalized_payload->>'name',
           q.status, q.event_review_id, 'event_review_queue', false
    FROM event_review_queue q JOIN staged_record s USING (staged_record_id)
    WHERE s.run_id = %(run)s::uuid
    UNION ALL
    SELECT (s.normalized_payload->'data_feed'->>'row_number')::int, s.normalized_payload->>'name',
           q.status, q.person_review_id, 'person_review_queue', false
    FROM person_review_queue q JOIN staged_record s ON s.staged_record_id = q.staged_record_id
    WHERE s.run_id = %(run)s::uuid)
SELECT i.row_number, i.name, i.status,
       CASE WHEN d.notes LIKE 'Data Feed import admitted as Verified%%' THEN 'imported_verified'
            ELSE d.decision_kind END,
       COALESCE(d.target_entity_id::text, d.outcome->>'canonical_entity_id'), i.read
FROM items i
LEFT JOIN LATERAL (SELECT decision_kind, target_entity_id, outcome, notes FROM review_admission_decision d
                   WHERE d.source_row_id = i.id AND d.source_table = i.t
                   ORDER BY decided_at DESC LIMIT 1) d ON true
ORDER BY 1
"""
