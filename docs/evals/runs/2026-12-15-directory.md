# Eval run: Ecosystem Directory, 15 Dec 2026

- **Branch and commit:** `new-database` at `cd0bb5d`
- **Database:** local `ghus_v2_eval_test`, rebuilt and seeded by `scripts/seed_eval_directory.py` (15 records)
- **Server:** `compass-eval`, port 8043, no AI keys, no signed-in account
- **Checked:** every line of `docs/evals/directory.md`, plus `docs/evals/QUALITY_RULES.md`

**Result: 49 pass, 6 fail, 3 couldn't check** (58 lines).

## Failures

| ID | What happened | Evidence |
|---|---|---|
| O1 | **A Moroccan organization is listed under Country = USA.** The page knows only 11 foreign countries (`_CLEAN_COUNTRIES` in `src/browse.py`); any other becomes "no country", and since 14 Dec a record with no country stays in the USA list | "Eval Casablanca Phosphate Institute" in the USA list, Country column empty, State and Region "—" |
| O4 | **Morocco can't be chosen in the Country filter.** Same cause | Country options: All, USA |
| R11 | **"Where This Record Comes From" says "Imported from the Phase 1 map"** for a record saved by hand today. Every Manual or Data Feed record gets the label Imported, and the box turns that into a false sentence (quality rule Q4) | "Eval Desert Water University": "Imported from the Phase 1 map … Verified 12/15/2026 by Eval Tester" |
| P2 | **People's Sector filter lists topics, not sectors** | Options: irrigation, soil health, water reuse; "Water" can't be chosen |
| P4 | **A person's page shows topics as sector tags and the sector under Expertise.** `src/browse.py` `load_people` passes `topics` as the page's sectors and `sectors` as its expertise. Location shows the state only, not the city | "Eval Ana Ruiz": tags "irrigation, water reuse"; Expertise "Water"; Location "Arizona" (city Tucson saved) |
| L8 | **"Back to results" clears the search and filters** | Searched "Eval Desert", opened a record, Back: search empty, 6 rows instead of 2 |

## All lines

