# Database clean-up: main tables vs what the agent looks for — 24 Nov 2026

Read-only check of the shared Supabase database on 24 Nov 2026. Nothing was written.
"Active" = not merged and not rejected (745 organizations). Counts are live, not estimates.

How a verified map card reaches the database today:
agent card (`src/map_agent/entity_schemas.py`) → Data Feed template fields
(`src/map_agent/save.py`, `src/datafeed/contract.py`) → backend admission → tables.
So the three must line up: **agent field = template column = database column**.

Who does what: data changes go through the approved writers (Reject / decisions writer,
or a dry-run script Ismail runs). Column changes are Ismail's numbered migrations, after a
backup and a ledger entry (AGENTS.md rules 1–3).

---

## 1. Organizations (`organization` + `organization_details`)

| Field | Agent looks for | Template | Database column | Filled (of 745) | Action |
|---|---|---|---|---|---|
| Name | name | Official name | organization.name | 745 | — |
| Other names | other_names | Other names | organization.alt_names | **2** | Fill on next update; no backfill (never guess) |
| Website | website | Website | organization.website | 703 | 42 to look up or mark Not Found |
| Category | actor_type (12 categories) | Organization Category | organization.organization_category | 745 | 91 are "Aggregate…" / "synthetic UN body" → **Reject** |
| Category type | category_type (**required**) | Category Type | organization.category_type | **15** | Biggest gap: 730 lack it. Re-classify (enrichment agent, cost to state first) or show "Not classified" |
| Category note | category_note | Category note | organization.category_note | 13 | — |
| Description | description | Description | organization.description | 739 | Replace the 91 aggregate texts by rejecting them |
| Sector | sector | Sector + Additional sectors | organization_sector (separate table) | 700 | Show as a column through a view; fill the 45 missing |
| Topic | mapped_topic | Topic | organization_topic | 15 | — |
| City | location_city | City | organization.city | 717 | — |
| State | state | State | organization.state_code | 670 | 75 missing |
| Region | derived from state | Region | organization.region_code | 670 | Recompute from state, never typed |
| Country | country | Country | organization.country | 727 | Values are "USA", agent sends "United States" → one spelling. 48 active non-US → decision |
| Multi-location | multi_location | — | organization.is_multi_location | 15 | Add to template or drop from agent |
| Technical focus / approach / activities | primary_technical_focus, technical_approach, current_activities | yes | organization_details.* | ~720 | Mostly old imported text; keep |
| Funding | funding_summary | Funding **and** Funding signal | details.funding_summary + details.funding_signal | 715 / 43 | **Map save writes the agent's funding into "Funding signal", not "Funding"** → pick one |
| UM6P/OCP connection | um6p_ocp_status/detail/source | UM6P/OCP connection | details.um6p_ocp_connection | 44 | Keep status (found / not found) as well as the text |
| Category details | category_details (free labels) | ~50 fixed columns (University: …, Startup: …) | ~50 details columns | **0–20 each** | Agent invents labels; template has fixed ones → make agent use the template's fixed fields per category |
| Relationships | actor_relationships | Parent organization + Relationship | entity_edge | **0 organization links** (75 edges are all event "organizes") | Agent's parents never reach entity_edge; fix in save |
| Rankings, people, match explanation | yes | — | details columns, all **0** | 0 | Kept as map facts only; drop the empty columns or wire them |

`organization_details` has 83 columns; **about 35 are empty or under 5 rows.** These are
the category-specific columns for categories the agent has rarely saved.

## 2. Events (`event`)

