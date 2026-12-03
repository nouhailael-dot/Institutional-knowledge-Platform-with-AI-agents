"""Generates the first migration of the new database from "Field definitions.docx".

Run from the repository root:
    textutil -convert txt "Field definitions.docx" -output ghus-backend/scripts/new_database/field_definitions_2026-12-03.txt
    python3 ghus-backend/scripts/new_database/make_001_records.py \
        ghus-backend/scripts/new_database/field_definitions_2026-12-03.txt \
        ghus-backend/migrations/proposed/new_database/001_records.sql

Every data field of the document becomes one column, carrying its definition as the
column's comment. The script stops if a field of the document has no column, or a
column names a field the document doesn't have.
"""
import re
import sys

TEXT = open(sys.argv[1], encoding="utf-8").read().splitlines()
OUT = sys.argv[2]
SCHEMA = "directory"

# (label in the document, column, type). Column names follow the names the code
# already uses for these fields where one exists.
ORG = [
    ("Name", "name", "text NOT NULL"),
    ("Other Names", "other_names", "text[]"),
    ("Website", "website", "text"),
    ("Description", "description", "text"),
    ("Category", "category", "text"),
    ("Category Type", "category_type", "text"),
    ("Classification Note", "classification_note", "text"),
    ("Primary Sector", "primary_sector", "text"),
    ("Other Sectors", "other_sectors", "text[]"),
    ("Topic", "topics", "text[]"),
    ("Parent Organization", "parent_organization", "text"),
    ("Operated By", "operated_by", "text"),
    ("City", "city", "text"),
    ("State", "state", "char(2)"),
    ("Region", "region", "text"),
    ("Country", "country", "text"),
    ("Multi-Location", "is_multi_location", "boolean"),
    ("Other Locations", "other_locations", "jsonb"),
    ("Source URLs", "source_urls", "jsonb"),
    ("Match Reason", "match_reason", "text"),
    ("Match Strength", "match_strength", "text CHECK (match_strength IN ('Strong', 'Moderate'))"),
    ("Current Activities", "current_activities", "jsonb"),
    ("Recent Activity", "recent_activity", "jsonb"),
    ("Funding Signal", "funding_signal", "jsonb"),
    ("Funding Summary", "funding_summary", "text"),
    ("Technical Focus", "technical_focus", "text"),
    ("Technical Approach", "technical_approach", "text"),
    ("International Connections", "international_connections", "jsonb"),
    ("UM6P/OCP Connection", "um6p_ocp_connection", "jsonb"),
    ("GHUS Notes", "ghus_notes", "text"),
    ("University: Relevant Academic Units and Programs", "academic_units_programs", "jsonb"),
    ("University: Public or Private", "institution_control", "text"),
    ("University: Institutional Designations", "institutional_designations", "text[]"),
    ("University: Rankings", "rankings", "jsonb"),
    ("Research Center: Center Type", "center_type", "text"),
    ("Research Center: Main Funders", "main_funders", "text[]"),
    ("National Lab: Sponsoring Agency", "sponsoring_agency", "text"),
    ("National Lab: National Designation", "national_designation", "text"),
    ("National Lab: Program Area", "lab_program_area", "jsonb"),
    ("Facility: Facility Type", "facility_type", "text"),
    ("Facility: Testing and Demonstration Capabilities", "testing_capabilities", "jsonb"),
    ("Hospital: Hospital Type", "hospital_type", "text"),
    ("Hospital: Hospital Scale", "hospital_scale", "jsonb"),
    ("Hospital: Academic Affiliation", "academic_affiliation", "text"),
    ("Hospital: Clinical and Research Focus", "clinical_research_focus", "jsonb"),
    ("Company: Public or Private", "company_public_private", "text"),
    ("Company: Company Size", "company_size", "jsonb"),
    ("Company: Relevant Products and Business Segments", "products_segments", "jsonb"),
    ("Company: US Operations", "us_operations", "jsonb"),
    ("Startup: Technology and Use Case", "technology_use_case", "text"),
    ("Startup: Founding Year", "founding_year", "smallint CHECK (founding_year BETWEEN 1800 AND 2100)"),
    ("Startup: Founding Location", "founding_location", "text"),
    ("Startup: Development Stage", "development_stage", "text"),
    ("Startup: TRL", "trl", "smallint CHECK (trl BETWEEN 1 AND 9)"),
    ("Startup: Funding Stage", "funding_stage", "text"),
    ("Startup: Commercial Validation", "commercial_validation", "jsonb"),
    ("Platform: What It Offers", "platform_offerings", "jsonb"),
    ("Platform: Scale", "platform_scale", "text"),
    ("Investor: Investment Sector Focus", "investment_sector_focus", "text[]"),
    ("Investor: Investment Stage Focus", "investment_stage_focus", "text[]"),
    ("Investor: Fund Size", "fund_size", "text"),
    ("Investor: Assets Under Management", "assets_under_management", "text"),
    ("Investor: Investment Thesis", "investment_thesis", "text"),
    ("Investor or Foundation: Geographic Focus", "geographic_focus", "text[]"),
    ("Government: Jurisdiction", "jurisdiction", "text"),
    ("Government: Relevant Mandates and Programs", "mandates_programs", "jsonb"),
    ("Government: Funding Programs", "government_funding_programs", "jsonb"),
    ("Foundation: Mission", "foundation_mission", "text"),
    ("Foundation: Grant Programs and Priorities", "grant_programs", "jsonb"),
    ("Foundation or Association: Financial Scale", "financial_scale", "jsonb"),
    ("Foundation or Association: Tax-Exempt Status", "tax_exempt_status", "text"),
    ("Association: Network Scope", "network_scope", "text"),
    ("Association: Member Types", "member_types", "jsonb"),
    ("Association: Active Initiatives and Working Groups", "initiatives_working_groups", "jsonb"),
    ("Association: Members", "named_members", "jsonb"),
]
EVENT = [
    ("Name", "name", "text NOT NULL"),
    ("Event type", "event_type", "text CHECK (event_type IN ('Conference', 'Summit', 'Workshop', "
     "'Forum', 'Symposium', 'Expo', 'Webinar', 'Hackathon', 'Training'))"),
    ("Description", "description", "text"),
    ("Sector", "sectors", "text[]"),
    ("Topic", "topics", "text[]"),
    ("Start date", "start_date", "date"),
    ("End date", "end_date", "date"),
    ("Event status", "event_status", "text CHECK (event_status IN ('Scheduled', 'Postponed', "
     "'Cancelled', 'Unannounced', 'Completed'))"),
    ("Frequency", "frequency", "text CHECK (frequency IN ('One-time', 'Annual', 'Every two years', "
     "'Twice a year', 'Quarterly', 'Monthly', 'Irregular'))"),
    ("Format", "event_format", "text CHECK (event_format IN ('In person', 'Online', 'Hybrid'))"),
    ("Venue", "venue", "text"),
    ("City", "city", "text"),
    ("State", "state", "char(2)"),
    ("Country", "country", "text"),
    ("Website", "website", "text"),
    ("Registration link", "registration_url", "text"),
    ("Registration deadline", "registration_deadline", "date"),
    ("Access", "access_type", "text[] CHECK (access_type <@ ARRAY['Open registration', "
     "'Members only', 'Invitation only', 'Paid', 'Free'])"),
    ("Attendance", "attendance", "jsonb"),
    ("Audience", "audience", "text"),
    ("Organizer", "organizers", "text[]"),
    ("UM6P/OCP connection", "um6p_ocp_connection", "jsonb"),
    ("Other editions", "other_editions", "jsonb"),
    ("Sponsors", "sponsors", "text[]"),
    ("Participating organizations", "participating_organizations", "text[]"),
    ("Speakers", "speakers", "jsonb"),
    ("Agenda", "agenda", "jsonb"),
]
PERSON = [
    ("Full name", "full_name", "text NOT NULL"),
    ("Title", "title", "text"),
    ("Organization", "organization", "text"),
    ("City", "city", "text"),
    ("State", "state", "char(2)"),
    ("Country", "country", "text"),
    ("Last confirmed at organization", "last_confirmed_year",
     "smallint CHECK (last_confirmed_year BETWEEN 1900 AND 2100)"),
    ("Sector", "sectors", "text[]"),
    ("Topic", "topics", "text[]"),
    ("Bio", "bio", "text"),
    ("Relevant work", "relevant_work", "jsonb"),
    ("Public profile", "public_profile_url", "text"),
    ("LinkedIn", "linkedin_url", "text"),
    ("UM6P/OCP connection", "um6p_ocp_connection", "jsonb"),
    ("Teaching or applied experience", "applied_experience", "jsonb"),
    ("International / Africa activity", "international_activity", "jsonb"),
    ("Email", "email", "text"),
    ("Phone", "phone", "text"),
]

