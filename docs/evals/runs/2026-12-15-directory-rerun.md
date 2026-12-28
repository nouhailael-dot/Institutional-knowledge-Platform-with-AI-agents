# Eval run: Ecosystem Directory, 15 Dec 2026 (second run)

- **Branch and commit:** `new-database` at `c9a9e98` (after the Directory fixes `8f231e9` and the Explore and Map fixes `c9a9e98`, which share the page)
- **Database:** local `ghus_v2_eval_test`, rebuilt and seeded by `scripts/seed_eval_directory.py --rebuild`
- **Server:** `compass-eval`, port 8043, no AI keys, no signed-in account
- **Checked:** every line of `docs/evals/directory.md` (now 59, with R13 added in this run), plus `docs/evals/QUALITY_RULES.md`

**Result: 55 pass, 1 fail, 3 couldn't check.** The six failures of the first run all pass.

## Failure

| ID | What happened | Evidence |
|---|---|---|
| R13 (new) | **After following a Connections link, every later Verify, Park, Edit or Delete in that tab re-opens the linked record, and the success message is never seen.** A link sets the tab's "focus" record (the Dashboard uses the same to open one record); the tab applies it again each time its list reloads (`useFocus` in `frontend/index.html` runs on every new list) | Control: Delete "Eval No Category Center" → back on the list, "Eval No Category Center was deleted from the Directory." After one Connections link (Field Station → University): Delete "Eval Irrigation Lab" → the University's page opens, no message. The delete itself was saved (`/remove` 200) |

## All lines

| ID | Result | Evidence |
|---|---|---|
| L1 | Pass | Four tabs open; every `/api/browse/*` 200 |
| L2 | Pass | "Eval Desert" → 2 rows, "2 organizations shown" |
| L3 | Pass | Counts match rows |
| L4 | Pass | Parked → Eval Parked Org; Pending Review → Irrigation Lab, No Country Startup; no Deleted option |
| L5 | Pass | Only "Imported" (see notes) |
| L6 | Pass | "No organizations match these filters. Try widening them." |
| L7 | Pass | `organizations.csv`: header and exactly the 2 shown rows |
| L8 | Pass | Back keeps "Eval Desert" and its 2 rows (fixed this morning) |
| L9 | Pass | Box names all 3; 3 × `/remove` 200; "3 organizations were deleted."; database: Remove from directory by the eval account |
| L10 | Pass | Select all → 9 selected; new search → 0 selected |
| L11 | Couldn't check | Disabled, "Available with individual accounts" (needs accounts) |
| O1 | Pass | Casablanca not in the USA list (fixed this morning) |
| O2 | Pass | No Country Startup in the USA list |
| O3 | Pass | No Category Center listed, Category "—" |
| O4 | Pass | Country options All, Morocco, USA; Morocco → Casablanca; State, Region, Hub hidden (fixed this morning) |
| O5 | Pass | City disabled until a state; Arizona → Tucson in the list → the university; clearing State clears City |
| O6 | Pass | Agriculture → Field Station |
| O7 | Pass | University → Field Station, University |
| O8 | Pass | Columns as listed |
| R1-R4 | Pass | Header, strip, facts, website (new tab), GHUS Notes |
| R5 | Pass | Agriculture box → Field Station, opens its page |
| R6-R8 | Pass | Ana Ruiz · Director, Ben Okoro · Extension Agent; Organizes the Summit (05/04/2027); count 4 |
| R9 | Pass | "Unit of Eval Desert Water University", clickable, back to the university |
| R10 | Pass | "Unit of Eval Missing Parent University · not in the Directory yet", count 0 |
| R11 | Pass | "Added by hand in Compass", "Mapped for the Water sector", "Verified 12/15/2026 by Eval Tester" (fixed this morning) |
| R12 | Pass | No Connections section |
| R13 | **Fail** | See above |
| B1 | Pass | Verified: Edit, Delete. Pending: Verify, Park, Edit, Delete. Parked: Verify, Edit, Delete. Pending event: Verify, Park, Edit |
| B2 | Pass | Irrigation Lab: `/verify` 200, Verified, decision Verify by the eval account (its message hidden by R13 in this run) |
| B3 | Pass | Cancel: nothing saved |
| B4 | Pass | No Country Startup: `/park` 200, Parked, reason "Eval reason" (message seen on the Events tab: "Eval Undated Forum is parked: …") |
| B5 | Pass | "2 changes not saved yet"; saved; page "Tempe · Arizona"; row Tempe and the note; decision Edit "Changed: city, ghus_notes" |
| B6 | Pass | Save disabled with no change |
| B7 | Pass | Reset → Tucson |
| B8 | Pass | Read-only boxes (see notes on the Status hint) |
| B9 | Pass | No, keep closes; Yes → `/remove` 200, Rejected + Remove from directory (message seen in the control above) |
| B10 | Couldn't check | Event page: Edit only, no Delete without accounts |
| E1-E3 | Pass | Upcoming, undated, past; the note line; "05/04/2027 – 05/06/2027", "—", "03/10/2025 past" |
| E4 | Pass | From 01/01/2026 → Summit; cleared → 3 |
| E5 | Pass | Arizona → Summit, Workshop; Phoenix in the city list |
| E6-E7 | Pass | Dates, Location, Region, Frequency, Topic, Website; Organizer clickable, Sponsor as text, Ana Ruiz · Speaker |
| P1 | Pass | "Tucson, Arizona" for Ana Ruiz (fixed this morning) |
| P2 | Pass | Sector options Agriculture, Water; Water → Ana Ruiz (fixed this morning) |
| P3 | Pass | California → Ben Okoro |
| P4 | Pass | Tag Water; Expertise "irrigation, water reuse"; Location "Tucson, Arizona"; profile in a new tab |
| P5 | Pass | Affiliated with the university; Summit · Speaker, 05/04/2027 |
| H1 | Pass | "No hubs in the database yet." |
| H2 | Couldn't check | No hubs can be seeded |
| W1 | Pass | Every `/api/browse/*` request 200 |
| W2 | Pass | 375 px: list and record page 375 wide; buttons reachable |
| W3 | See notes | |

## Quality findings still open (from the first run)

| Rule | Finding |
|---|---|
| Q13 | The Edit form still says the status is "changed in Review Results, or with Delete" (Verify and Park are on the page) |
| – | An event's page shows neither its sector nor its type |
| Q7 | "USA" in lists, "United States" in an event's Location |
| Q10 | Connections shows 0 when its only line is a parent not in the Directory |
| – | Source label "Imported" for records added by hand or through Data Feed (checklist, 4 Dec); Owner "Not recorded" (accounts) |

## Couldn't check

- **Needs accounts:** L11, B10.
- **No data:** H2.

## Re-run after the fixes (same day)

R13 and the four open quality items were fixed and checked again on a freshly seeded eval database: **all pass**.

| ID | Now |
|---|---|
| R13 | After a Connections link, Verify on another record → back on the list, "Eval Irrigation Lab is verified and stays in the Ecosystem Directory."; Delete → "Eval Parked Org was deleted from the Directory." Links still open their records, across tabs and twice in a row |
| Q13 (B8) | Status hint: "changed with Verify, Park or Delete on the record's page, or in Review Results" |
| Event page | Tags "Conference" and "Water" |
| Q7 | Event places end in "USA", in the list and on the page ("Phoenix Convention Center, Phoenix, AZ, USA") |
| Q10 (R10) | Connections shows no number when nothing in it is a linked record |