| ID | Result | Evidence |
|---|---|---|
| L1 | Pass | Four tabs open; `/api/browse/*` all 200 |
| L2 | Pass | "Eval Desert" → 2 rows |
| L3 | Pass | Counts match rows (10, 2, 0, 3) |
| L4 | Pass | Parked → Eval Parked Org; Pending Review → Irrigation Lab, No Country Startup; no Deleted option |
| L5 | Pass | Only option "Imported" (see quality note on the label) |
| L6 | Pass | "No organizations match these filters. Try widening them." |
| L7 | Pass | `organizations.csv`: header Organization, Source, Status, Category…; exactly the 2 shown rows |
| L8 | **Fail** | See above |
| L9 | Pass | Box named all 3; 3 × `/remove` 200; "3 organizations were deleted."; database: Rejected + "Remove from directory" by the eval account |
| L10 | Pass | Select all 10 → 10 selected; new search → 0 selected |
| L11 | Couldn't check | Needs accounts |
| O1 | **Fail** | See above |
| O2 | Pass | No Country Startup listed under USA |
| O3 | Pass | No Category Center listed, Category "—" |
| O4 | **Fail** | See above |
| O5 | Pass | City disabled with "Choose a state first"; Arizona → 465 cities incl. Tucson; Tucson → the university; clearing State clears City |
| O6 | Pass | Agriculture → Field Station only |
| O7 | Pass | University → Field Station and University |
| O8 | Pass | Columns as listed; Owner "Not recorded" for every row (accounts, see notes) |
| R1 | Pass | Name, Imported, Verified, category and Water tags |
| R2 | Pass | "Tucson · Arizona", "Mountain West / Rocky Mountain · USA" |
| R3 | Pass | Description, Current Activities, Technical Focus, Funding, Other Names EDWU, Website (new tab, noopener) |
| R4 | Pass | GHUS Notes section |
| R5 | Pass | Agriculture box → Field Station; its name opens its page |
| R6 | Pass | Eval Ana Ruiz · Director (role from the link), Eval Ben Okoro · Extension Agent (typed organization) |
| R7 | Pass | Organizes Eval Water Summit 2027 (05/04/2027); opens the event in the Events tab |
| R8 | Pass | Count 4 = 1 unit + 1 event + 2 people |
| R9 | Pass | Field Station: "Unit of Eval Desert Water University", clickable, back to the university |
| R10 | Pass | "Unit of Eval Missing Parent University · not in the Directory yet", plain text, count 0 |
| R11 | **Fail** | See above |
| R12 | Pass | No Category Center: no Connections section |
| B1 | Pass | Verified: Edit, Delete. Pending Review: Verify, Park, Edit, Delete. Parked: Verify, Edit, Delete. Pending event: Verify, Park, Edit |
| B2 | Pass | Irrigation Lab: `/verify` 200; Verified; decision Verify by the eval account; message names it |
| B3 | Pass | Cancel: nothing saved, buttons back |
| B4 | Pass | No Country Startup: `/park` 200; Parked; decision Park, reason "Eval reason" |
| B5 | Pass | "2 changes not saved yet"; `/edit` 200; page shows Tempe and the note; row city Tempe; decision Edit "Changed: city, ghus_notes" |
| B6 | Pass | Save disabled with no change; "Change a box, then Save…" |
| B7 | Pass | Reset → Tucson, count gone |
| B8 | Pass | Hubs, Sector, Status, Source, Owner read only (see quality note on the Status hint) |
| B9 | Pass | No, keep closes; Yes → `/remove` 200; "Eval Parked Org was deleted from the Directory."; leaves the list |
| B10 | Couldn't check | No Delete on events and people without accounts, as designed |
| E1 | Pass | Summit 2027, Undated Forum, Workshop 2025 |
| E2 | Pass | "… 2 of 3 events have a date." |
| E3 | Pass | "05/04/2027 – 05/06/2027"; "03/10/2025 past"; undated "—" |
| E4 | Pass | From 01/01/2026 → Summit only; cleared → all 3 |
| E5 | Pass | Arizona → Summit and Workshop; Phoenix → Summit |
| E6 | Pass | Dates, Location, Region, Frequency Annual, Topic, Website |
| E7 | Pass | Organizer clickable; Sponsors "Eval Unknown Sponsor" as text; Eval Ana Ruiz · Speaker |
| P1 | Pass | Both people, Title, Organization, Location |
| P2 | **Fail** | See above |
| P3 | Pass | California → Ben Okoro |
| P4 | **Fail** | See above |
| P5 | Pass | Affiliated with the university (clickable); Eval Water Summit 2027 · Speaker, 05/04/2027 |
| H1 | Pass | "No hubs in the database yet."; `/api/browse/hubs` 200 |
| H2 | Couldn't check | No hubs can be seeded |
| W1 | Pass | Every `/api/browse/*` request 200; the only errors are Monitor's `/api/discovery/*` 503 and `/api/auth/me` 404 (not on the new database yet) |
| W2 | Pass | 375 px: no sideways scroll on the list or a record page; buttons reachable; the menu bar scrolls in its own strip |
| W3 | See quality findings | |

## Quality findings (not failures of a line)

| Rule | Finding |
|---|---|
| Q13 | The Edit form says the status is "changed in Review Results, or with Delete", but Verify and Park on the page now change it too |
| Q7 | The country reads "USA" in lists and the Region strip but "United States" in an event's Location |
| Q10 | Connections shows **0** when its only line is a parent not in the Directory (by design: text isn't counted; reads oddly) |
| – | An event's page shows neither its sector nor its event type (Conference), though both are saved |
| – | Source label "Imported" for records saved by hand or through Data Feed (already on the checklist, 4 Dec: the page shows two origin labels) |
| – | Owner "Not recorded" everywhere, though the writer records each record's owner (accounts work) |

## Couldn't check

- **Needs accounts:** L11 My Records, B10 Delete for events and people (and saved filters).
- **No data:** H2 hubs (the writer makes no hubs).

## Re-run after the fixes (same day)

The six failures were fixed and their lines run again on a freshly seeded eval database:
**all six pass**, and so do their neighbours (O2, P1, P3, R1).

| ID | Now |
|---|---|
| O1 | Casablanca no longer in the USA list; No Country Startup still is (O2) |
| O4 | Country options: All, Morocco, USA; Morocco → Casablanca, State, Region and Hub hidden |
| R11 | "Added by hand in Compass" (from the record's own origin word, Manual) |
| P2 | Sector options: Agriculture, Water; Water → Ana Ruiz; Agriculture → Ben Okoro |
| P4 | Tag "Water"; Expertise "irrigation, water reuse"; Location "Tucson, Arizona" |
| L8 | Back keeps "Eval Desert" and its 2 rows (each list remembers its search and filters while the page is open) |

Still open from this run: the quality findings above (Status hint, event sector and type, USA vs United States, Connections 0).