# Columns the platform needs that are not data fields: (column, type, why).
UM6P_STATUS = ("um6p_ocp_status", "text NOT NULL DEFAULT 'Not yet checked' CHECK (um6p_ocp_status IN "
               "('Found', 'Not found so far', 'Not yet checked'))",
               "Platform: the three states of the UM6P/OCP check (Architecture V2 5.5). The details "
               "of a connection found are in um6p_ocp_connection.")
CITY_ID = ("city_id", "integer",
           "Platform: the city's row in the US city list when the city is found there (one "
           "spelling for the city filter, coordinates for hub distances). Empty outside the US, or "
           "when the city is not on the list or is ambiguous. Linked once the city list is built.")
ORG_EXTRA = [
    ("website_domain", "text", "Platform: the website's domain (e.g. arizona.edu), for the duplicate check."),
    CITY_ID, UM6P_STATUS,
]
EVENT_EXTRA = [
    ("start_date_precision", "text NOT NULL DEFAULT 'day' CHECK (start_date_precision IN "
     "('day', 'month', 'year'))",
     "Platform: how much of start_date the source gave, so 06/2027 or 2027 is stored without "
     "inventing a day (start_date then holds the first day of that month or year)."),
    ("registration_deadline_precision", "text NOT NULL DEFAULT 'day' CHECK "
     "(registration_deadline_precision IN ('day', 'month', 'year'))",
     "Platform: the same for the registration deadline."),
    CITY_ID, UM6P_STATUS,
    ("ghus_attended", "boolean", "GHUS event notes (Architecture V2 5.4), written by people only: did anyone from GHUS attend?"),
    ("ghus_attendees", "text", "GHUS event notes: who attended."),
    ("ghus_presented", "boolean", "GHUS event notes: did GHUS speak or present at it?"),
    ("ghus_recommend", "text", "GHUS event notes: do we recommend attending again?"),
]
PERSON_EXTRA = [CITY_ID, UM6P_STATUS]


