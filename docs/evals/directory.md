# Eval: Ecosystem Directory

The features of the Ecosystem Directory page and what "works" means for each. The
page-eval skill (`.claude/skills/page-eval/SKILL.md`) goes through every line; the
quality rules every screen must meet are in `docs/evals/QUALITY_RULES.md`.

Keep this list current: a commit that adds or changes a Directory feature updates its
line here in the same commit.

## Setup

- Database: the local eval database `ghus_v2_eval_test`, rebuilt and seeded on every run:
  `.venv/bin/python -m scripts.seed_eval_directory --rebuild`. Never the new Supabase
  project, the live database or the local copy.
- Server: `compass-eval` in `.claude/launch.json` (port 8043, no AI keys, so nothing costs money).
- Account: the server acts as the eval account (admin) for the writer, but the page has
  no signed-in account (`/api/auth/me` is 404 locally). So the page runs **without
  accounts**: My Records, saved filters, and Delete for events and people are checked as
  "couldn't check (needs accounts)" until sign-in works on the new database.
- Data: 15 records named "Eval …" (see the seed script). Search "Eval" to see them all.
- Hubs: none can be seeded (the writer makes no hubs); the Hubs tab is checked for its
  empty state only.

## How to record a result

Each line gets **Pass**, **Fail** or **Couldn't check**, with evidence: what was clicked,
the server's answer (status code), the database row when the feature writes, and what
the screen showed. A Fail also goes into `docs/CHECKLIST.md`, dated, owner N.

## Features

### A. Every list (Organizations, People, Events, Hubs)

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| L1 | Tabs | Click Organizations, Hubs, People, Events | Each opens its list; no console error |
| L2 | Search | Type "Eval Desert" | Only matching rows; count line matches the rows |
| L3 | Count line | Any filter | "N organizations shown" equals the rows in the table (singular for 1) |
| L4 | Status filter | Choose Parked, then Pending Review | Only those statuses; options never include Deleted |
| L5 | Source filter | Choose each option | Rows match; option names are the page's own labels |
| L6 | No match | Search "zzzz" | "No organizations match these filters. Try widening them." |
| L7 | Export | Click Export with "Eval" searched | A CSV of exactly the shown rows: name, Source, Status, then the columns |
| L8 | Open a record | Click a row | Its page opens; "← Back to results" returns to the list with the search kept |
| L9 | Select and bulk Delete | Select, tick the 3 "Eval Delete Me" rows, Delete, confirm | The box names all 3; after Yes all 3 leave the list; message says 3 were deleted |
| L10 | Select all | Select, Select all N | Ticks exactly the shown rows; a new search clears the ticks |
| L11 | My Records | Click it | Disabled without accounts, with its tooltip (couldn't check further) |

### B. Organizations list

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| O1 | Country starts on USA | Open the tab | Country = USA; "Eval Casablanca Phosphate Institute" not shown |
| O2 | No country stays listed | Search "Eval No Country" | Shown under USA (decided 14 Dec) |
| O3 | No category listed | Search "Eval No Category" | Shown; Category column shows the empty mark |
| O4 | Non-US country | Country = Morocco | Casablanca shown; State, Region and Hub filters and columns hidden |
| O5 | State, then City | State = Arizona, City list | City disabled until a state is chosen ("Choose a state first"); then the state's cities |
| O6 | Sector filter | Sector = Agriculture | "Eval Desert Field Station" shown, the university not |
| O7 | Category filter | Category = University / Academic Institution | Only those |
| O8 | Columns | Look at the Eval rows | Category short form, Sector (first +N), City, State, Region, Country, Hub, Owner |

### C. An organization's page

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| R1 | Header | Open "Eval Desert Water University" | Name, source and status tags, category and sector tags |
| R2 | Grey strip | Same | Location "Tucson · Arizona", Region, Category Type only when known |
| R3 | Facts | Same | Description, Current Activities, Technical Focus, Funding, Other Names (EDWU), Website opening a new tab |
| R4 | GHUS Notes | Same | Shown as its own section |
| R5 | Connections: units | Same | "Units, by sector" box for Agriculture with "Eval Desert Field Station"; its name opens that page |
| R6 | Connections: people | Same | "Eval Ana Ruiz · Director" (the role on her link) and "Eval Ben Okoro · Extension Agent" (typed organization, his title) |
| R7 | Connections: events | Same | Organizes "Eval Water Summit 2027" with its date |
| R8 | Connections count | Same | The number counts linked records only |
| R9 | Unit's parent | Open "Eval Desert Field Station" | Connections: "Unit of Eval Desert Water University", clickable |
| R10 | Unlinked parent | Open "Eval Irrigation Lab" | "Unit of Eval Missing Parent University · not in the Directory yet", not clickable, not counted |
| R11 | Where This Record Comes From | Open the box | Source, the source link, and who verified it and when |
| R12 | Nothing linked | Open "Eval No Category Center" | No Connections section at all |
| R13 | After following a link | Open "Eval Desert Field Station", click "Eval Desert Water University" under Connections, go back to the list, open another record and Delete it | Back on the list with the message naming the deleted record; the linked record does not open again |

### D. Buttons on a record

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| B1 | Which buttons | Verified / Pending Review / Parked records | Verified: Edit, Delete. Pending Review: Verify, Park, Edit, Delete. Parked: Verify, Edit, Delete |
| B2 | Verify | "Eval Irrigation Lab" → Verify → Yes | 200; record Verified; decision Verify by the eval account; message names the record; Verify button gone |
| B3 | Verify, cancel | Verify → Cancel | Nothing saved; buttons back |
| B4 | Park | "Eval No Country Startup" → Park, reason "Eval reason" → Yes | 200; record Parked; decision Park with the reason; Park button gone |
| B5 | Edit and save | "Eval Desert Water University" → Edit, City "Tempe", GHUS Notes changed → Save | "2 changes not saved yet" before; 200; page shows Tempe and the new note; database row changed; decision Edit |
| B6 | Edit, nothing changed | Edit → Save without a change | Save disabled; "Change a box, then Save" |
| B7 | Edit, Reset | Change a box → Reset | Back to the saved values; count gone |
| B8 | Edit, read-only boxes | Edit | Hubs, Sector, Status, Source, Owner read only, with the "changed in Review Results, or with Delete" hint |
| B9 | Delete | "Eval Parked Org" → Delete → No, keep; then Delete → Yes | No, keep closes; Yes: 200, leaves the list, message names it |
| B10 | Delete events and people | An event's page | Without accounts: no Delete button (couldn't check further) |

