"""Check each Data Feed row and turn it into the payload the backend stages.

Every problem is a sentence a person can act on, with the row number, e.g.
"Row 12: Actor Category is University / Academic Institution, but Category
Type 'SME' belongs to Company / Corporate Actor." Errors stop a row; warnings
do not. Nothing is guessed: an empty cell stays empty, a value outside a list
is an error, never the "closest" value.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any
from urllib.parse import urlsplit

from src.datafeed import contract, parse
from src.datafeed.contract import EXAMPLE_PREFIX, LIST_SEPARATOR, Field
from src.datafeed.reference import US, lookup, region_for
from src.review import taxonomy

_URL_SPACE = re.compile(r"\s")
EMAIL = re.compile(r"[^@\s;,]+@[^@\s;,]+\.[a-z]{2,}", re.IGNORECASE)
# The backend Light Pull rule (agents/collection/light_pull.py _sentence_count).
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")
NOT_APPLICABLE = taxonomy.NOT_APPLICABLE


DIRECTORY_COLUMNS = {
    "actor": ("primary_technical_focus", "technical_approach", "current_activities",
              "funding_summary", "ghus_notes"),
    "event": ("access_type", "ghus_notes"),
    "person": ("ghus_notes",),
}


class RowResult(dict):
    """{row_number, values, payload, errors, warnings, missing}"""


_BARE_ADDRESS = re.compile(r"^(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:[/?#]\S*)?$", re.IGNORECASE)


def _url(value: str) -> str | None:
    if not value:
        return None
    value = value.strip()
    # 13 Nov 2026: "beyondafrica.org" or "www.afrotech.com" is a web address too.
    if "://" not in value and _BARE_ADDRESS.match(value):
        value = "https://" + value
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname or "." not in parts.hostname \
            or _URL_SPACE.search(value):
        raise ValueError("is not a web address: it must start with http:// or https://")
    return value


def _date(value: str) -> str | None:
    """A calendar day typed MM/DD/YYYY (the US form the templates ask for), or
    the ISO form an Excel date cell becomes; stored as ISO either way."""
    if not value:
        return None
    us = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", value.strip())
    try:
        if us:
            day = date(int(us.group(3)), int(us.group(1)), int(us.group(2)))
        else:
            day = date.fromisoformat(value[:10])
    except ValueError as exc:
        raise ValueError("is not a date: use MM/DD/YYYY") from exc
    if not us and len(value) > 10 and value[10:].strip() not in ("", "T00:00:00", "00:00:00"):
        raise ValueError("must be a date only (MM/DD/YYYY)")
    if not 1900 <= day.year <= 2100:
        raise ValueError("is outside the years 1900-2100")
    return day.isoformat()


def sentence_count(value: str) -> int:
    text_ = " ".join(value.split())
    return len([p for p in _SENTENCE_BREAK.split(text_) if p.strip()]) if text_ else 0


def _split(value: str) -> list[str]:
    return [part.strip() for part in value.split(LIST_SEPARATOR) if part.strip()]


def _country(value: str) -> str:
    return US if value.upper() in taxonomy.US_COUNTRY_NAMES else value


# Optional fields whose absence the preview lists as "missing optional information".
RECOMMENDED = {
    "actor": frozenset({"website", "description", "category_type", "city", "state_code",
                        "country"}),
    "person": frozenset({"role", "bio", "linkedin_url", "bio_url", "expertise"}),
    "event": frozenset({"website", "end_date", "organizer", "description", "city"}),
}


class RowChecker:
    """Checks the rows of one record type against the contract and the vocabularies."""

    def __init__(self, record_type: str, vocab: dict[str, Any]):
        self.record_type = record_type
        self.vocab = vocab
        self.fields = contract.fields(record_type)
        self.header_fields = contract.by_header(record_type)

    # ---------------------------------------------------------------- cells
    def _cells(self, values: dict[str, str]) -> dict[str, str]:
        """{field key: text} from {header as written: text}."""
        out: dict[str, str] = {}
        for header, value in values.items():
            field = self.header_fields.get(contract.header_key(header, self.record_type))
            if field is not None:
                out[field.key] = " ".join(str(value or "").split()) if field.kind != "long_text" \
                    else str(value or "").strip()
        return out

    def _enum(self, field: Field, raw: str, errors: list[str], label: str) -> dict | None:
        if not raw:
            return None
        item = lookup(self.vocab.get(field.vocab) or [], raw)
        if item is None and field.strict:
            allowed = ", ".join(i["label"] for i in (self.vocab.get(field.vocab) or [])[:12])
            errors.append(f"{label} '{raw}' is not an allowed value"
                          + (f" (allowed: {allowed}{', ...' if len(self.vocab.get(field.vocab) or []) > 12 else ''})."
                             if allowed else "."))
        return item

    # ---------------------------------------------------------------- one row
    def check(self, row_number: int, values: dict[str, str]) -> RowResult:
        errors: list[str] = []
        warnings: list[str] = []
        cells = self._cells(values)
        if self.record_type == "person":
            # The record keeps one full name, made from the two name columns.
            cells["name"] = " ".join(p for p in (cells.get("first_name"), cells.get("last_name")) if p)
        for field in self.fields:
            value = cells.get(field.key, "")
            link = parse.hyperlink_formula(value) if value else None
            if link:
                # A link: its address in a web-address column; elsewhere (GHUS
                # Notes, descriptions) the text with its address kept beside it.
                address, shown = link
                value = address if field.kind == "url" or not shown or shown == address \
                    else f"{shown} ({address})"
                cells[field.key] = value
            if value and parse.formula_like(value):
                errors.append(f"{field.header} starts like a formula ('{value[:12]}...'). "
                              "Type the value itself.")
                cells[field.key] = ""
                continue
            if field.max_length and len(value) > field.max_length:
                errors.append(f"{field.header} is longer than {field.max_length} characters.")
            if field.required and not value:
                errors.append(f"{field.header} is required.")
        if cells.get("name", "").upper().startswith(EXAMPLE_PREFIX):
            errors.append("This is an example row from the template. Delete it.")
        payload: dict[str, Any] = {}
        for field in self.fields:
            if field.kind == "url":
                try:
                    payload[field.key] = _url(cells.get(field.key, ""))
                except ValueError as exc:
                    errors.append(f"{field.header} {exc}.")
            elif field.kind == "date":
                try:
                    payload[field.key] = _date(cells.get(field.key, ""))
                except ValueError as exc:
                    errors.append(f"{field.header} '{cells.get(field.key)}' {exc}.")
        getattr(self, f"_{self.record_type}")(cells, payload, errors, warnings)
        # The Directory's columns and GHUS Notes (template 2026-11-12.1): kept on
        # the record as typed. 13 Nov 2026: they were in the sheets but not saved.
        for key in DIRECTORY_COLUMNS[self.record_type]:
            if cells.get(key) and not payload.get(key):
                payload[key] = cells[key]
        payload = {k: v for k, v in payload.items() if v not in (None, "", [], {})}
        missing = [f.header for f in self.fields
                   if not f.required and not f.category and f.key in RECOMMENDED[self.record_type]
                   and not cells.get(f.key) and not payload.get(f.key)]
        prefix = f"Row {row_number}: "
        return RowResult(row_number=row_number, values=values, cells=cells, payload=payload,
                         errors=[prefix + e for e in errors],
                         warnings=[prefix + w for w in warnings], missing=missing)


    # ---------------------------------------------------------------- shared
    def _place(self, cells, payload, errors, warnings, *, label_state="State"):
        country = _country(cells.get("country", ""))
        state_raw = cells.get("state_code", "")
        state = ""
        if state_raw:
            code = taxonomy.state_code(state_raw)
            if not code:
                errors.append(f"{label_state} '{state_raw}' is not a US state.")
            elif country and country != US:
                errors.append(f"{label_state} '{state_raw}' is a US state, but the country is "
                              f"{country}.")
            else:
                state = code
                if not country:
                    country = US
                    warnings.append("Country was empty; a US state means USA.")
        if country and country != US:
            warnings.append(f"Country '{country}' is outside the US: its region is Not "
                            "Applicable (Non-US).")
        return state, country

    def _topic(self, cells, errors, fallback_code: str | None = None) -> dict | None:
        """The record's topic is its (first) sector: the templates have no Topic column (820).

        A file from an older template may still carry one; it is read the same way."""
        raw = cells.get("topic", "")
        topics = self.vocab.get("topics") or []
        if raw:
            item = lookup(topics, raw)
            if item is None:
                errors.append(f"Topic '{raw}' is not one of the database's sectors"
                              + ("." if topics else " (the sector list could not be read)."))
            return item
        if fallback_code:
            return next((t for t in topics if t["code"] == fallback_code), None)
        return None

    def _sectors(self, field_key, cells, errors) -> list[str]:
        codes = []
        for part in _split(cells.get(field_key, "")):
            item = lookup(self.vocab.get("sectors") or [], part)
            if item is None:
                errors.append(f"Sector '{part}' is not one of the GHUS sectors.")
            elif item["code"] not in codes:
                codes.append(item["code"])
        return codes

    # ---------------------------------------------------------------- actors
    def _actor(self, cells, payload, errors, warnings):
        payload["name"] = cells.get("name")
        payload["alternate_names"] = _split(cells.get("alternate_names", ""))
        payload["description"] = cells.get("description")
        description = cells.get("description", "")
        if description and sentence_count(description) > 3:
            errors.append("Description must be 1-3 sentences (a full stop followed by a "
                          "space starts a new one).")
        category_field = self.header_fields[contract.header_key("Category")]
        category = self._enum(category_field, cells.get("actor_category", ""), errors,
                              "Category")
        type_raw = cells.get("category_type", "")
        type_code = None
        if category:
            payload["actor_category"] = category["code"]
            types = self.vocab["category_types"][category["code"]]
            item = lookup(types, type_raw) if type_raw else None
            if type_raw and item is None:
                owners = [c for c in self.vocab["actor_categories"]
                          if lookup(self.vocab["category_types"][c["code"]], type_raw)]
                if owners:
                    errors.append(f"Category is {category['label']}, but Category Type "
                                  f"'{type_raw}' belongs to {owners[0]['label']}.")
                else:
                    errors.append(f"Category Type '{type_raw}' is not a type in the GHUS list.")
            elif item:
                type_code = item["code"]
                payload["category_type"] = type_code
        note = cells.get("category_note", "")
        if type_code == NOT_APPLICABLE and not note:
            errors.append("Category Type 'Not Applicable' needs a one-line Classification Note.")
        if category and not type_raw:
            warnings.append("No Category Type: it stays Pending Classification. A new record "
                            "needs one, so the reviewer chooses it in Review before adding it.")
        stage = cells.get("development_stage", "")
        # Information not found does not stop a record (GHUS, 29 Nov 2026): it is saved
        # with the box empty, read as Not Found. Only wrong information is refused.
        if category and category["code"] == "startup":
            if not stage:
                warnings.append("No published development stage found: saved as Not Found "
                                "(Startup: Stage or TRL).")
        elif stage:
            errors.append("'Startup: Stage or TRL' is only for Startup / Emerging "
                          "Technology Company.")
        if stage:
            payload["development_stage"] = stage
        if category and category["code"] == "national_laboratory"                 and not cells.get("formal_national_designation"):
            warnings.append("No formal designation found: saved as Not Found "
                            "(National Lab: Formal Designation Confirmed).")
        payload["category_note"] = note or None
        if note and not type_code:
            payload["category_needs_review"] = True
        sector = self._enum(self.header_fields[contract.header_key("Sector")],
                            cells.get("primary_sector", ""), errors, "Sector")
        extra = self._sectors("additional_sectors", cells, errors)
        if sector:
            payload["primary_sector"] = sector["code"]
            payload["sector_codes"] = [sector["code"], *[c for c in extra if c != sector["code"]]]
        topic = self._topic(cells, errors, sector["code"] if sector else None)
        if topic:
            payload["topic_id"] = topic["topic_id"]
            payload["topic_code"] = topic["code"]
        elif sector and not cells.get("topic"):
            warnings.append(f"Sector {sector['label']} is not one of the thematic sectors: Light "
                            "Pull facts are recorded only once a thematic sector is chosen in Review.")
        state, country = self._place(cells, payload, errors, warnings)
        city = cells.get("city")
        payload.update(city=city, location_city=city, state=state or None,
                       state_code=state or None, country=country or None)
        region_raw = cells.get("region", "")
        derived = region_for(state, country) if state else ""
        if region_raw:
            item = lookup(self.vocab.get("regions") or [], region_raw)
            if item is None:
                errors.append(f"Region '{region_raw}' is not one of the seven GHUS regions.")
            elif not state:
                errors.append("Region is set from the State; give the State instead.")
            elif item["code"] != derived:
                errors.append(f"Region '{region_raw}' does not match the State {state} "
                              f"(it belongs to {self._label('regions', derived)}). Leave Region "
                              "empty: it is set automatically.")
        if not (payload.get("website") or payload.get("source_url")):
            errors.append("Give a Website or a Source URL, so the record can be checked.")
        parent = cells.get("parent_name", "")
        relationship = cells.get("parent_relationship", "")
        if parent and not relationship:
            errors.append("Link Type is required when a Parent Organization is "
                          "given (Unit of, or Operated by).")
        if relationship:
            item = self._enum(self.header_fields[contract.header_key("Link Type")],
                              relationship, errors, "Link Type")
            if item and not parent:
                errors.append("Link Type is given without a Parent Organization.")
            if item:
                payload["parent_relationship"] = item["code"]
        if parent:
            payload["parent_name"] = parent
        boxes: dict[str, Any] = {}
        activity, activity_date = cells.get("recent_activity"), payload.pop(
            "recent_activity_date", None)
        if activity and not activity_date:
            # The record is saved; an activity without its date is not (the backend's
            # facts need one).
            warnings.append("Recent Activity has no date, so it is not saved; the record is "
                            "(Recent Activity Date).")
        elif activity_date and not activity:
            errors.append("Recent Activity Date is given without the activity.")
        elif activity:
            boxes["recent_activity"] = {"description": activity, "date": activity_date}
        for field in self.fields:
            if field.key in ("recent_activity", "recent_activity_date"):
                continue
            if field.target.startswith("actor_fact") and cells.get(field.key):
                categories = contract.box_categories(field)
                if categories and category and category["code"] not in categories:
                    errors.append(f"'{field.header}' is only for "
                                  f"{' or '.join(self._label('actor_categories', c) for c in categories)},"
                                  f" not {category['label']}.")
                    continue
                boxes[field.key] = cells[field.key]
        if stage and category and category["code"] == "startup":
            # The actor table's Stage or TRL (migration 860): the startup's own published
            # words are both the stage and its evidence; never estimated (1 Dec 2026).
            boxes["published_stage_or_trl"] = {"stage": stage, "evidence": stage}
        if boxes:
            payload["light_pull_values"] = boxes

    # ---------------------------------------------------------------- people
    def _person(self, cells, payload, errors, warnings):
        payload.update(name=cells.get("name"), role=cells.get("role"),
                       affiliation=cells.get("affiliation"),
                       affiliation_raw=cells.get("affiliation"),
                       bio=cells.get("bio"))
        bio = cells.get("bio", "")
        if bio and len(bio.split()) > 120:
            errors.append("Bio is longer than about 120 words.")
        expertise = _split(cells.get("expertise", ""))
        payload["expertise"] = expertise
        payload["research_area"] = "; ".join(expertise) or None
        linkedin = payload.get("linkedin_url") or ""
        if linkedin and "linkedin.com/" not in linkedin.casefold():
            errors.append("LinkedIn is not a linkedin.com address.")
        email = cells.get("email", "")
        if email and not EMAIL.fullmatch(email):
            errors.append(f"Email '{email}' is not an email address.")
        payload["email"] = email or None
        if not (payload.get("source_url") or payload.get("bio_url") or linkedin):
            errors.append("Give a Source URL, a Public Profile or a LinkedIn address, "
                          "so the record can be checked.")
        if not (bio or linkedin):
            warnings.append("Profile incomplete: a complete profile has a short bio or a "
                            "LinkedIn address.")
        state, country = self._place(cells, payload, errors, warnings)
        place = ", ".join(p for p in (cells.get("city"), state or None,
                                      country if country and country != US else None) if p)
        payload["work_location"] = place or None
        # No Sector for people (1 Dec 2026): no person table keeps one, so the column
        # is gone and an older file's Sector is ignored.

    # ---------------------------------------------------------------- events
    def _event(self, cells, payload, errors, warnings):
        payload.update(name=cells.get("name"), title=cells.get("name"),
                       description=cells.get("description"),
                       thematic_focus=cells.get("themes"),
                       # Sponsors has its own column now; files without it keep
                       # the organizer there, as before. The organizer is kept too.
                       sponsoring_orgs=cells.get("sponsoring_orgs") or cells.get("organizer"),
                       organizer=cells.get("organizer"),
                       expected_attendance=cells.get("expected_attendance"))
        for key, label, target in (("event_type", "Event type", "event_type"),
                                   ("event_format", "Format", "event_format"),
                                   ("recurring_pattern", "Frequency", "recurring_pattern")):
            field = self.header_fields[contract.header_key(label)]
            item = self._enum(field, cells.get(key, ""), errors, label)
            if item:
                payload[target] = item["code"]
        start, end = payload.get("start_date"), payload.get("end_date")
        if start and end and end < start:
            errors.append(f"End date {end} is before the Start date {start}.")
        if start and end and (date.fromisoformat(end) - date.fromisoformat(start)).days > 366:
            warnings.append("The event lasts more than a year; check the dates.")
        if not start:
            payload.pop("start_date", None)
        state, country = self._place(cells, payload, errors, warnings)
        payload.update(city=cells.get("city"), state=state or None, country=country or None,
                       venue=cells.get("venue"))
        if payload.get("event_format") == "online":
            payload["location"] = "Online"
        else:
            payload["location"] = ", ".join(p for p in (
                cells.get("venue"), cells.get("city"), state or None,
                country if country and country != US else None) if p) or None
        if not (payload.get("website") or payload.get("source_url")):
            errors.append("Give a Website or a Source URL, so the record can be "
                          "checked.")
        if not cells.get("organizer"):
            warnings.append("No organizer: the event is recorded with no confirmed host.")
        payload["sector_codes"] = self._sectors("sectors", cells, errors)
        topic = self._topic(cells, errors, (payload["sector_codes"] or [None])[0])
        if topic:
            payload["topic_id"], payload["topic_code"] = topic["topic_id"], topic["code"]

    def _label(self, vocab: str, code: str) -> str:
        return next((i["label"] for i in self.vocab.get(vocab) or [] if i["code"] == code), code)


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def merge_payload(record_type: str, kept: dict[str, Any], extra: dict[str, Any]) -> list[str]:
    """Fold ``extra`` (a later copy of the same record) into ``kept``: an empty field
    takes the copy's value, lists gain what only the copy had, and the copy's own
    name becomes an other name. Sectors are added, never swapped: the kept row's
    sector stays primary, and an organization's copy keeps its own primary sector
    primary too (``primary_sector_codes``; GHUS, 8 Dec 2026: "it will have both become
    primary", only for duplicates). Returns the sectors added."""
    from src import same_record

    sectors_before = list(kept.get("sector_codes") or [])
    primaries, _ = same_record.add_sectors(
        kept.get("primary_sector_codes") or [kept.get("primary_sector")],
        extra.get("primary_sector_codes") or [extra.get("primary_sector")])
    for key, value in extra.items():
        if _empty(value) or key == "name":
            continue
        current = kept.get(key)
        if _empty(current):
            kept[key] = value
        elif isinstance(current, list) and isinstance(value, list):
            kept[key] = current + [v for v in value if v not in current]
    sectors, added = same_record.add_sectors(sectors_before, extra.get("sector_codes") or [])
    if sectors:
        kept["sector_codes"] = sectors
    if record_type == "actor" and len(primaries) > 1:
        kept["primary_sector_codes"] = primaries
    if record_type == "actor":
        name = str(extra.get("name") or "").strip()
        known = [kept.get("name"), *(kept.get("alternate_names") or [])]
        if name and same_record.org_key(name) not in {same_record.org_key(n) for n in known}:
            kept["alternate_names"] = [*(kept.get("alternate_names") or []), name]
    return added


def file_duplicates(record_type: str, results: list[RowResult]) -> None:
    """Rows of one file that are one record, by the one duplicate rule (8 Dec 2026).

    The same record twice: the later row is merged into the first (``merged_into``)
    and is not sent on its own. Maybe the same: both rows stay, and the later one
    says so; Review decides. Another edition of an event is its own record.
    """
    from src import same_record

    live = [r for r in results if not r["errors"]]
    payloads = [r["payload"] for r in live]
    root: dict[int, int] = {}
    flagged: set[int] = set()
    for left, right, verdict in same_record.pairs(record_type, payloads):
        if right in root:
            continue
        keep = root.get(left, left)
        later, first = live[right], live[keep]
        if verdict.outcome == same_record.SAME and (
                keep == left or same_record.compare(record_type, payloads[keep],
                                                    payloads[right]).outcome == same_record.SAME):
            root[right] = keep
            added = merge_payload(record_type, first["payload"], later["payload"])
            later["merged_into"] = first["row_number"]
            later["warnings"].append(
                f"Row {later['row_number']}: the same record as row {first['row_number']} "
                f"({verdict.reason}); merged into it.")
            note = f"Row {first['row_number']}: row {later['row_number']} is the same record and was merged into it"
            primaries = first["payload"].get("primary_sector_codes") or []
            first["warnings"].append(note + (f"; sectors added: {', '.join(added)}" if added else "")
                                     + (f"; primary sectors: {', '.join(primaries)}" if primaries else "")
                                     + ".")
        elif verdict.outcome in (same_record.SAME, same_record.POSSIBLE) and right not in flagged:
            flagged.add(right)
            later["warnings"].append(
                f"Row {later['row_number']}: may be the same record as row "
                f"{live[left]['row_number']} ({verdict.reason}). Both are kept; Review decides.")