def definitions(start, end):
    """{label: definition} for the document's lines between two section headings."""
    lines = TEXT[TEXT.index(start) + 1: TEXT.index(end) if end else len(TEXT)]
    return lines


def find(lines, label):
    hits = [l for l in lines if l.startswith(label + ": ")]
    if len(hits) != 1:
        sys.exit(f"'{label}': {len(hits)} lines in the document")
    return hits[0][len(label) + 2:].strip()


def check(lines, fields, kind):
    labels = {f[0] for f in fields}
    doc = []
    for l in lines:
        if ": " not in l:
            continue  # a section heading
        for label in sorted(labels, key=len, reverse=True):
            if l.startswith(label + ": "):
                doc.append(label)
                break
        else:
            sys.exit(f"{kind}: no column for the document's line '{l[:60]}'")
    if sorted(doc) != sorted(labels):
        sys.exit(f"{kind}: columns and document differ: {set(labels) ^ set(doc)}")


def q(text):
    return "'" + text.replace("'", "''") + "'"


def table(name, record_type, fields, extra, lines):
    check(lines, fields, name)
    cols = [f"    record_id uuid PRIMARY KEY,",
            f"    record_type text NOT NULL DEFAULT '{record_type}' CHECK (record_type = '{record_type}'),"]
    cols += [f"    {c} {t}," for _, c, t in fields]
    cols += [f"    {c} {t}," for c, t, _ in extra]
    cols.append(f"    FOREIGN KEY (record_id, record_type) REFERENCES {SCHEMA}.record (record_id, record_type)")
    out = [f"CREATE TABLE {SCHEMA}.{name} (", *cols, ");", ""]
    out.append(f"COMMENT ON TABLE {SCHEMA}.{name} IS {q(f'One row per {record_type}: one column per data field of Field definitions.docx, plus the columns the platform needs. Shared columns (status, owner, dates) are in record.')};")
    for label, c, _ in fields:
        out.append(f"COMMENT ON COLUMN {SCHEMA}.{name}.{c} IS {q(label + ': ' + find(lines, label))};")
    for c, _, why in extra:
        out.append(f"COMMENT ON COLUMN {SCHEMA}.{name}.{c} IS {q(why)};")
    return out


