# Eval run: the shared search changes, 16 Dec 2026

- **Branch and commit:** `new-database` at `34ec02a`
- **Changes checked:** `79529e8` (map reads PDFs), `a446d20` (shared page reader, same-site
  redirects, Monitor reads PDFs), `34ec02a` (field list from the agreed fields file, one
  naming rule, one HTML reader, the map saves its agreed details)
- **Database:** local `ghus_v2_eval_test`, seeded by `scripts/seed_eval_explore_map.py --rebuild`
- **Server:** `compass-eval`, port 8043, no AI keys: research off, nothing spent
- **Lines chosen:** the ones these changes touch in `docs/evals/explore_map.md`: the card (M5),
  the save path (C4, C5, C6, C11, C13, which now runs `_agreed_details`), the new lines A1-A4
  (agreed fields saved) and S1-S6 (shared search, free checks outside the browser), and the
  whole-page lines W1-W2. Monitor's paid run and a paid map were not run (no budget named).

**Result: 15 pass, 1 fail, 0 couldn't check** (16 lines; S1 passed on a second PDF, see below).

## Failure

| ID | What happened | Evidence |
|---|---|---|
| A2 | **A map card's old project detail is not saved.** Maps made before 16 Dec keep their details under the old names (`relevant_centers_programs`, `relevant_program`). The map's save looks up the column of the detail's own key and does not first apply `writer.boxes.READ_AS` (old project boxes read into Current Activities), as Monitor does, so it finds no column and drops it | "University of Arizona Cooperative Extension Water Irrigation Efficiency Program": card has no Current Activities and the detail "Main Relevant Centers and Programs: Water Irrigation Efficiency Program"; saved row `current_activities` null, `academic_units_programs` null |

## All lines

| ID | Result | Evidence |
|---|---|---|
| M5 | Pass | MyLand card: category, Arizona, region, Independent, description, Technical Focus, Funding, Technology and Problem Addressed, Pilot or Customer Evidence, website |
| C4 | Pass | "Confirm the sector before saving", Agriculture, "Suggested by the platform" |
| C5 | Pass | MyLand and the Maricopa center: Verified, origin Explore and Map, source_ref map:…, 2 sources each, decision Verify "Explore and Map: Map organizations…" |
| C6 | Pass | Maricopa: parent_organization "University of Arizona" (text); note "Not in the Directory yet, kept as text: University of Arizona." |
| C11 | Pass | "✓ Already in the Directory; sector added: Agriculture." and the fields it filled in words; one record in the database |
| C13 | Pass | MyLand in the Directory: "AI mapped", "Found by Explore and Map", "Mapped for the Agriculture sector", 2 source pages |
| A1 | Pass | MyLand saved: `technology_use_case` "Native microalgae delivered via existing irrigation…", `commercial_validation` {"entries": [{"description": "Ed Curry's chile farm in southern Arizona"}]} (both lost before this change) |
| A2 | **Fail** | See above |
| A3 | Pass | Agribusiness & Water Council: its "Type" and "Sector Focus and Geographic Scope" details shown under "Additional Information" on the card, not saved, no error |
| A4 | Pass | MyLand's Directory page: "Technology and Use Case" and "Commercial Validation" with their values |
| S1 | Pass | Map reader on the University of Arizona crop water PDF: format pdf, 4,562 characters. ADWR's report refused the map this time (HTTP 403) though it served it in the morning; see quality findings |
| S2 | Pass | `http://www.cap-az.com/` → final_url `https://www.cap-az.com/`, the asked address kept, 3,492 characters |
| S3 | Pass | Monitor's `OpenWebEventSource.fetch` on ADWR's report: `text/plain`, format pdf, 60,000 characters |
| S4 | Pass | All 12 categories: the map's details plus its own card fields equal Monitor's `agreed_boxes` |
| S5 | Pass | "ABWC" (other name), "CAP" (acronym), "The Maricopa Agricultural Center" (prefix "UA" aside) all name their organization; see quality findings for "The Water Council" |
| S6 | Pass | CAP homepage: the map's text and Monitor's `page_text` have the same body (3,492 characters each) |
| W1 | Pass | Every `/api/map*` request 200 (4 saves); the one console error is `/api/auth/me` 404 (no sign-in on the local server, known) |
| W2 | Pass | 375 px: page width 375, no sideways scroll |

## Quality findings (not failures of a line)

| Rule | Finding |
|---|---|
| – | **The same site served Monitor and refused the map.** azwater.gov returned 403 to the map's honest user agent ("UM6P-MapResearch/1.0 (contact)") and served the same PDF to Monitor's Chrome-like one, minutes apart. Already on the checklist (16 Dec, search review item 3: one identity policy for both); this is the cost of the honest one |
| – | **A generic name matches casual wording.** "The Water Council" is named by any text saying "water council": the rule compares the full name without "The", case aside. Monitor's `names_in_full` did the same before this change, so not a regression |
| Q13 | Old map cards now show their old project details ("Main Relevant Centers and Programs" on the Maricopa card) under "Found while researching this organization, beyond the facts collected for its category", because those keys are no longer the category's own: same cause as A2 |
| Q13 | Decision notes still copy the map's conversation start ("Explore and Map: Map organizations working on agricultural w…"), as on 15 Dec |
| – | Current Activities from a map card is now saved as entries (`{"entries": [...]}`), as the Directory's Edit saves it; before, one plain string |

## Couldn't check

- **Paid:** a new map with the bigger prompt (agreed definitions, about 6,500 more tokens per
  extraction call) and a Monitor request run reading Description, Parent Organization, Operated
  By and the nonprofit fields. No budget named for this run.

## Re-run after the fix (same day)

Fixed with Nouhaila's yes, then the eval database re-seeded, the server restarted and A2 run
again: **pass**.

| ID | Now |
|---|---|
| A2 | `src/map_writes._agreed_details` applies `writer.boxes.READ_AS` before `column_of`: the Cooperative Extension program saved with `current_activities` {"entries": [{"description": "Water Irrigation Efficiency Program"}]}; a card with its own Current Activities keeps it |
| Card display (Q13 above) | Not caused by these commits: the card chose "Additional information" by label (`LISTED_FACT`), which never matched "Main Relevant Centers and Programs". But the agreed field names new maps use ("Recent Activity", "Funding Signal", "Members"...) would have gone there too. The card now lists any detail with an agreed key as the category's own, and only one keyed "other" as additional (`frontend/index.html` `orgFacts`). Maricopa card: "Main Relevant Centers and Programs" among its facts, no "Additional information" |

Test: `tests/test_map_agreed_fields.py::test_an_old_project_detail_reads_into_current_activities`.
Platform tests: 951 pass, the same 2 old failures.
