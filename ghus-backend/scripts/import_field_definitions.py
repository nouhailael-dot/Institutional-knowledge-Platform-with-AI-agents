"""Bring the GHUS field definitions document into the code (GHUS, 2 Dec 2026).

    python -m scripts.import_field_definitions "C:/Users/.../Field definitions.xlsx"

The document (sheets Organizations, Organizations - Deep pull, Events, People;
columns Field, Name in DB, Definition) is the single source of what each field
must hold. This script copies it, unchanged, into
``agents/collection/definitions/field_definitions.json`` - with the file's name,
SHA-256 and the date it was imported - so the agents read exactly the approved
wording, and a new version of the document is one re-run away. Nothing is
inferred: a row is copied as written; section rows set the category of the rows
under them.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "agents" / "collection" / "definitions" / "field_definitions.json"

# The document's category headings, as the platform's category codes.
CATEGORY_CODES = {
    "University / Academic Institution": "university_academic",
    "Research Center / Institute / Laboratory": "research_center",
    "National Laboratory": "national_laboratory",
    "Applied Research Facility / Testbed / Field Site": "applied_facility",
    "Hospital / Clinical System / Medical Center": "hospital_clinical",
    "Company / Corporate Organization": "company",
    "Startup / Emerging Technology Company": "startup",
    "Innovation & Entrepreneurship (E&I) Platform": "innovation_platform",
    "Investor / Funding Platform": "investor",
    "Government Agency / Public Authority": "government",
    "Foundation / Nonprofit": "foundation_nonprofit",
    "Association / Consortium / Network": "association_network",
}
SHEETS = {
    "Organizations": ("actor", "light"),
    "Organizations - Deep pull": ("actor", "deep"),
    "Events": ("event", "light"),
    "People": ("person", "light"),
}


def _text(value) -> str:
    return " ".join(str(value or "").split())


def read_document(path: Path) -> dict:
    from openpyxl import load_workbook

    workbook = load_workbook(path, read_only=True, data_only=True)
    missing = [name for name in SHEETS if name not in workbook.sheetnames]
    if missing:
        raise SystemExit(f"The document has no sheet {missing}: nothing was imported.")
    fields, notes = [], []
    for sheet, (record_type, layer) in SHEETS.items():
        section, category = "", "*"
        for row in workbook[sheet].iter_rows(values_only=True):
            cells = [_text(v) for v in row if _text(v)]
            if not cells or cells[0] == "Field":
                continue
            if len(cells) == 1:                      # a section heading
                section = cells[0]
                category = CATEGORY_CODES.get(section, "*")
                continue
            label, key, definition = (cells + ["", ""])[:3]
            if key in ("-", ""):
                # Guidance for a whole section ("All deep pull fields", "Not: ...").
                notes.append({"record_type": record_type, "layer": layer, "category": category,
                              "section": section, "label": label, "text": definition})
                continue
            fields.append({"record_type": record_type, "layer": layer, "category": category,
                           "section": section, "label": label, "doc_key": key,
                           "definition": definition})
    return {"fields": fields, "notes": notes}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("document", help="the Field definitions .xlsx")
    parser.add_argument("--out", default=str(OUT))
    args = parser.parse_args(argv)
    path = Path(args.document)
    content = read_document(path)
    content = {
        "source_file": path.name,
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "imported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        **content,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(content, indent=1, ensure_ascii=False) + "\n", encoding="utf-8",
                   newline="\n")
    counts: dict[str, int] = {}
    for f in content["fields"]:
        counts[f"{f['record_type']}/{f['layer']}"] = counts.get(f"{f['record_type']}/{f['layer']}", 0) + 1
    print(json.dumps({"written": str(out), "fields": counts, "notes": len(content["notes"])}))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