org_lines = definitions("Organizations", "Events")
event_lines = definitions("Events", "People")
person_lines = definitions("People", None)

sql = [
    "-- New database, migration 001: the records (organizations, events, people).",
    "-- Generated from \"Field definitions.docx\" (3 Dec 2026): every data field is a column,",
    "-- and its definition is the column's comment. Applied to the local copy first.",
    "-- Rollback: rollback/001_records.sql.",
    "",
    "BEGIN;",
    "",
    f"CREATE SCHEMA IF NOT EXISTS {SCHEMA};",
    f"COMMENT ON SCHEMA {SCHEMA} IS 'COMPASS new database (design: docs/DATABASE_NEW_DESIGN.md).';",
    "",
    "-- What every record has, whatever its type. The record tables share its id.",
    f"CREATE TABLE {SCHEMA}.record (",
    "    record_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),",
    "    record_type text NOT NULL CHECK (record_type IN ('organization', 'event', 'person', 'hub')),",
    "    name text NOT NULL,",
    "    status text NOT NULL DEFAULT 'Pending review' CHECK (status IN ('Imported', 'Pending review', "
    "'Parked', 'Verified', 'Rejected', 'Proposed', 'Approved')),",
    "    origin text NOT NULL CHECK (origin IN ('Explore and Map', 'Data Feed', 'Updating agent', "
    "'Manual', 'Imported')),",
    "    owner_user_id uuid,",
    "    created_at timestamptz NOT NULL DEFAULT now(),",
    "    created_by uuid,",
    "    updated_at timestamptz NOT NULL DEFAULT now(),",
    "    deleted_at timestamptz,",
    "    deleted_by uuid,",
    "    purge_after timestamptz,",
    f"    merged_into uuid REFERENCES {SCHEMA}.record (record_id),",
    "    UNIQUE (record_id, record_type),",
    "    CHECK (merged_into IS NULL OR merged_into <> record_id),",
    "    CHECK ((deleted_at IS NULL) = (deleted_by IS NULL))",
    ");",
    "",
    f"COMMENT ON TABLE {SCHEMA}.record IS 'One row per organization, event, person and hub: what every record shares (status, owner, origin, dates, deletion, merge).';",
    f"COMMENT ON COLUMN {SCHEMA}.record.name IS 'The record''s display name (its Name or Full name), for lists and search.';",
    f"COMMENT ON COLUMN {SCHEMA}.record.status IS 'Imported, Pending review, Parked, Verified, Rejected; for a hub Proposed, Approved, Rejected. Only a person sets Verified or Rejected (rule added with the safety rules).';",
    f"COMMENT ON COLUMN {SCHEMA}.record.origin IS 'Where the record came from.';",
    f"COMMENT ON COLUMN {SCHEMA}.record.owner_user_id IS 'The account that brought it in (Monitor and Review show a person''s own). Linked once the accounts table is built.';",
    f"COMMENT ON COLUMN {SCHEMA}.record.purge_after IS 'Set by Delete: the purge job empties the record after this date unless it is restored.';",
    f"COMMENT ON COLUMN {SCHEMA}.record.merged_into IS 'The record this one was merged into (a duplicate).';",
    "",
    *table("organization", "organization", ORG, ORG_EXTRA, org_lines), "",
    *table("event", "event", EVENT, EVENT_EXTRA, event_lines), "",
    *table("person", "person", PERSON, PERSON_EXTRA, person_lines), "",
    "-- The checks the data fields set on their values.",
    f"ALTER TABLE {SCHEMA}.event ADD CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date);",
    f"ALTER TABLE {SCHEMA}.organization ADD CHECK (state IS NULL OR state ~ '^[A-Z]{{2}}$');",
    f"ALTER TABLE {SCHEMA}.event ADD CHECK (state IS NULL OR state ~ '^[A-Z]{{2}}$');",
    f"ALTER TABLE {SCHEMA}.person ADD CHECK (state IS NULL OR state ~ '^[A-Z]{{2}}$');",
    *[f"ALTER TABLE {SCHEMA}.{t} ADD CHECK (country IS NULL OR country NOT IN ('USA', 'US', 'U.S.', 'UK', 'United States of America'));"
      for t in ("organization", "event", "person")],
    "",
    "-- Indexes for the Directory's lists, filters and the duplicate check.",
    f"CREATE INDEX record_type_status_idx ON {SCHEMA}.record (record_type, status) WHERE deleted_at IS NULL;",
    f"CREATE INDEX record_owner_idx ON {SCHEMA}.record (owner_user_id);",
    f"CREATE INDEX record_name_idx ON {SCHEMA}.record (lower(name));",
    f"CREATE INDEX organization_domain_idx ON {SCHEMA}.organization (website_domain);",
    f"CREATE INDEX organization_category_idx ON {SCHEMA}.organization (category, category_type);",
    f"CREATE INDEX organization_place_idx ON {SCHEMA}.organization (state, city);",
    f"CREATE INDEX organization_sector_idx ON {SCHEMA}.organization (primary_sector);",
    f"CREATE INDEX organization_other_sectors_idx ON {SCHEMA}.organization USING gin (other_sectors);",
    f"CREATE INDEX organization_topics_idx ON {SCHEMA}.organization USING gin (topics);",
    f"CREATE INDEX event_dates_idx ON {SCHEMA}.event (start_date);",
    f"CREATE INDEX event_place_idx ON {SCHEMA}.event (state, city);",
    f"CREATE INDEX event_sectors_idx ON {SCHEMA}.event USING gin (sectors);",
    f"CREATE INDEX event_topics_idx ON {SCHEMA}.event USING gin (topics);",
    f"CREATE INDEX person_place_idx ON {SCHEMA}.person (state, city);",
    f"CREATE INDEX person_sectors_idx ON {SCHEMA}.person USING gin (sectors);",
    f"CREATE INDEX person_topics_idx ON {SCHEMA}.person USING gin (topics);",
    f"CREATE INDEX person_organization_idx ON {SCHEMA}.person (lower(organization));",
    "",
    "COMMIT;",
    "",
]
open(OUT, "w", encoding="utf-8").write("\n".join(sql))
print(OUT, len(ORG), len(EVENT), len(PERSON))
