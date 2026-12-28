# Eval: Explore and Map

The features of the Explore and Map page and what "works" means for each. The
page-eval skill (`.claude/skills/page-eval/SKILL.md`) goes through every line; the
quality rules every screen must meet are in `docs/evals/QUALITY_RULES.md`.

Keep this list current: a commit that adds or changes an Explore and Map feature
updates its line here in the same commit.

## Setup

- Database: the local eval database `ghus_v2_eval_test`, rebuilt and seeded on every run:
  `.venv/bin/python -m scripts.seed_eval_explore_map --rebuild`. It adds the Directory's
  eval records, one organization a map card matches ("Agribusiness & Water Council of
  Arizona", AZ), and three finished maps from the paid test of 14 Dec 2026, every card
  unsaved (`docs/evals/fixtures/explore_map_maps.json`):
  - **Organizations**: 7 cards, 5 match, 2 don't (water users association, conservation district)
  - **Events**: 9 cards, 4 match, 5 don't (past, outside the window or the area)
  - **People**: 16 cards, 11 match, 5 don't
- Server: `compass-eval` (port 8043). It has no AI keys, so **research is off**: nothing
  costs money, and the lines marked **Paid** are "Couldn't check (paid)" unless the user
  names a budget for the run (then run them on a research server with that budget).
- The fixture maps were made before the 14 Dec fixes (people sectors, bios, profile
  rules), so their cards show the research as it was then; what the save does with
  them is today's code.

## Features

### A. Start screen and saved maps

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| S1 | Start screen | Open Explore and Map | "What would you like to explore?", the lead line, the research-off note ending "Saved maps remain available.", Start Search disabled |
| S2 | Example prompts | Click an example | Its text fills the box |
| S3 | Attach a document | Choose a .txt file, then Remove | "📎 <file name>" with Remove; Remove clears it |
| S4 | Saved maps list | Open the saved maps list | The 3 maps, newest first, each with its title |
| S5 | Search saved maps | Type "people", then "zzzz" | Only the people map; then "No saved map matches “zzzz”." |
| S6 | Open a saved map | Pick the organizations map | Title, the conversation, its results, "Cost so far: $0.41" |
| S7 | New map | "+ New map" | Back to the start screen; the title of the previous map is gone |

### B. A map's results (organizations map)

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| M1 | Count | Open the map | "7 found in this map" |
| M2 | Filter chips | Click each chip | All 7 (5 shown + 2 folded), Pending Review, Parked, Verified counts right; each filters the cards |
| M3 | Ranked matches | Look at the order | Ranks 1 to 5 in order |
| M4 | Non-matching results | "▸ Show 2 results that don't match your request" | Opens the 2 cards, each with "✕ Doesn't match your request — <reason>" |
| M5 | Organization card | Any card | Category, place, website (new tab), description, why it matched, sources |
| M6 | Suggested sector | Any card | "Suggested sector: <sector>" before Verify |
| M7 | Conversation | The thread | Every message readable; no code, JSON or tool names (Q1) |
| M8 | Export Excel / PowerPoint | Click each | 200; a file `um6p-map.xlsx` / `um6p-map.pptx` |
| M9 | Research off | The reply box | Send disabled; the research-off note says why |
| M10 | Monitor this topic | The box under the results | Shown for an organizations map; disabled while research is off |
| M11 | Save verified to Compass | The button | "(0)" and disabled: cards are saved one by one at Verify |

### C. Deciding on a card

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| C1 | Park, Unpark | Park "MyLand", then Unpark | Chip Parked and button Unpark; Parked count 1; Unpark returns it to Pending Review |
| C2 | Reject, Cancel | Reject "Water Conservation Management Program" → Cancel | In-card line "Remove … from this map? This can't be undone."; Cancel keeps it |
| C3 | Reject | Reject it → Yes, reject | The card leaves the map; count 6 |
| C4 | Verify opens the sector step | Verify "University of Arizona Maricopa Agricultural Center" | "Confirm the sector before saving", the dropdown on the suggestion with "Suggested by the platform"; Back closes it, nothing saved |
| C5 | Confirm and save | Verify → Confirm and save | "✓ In the Directory"; "✓ Saved to the Directory under <sector>"; database: record Verified, origin Explore and Map, the sector, decision Verify with note "Explore and Map: <map>", its sources |
| C6 | Parent link | Same card (unit of University of Arizona) | The parent is kept as text (not in the Directory); the card's save note says "Not in the Directory yet, kept as text: University of Arizona." |
| C7 | Other, empty | Verify "University of Arizona Cooperative Extension Water Irrigation Efficiency Program" → Other → Confirm | "Write the new sector's name and its one-line definition, or pick a sector on the list." Nothing saved |
| C8 | Other, new sector | Name "Eval Irrigation Science", definition → Confirm | Saved under it; "Eval Irrigation Science was added to the sector list."; database: a new sector created from Compass |
| C9 | Edit sector after saving | Edit sector → Water → Save | Record's sector Water; the sector added in C8 and used by nothing else is taken off the list, and the card says so |
| C10 | No sector for now | Verify "MyLand" → No sector for now → Confirm | "Saved to the Directory with no sector." |
| C11 | Already in the Directory | Verify "Agribusiness & Water Council of Arizona" → Confirm | "✓ Already in the Directory"; no second record; the existing one gains only empty fields |
| C12 | Verified count | Chips after C5-C11 | Verified counts the saved cards |
| C13 | The record in the Directory | Open the Directory, search the saved names | Each is there with the map's details; Where This Record Comes From: "Found by Explore and Map" |

### D. Events map

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| V1 | Event cards | Open the events map | Dates in US style, place and venue, organizer, type, why it matched |
| V2 | Non-matching events | Show the 5 that don't match | Each with its reason (past, outside the window or the area) |
| V3 | Event type kept | Verify "Wright-Ingraham Institute Field Workshop 2027" → Confirm | Saved with type Workshop ("field workshop", 14 Dec fix) |
| V4 | Unknown type said | Verify an event whose type is not on the list, if any | Save note: "Event type "…" is not on the list, so it was left empty." (Couldn't check if none) |
| V5 | Event saved fields | Verify "AZ Water Annual Conference 2027" → Confirm | Start and end dates, city Phoenix, state AZ, venue, organizer text; in the Directory's Events |

### E. People map

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| P1 | Person cards | Open the people map | Title, organization, place, profile link, why it matched |
| P2 | Sector at Verify | Verify any person | The step offers the list; this old map suggests none ("No sector suggested: you choose one at Verify.") |
| P3 | Saved with place | Verify "Debankur Sanyal" → Water → Confirm | City Maricopa, state AZ, country United States saved (14 Dec fix); in the Directory's People |
| P4 | Linked to the organization | Same, after C5 saved the Maricopa center | Linked to "University of Arizona Maricopa Agricultural Center" (close-name link, 14 Dec); shown under Connections |

### E2. Agreed fields saved (16 Dec 2026: one field list for the map and Monitor)

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| A1 | Category details saved | Verify "MyLand" → its sector → Confirm | Database: its Technology and Use Case in `technology_use_case`, its Pilot or Customer Evidence in `commercial_validation` (as entries); the card's other fields as before |
| A2 | Old project details saved | Verify "University of Arizona Cooperative Extension Water Irrigation Efficiency Program" → Confirm | Its "Main Relevant Centers and Programs" detail is in `current_activities` when the card had no Current Activities of its own (old project boxes read into Current Activities, writer.boxes.READ_AS); kept as they were otherwise |
| A3 | A detail with no agreed field | Same as C11 ("Agribusiness & Water Council of Arizona") | Its "Type" and "Sector and Geographic Scope" details (no agreed field) are not saved anywhere and nothing fails |
| A4 | Shown in the Directory | Open MyLand in the Directory | Technology and Use Case and Pilot or Customer Evidence under its fields, in the file's names |

### E3. Shared search (free checks, no AI: run outside the browser)

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| S1 | PDF read | `fetch_page` on ADWR's 2022 Conservation Report | Its text, format pdf (not "Unsupported page type") |
| S2 | Same-site redirect | `fetch_page("http://www.cap-az.com/")` | The https page's text; the asked address kept, `final_url` the https one |
| S3 | Monitor reads PDFs | `OpenWebEventSource.fetch` on the same PDF (backend Python) | Its text as `text/plain`, format pdf, not raw bytes |
| S4 | One field list | For every category: the map's details plus its own card fields = Monitor's `read_fields` | The same boxes on both pages |
| S5 | One naming rule | The comparison's pages: ABWC, CAP, Maricopa Agricultural Center; "The Water Council" | Named; not named |
| S6 | One HTML reader | The map's page text and Monitor's `page_text` for one real page | The same text (the map's cut at 24,000 characters) |

### F. Needs paid research (Couldn't check without a budget)

| ID | Feature | Expected when checked with a budget |
|---|---|---|
| X1 | First message | The planner asks one or two questions in words, never code |
| X2 | Plan and research | A plan in words, then research with progress and Stop |
| X3 | Budget | The cost line grows; near the budget "Approve $1 more" |
| X4 | Follow-up in the chat | A new round of results under the message |
| X5 | Find relevant people | On an organization card: people at that organization |
| X6 | Monitor this topic | Opens a Monitor and Update request filled in from the map |

### G. Whole page

| ID | Feature | How to try it | Expected |
|---|---|---|---|
| W1 | Console | After every step | No error from a map request (`/api/map*`); others listed apart |
| W2 | Phone width | 375 px, start screen and a map | No sideways scroll; card buttons reachable |
| W3 | Quality rules | Every screen | `docs/evals/QUALITY_RULES.md` |