| Field | Agent looks for | Template | Database column | Filled (of 359) | Action |
|---|---|---|---|---|---|
| Name | name | Event name | event.name | 359 | Merge repeated editions (HLPF ×11, UNGA week ×8+4, ECOSOC Youth ×6…) into one series + latest edition |
| Type | event_type | Event type (fixed list) | event.event_type | 245 | 12 free labels ("UN event", "Strategic event"…) → map to the list; 114 empty stay Not Found |
| Organizer | organizer | Organizer | event.sponsoring_orgs | 346 | **Organizer and Sponsors share one column** (the Beyond Africa host/sponsor bug) → separate `organizer` column |
| Start / end date | next_date, end_date | Start date, End date | start_date / end_date (+ old next_date) | 198 / **1** | Drop next_date after copying; end date almost never kept |
| Date status | date_status | — | event.date_status | 359 | Recompute from dates |
| Format | event_format | Format | **no column** | — | Add column |
| Venue / City / State / Country | location (one text) | 4 separate columns | event.location (one text) | 330 | **Split into venue, city, state_code, country, region_code** — this is why the record page lacks state and region |
| Sector | sector | Sector | event_sector | 87 | 272 events have no sector |
| Themes | thematic_focus | Themes | event.thematic_focus | 263 | — |
| Description | description | Description | event.description | 252 | — |
| Website | website | Official event URL | event.website | 264 | — |
| Registration URL | — | Registration URL | **no column** | — | Add column (agent could look for it) |
| Frequency | recurring_pattern (8 values) | Frequency (Annual / One-time / Recurring) | event.recurring_pattern | 93 | Save collapses "Every two years", "Quarterly"… to "Recurring" → keep the agent's 8 values |
| Attendance | expected_attendance | Expected attendance | event.expected_attendance | 10 | — |
| Audience | audience | — | **no column** | — | Add to template + column, or drop from agent |
| Access | — | Access | event.access_type | 31 | Agent doesn't look for it → add to agent or drop ("check Access", 23 Nov) |
| UM6P/OCP connection | um6p_ocp_* | — | **no column** | — | Add |
| Type column to remove from record page | — | — | — | — | UI (23 Nov) |

## 3. People (`person`)

Only 7 rows (the GHUS team, from an uploaded document). Agent and template ask for much more
than the table can hold:

| Field | Agent | Template | Database | Action |
|---|---|---|---|---|
| Full name / title | yes | First + Last name, Professional title | full_name, title | — |
| Organization | organization_name | Organization | organization_person (**empty table**) | The affiliation link is never written → fix |
| Department | (inside organization_name) | Department | no column | Add |
| Profile URL | profile_url | Official biography URL | person_discovery_profile (**empty**) | Add `profile_url` to person |
| Expertise | expertise | Expertise | person_discovery_profile (**empty**) | Add `expertise` to person |
| Work location | organization_location | City, State, Country | no column | Add |
| UM6P/OCP connection | um6p_ocp_* | **missing** (23 Nov) | no column | Add to template + column |
| Evidence year, work evidence | yes | — | — | Keep as facts |
| ORCID | — | ORCID | person.orcid | Fatima: not in the people template → confirm keep or drop |
| Email / phone | only if asked | — | email, tel_num | Keep, empty by default |

---

## 4. Proposed order

1. **Backup** (Ismail) and pull his 23 Nov commits.
2. **Data clean-up, no column change** (through the writers, dry-run first):
   reject 91 aggregate/synthetic organizations · country spelling "United States" ·
   decide on 48 non-US · merge repeated event editions · map event types to the list ·
   recompute region and date status · Marina's events and David's records → Pending.
3. **Migration (Ismail):** events get venue, city, state_code, country, region_code, format,
   registration_url, organizer, um6p_ocp; person gets department, profile_url, expertise,
   work location, um6p_ocp; organization sector shown as a view column. Fill the new event
   columns by splitting `location` where the text is clear; the rest stays Not Found.
4. **Code (Nouhaila, after a yes):** `save.py` writes funding to Funding, keeps the 8
   frequencies, sends parents to entity_edge and people affiliations to organization_person;
   the agent uses the template's fixed category-detail fields.
5. **Tidy:** move pipeline tables to a `pipeline` schema and reference lists to `reference`;
   drop empty `organization_details` columns only after a code search shows nothing uses them.
6. **Test** by pressing the buttons: Explore and Map → Verify → Directory record page shows
   every field; Data Feed template upload of one row per type.

## 5. Decisions needed

1. "Pending" = existing status `imported`, or a new status?
2. Non-US organizations (48 active): reject or park?
3. Past events (187): keep as history (needed for "latest edition") or hide from the Directory?
4. ORCID: keep or drop from the people template?
5. Event Audience and Access: add to both agent and template, or drop?