### E. Events

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| E1 | Order | Search "Eval" on Events | Upcoming first (Summit 2027), then undated (Forum), then past (Workshop 2025) |
| E2 | Note line | Same | "Upcoming events first, then those without a date, then past ones. N of M events have a date." |
| E3 | Dates column | Same | US style ("May 4–6, 2027" or the page's own form); past ones tagged "past"; undated shows the empty mark |
| E4 | From / To | From = 2026-01-01 | Only events ending on or after it |
| E5 | State and City | State = Arizona | Summit and Workshop; City list is Arizona's |
| E6 | Event page | Open "Eval Water Summit 2027" | Dates strip, Location, Region, Frequency Annual, Website, Topic |
| E7 | Event connections | Same | Organizer "Eval Desert Water University" (clickable); Sponsors "Eval Unknown Sponsor" as text; People: Eval Ana Ruiz · Speaker |

### F. People

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| P1 | List | Search "Eval" on People | Both people; Title, Organization, Location columns |
| P2 | Sector filter | Sector = Water | Eval Ana Ruiz only |
| P3 | State filter | State = California | Eval Ben Okoro only |
| P4 | Person page | Open "Eval Ana Ruiz" | Title, Organization, Location strip; Profile link (new tab); topics as tags |
| P5 | Person connections | Same | Affiliated with "Eval Desert Water University" (clickable); Events: Eval Water Summit 2027 · Speaker, with its date |

### G. Hubs

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| H1 | Empty state | Open Hubs | "No hubs in the database yet."; no console error |
| H2 | Hub page, filters | – | Couldn't check (no hubs can be seeded) |

### H. Whole page

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| W1 | Console | After every step | No error from a Directory request (`/api/browse/*`); others listed apart |
| W2 | Phone width | 375 px, list and one record page | No sideways scroll; buttons reachable; table scrolls inside its card |
| W3 | Quality rules | Every screen | `docs/evals/QUALITY_RULES.md` |
