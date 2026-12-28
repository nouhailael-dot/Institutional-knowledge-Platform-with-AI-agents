# Eval run: Explore and Map, 15 Dec 2026

- **Branch and commit:** `new-database` at `8f231e9`
- **Database:** local `ghus_v2_eval_test`, seeded by `scripts/seed_eval_explore_map.py --rebuild` (the Directory's eval records, one organization a card matches, and the 3 maps of the 14 Dec paid test, every card unsaved)
- **Server:** `compass-eval`, port 8043, no AI keys: research off, nothing spent
- **Checked:** every line of `docs/evals/explore_map.md`, plus `docs/evals/QUALITY_RULES.md`

**Result: 39 pass, 4 fail, 6 couldn't check** (49 lines; the 6 need paid research).

## Failures

| ID | What happened | Evidence |
|---|---|---|
| M7 | **A saved map still shows the planner's plan as code.** The 14 Dec fix stops new maps from storing it, but a map saved before then keeps the message and the page shows it | Organizations map, 2nd message: `="submit_plan" .submit_plan({ "map_type": "actor", …` |
| C6 | **A new record's save note is not shown on its card.** The note is stored on the card (`run_item.outcome_note`) but the card shows only sector notes for a record the map added, so the person never learns that the parent stayed as text | Maricopa center: stored "Not in the Directory yet, kept as text: University of Arizona."; card shows only "✓ Saved to the Directory under Agriculture." |
| V4 | **Same cause: the unknown event type note is not shown** | Field Day: stored 'Event type "field day" is not on the list, so it was left empty.'; not on the card |
| W2 | **At phone width the page scrolls sideways by 3 px**: the saved maps dropdown in a map's header runs past the right edge | 375 px: scroll width 378 |

## All lines

| ID | Result | Evidence |
|---|---|---|
| S1 | Pass | Heading, lead, "Live research is disabled until a controlled test is approved. Saved maps remain available.", Start Search disabled |
| S2 | Pass | Example fills the box and selects "[water reuse]" to replace |
| S3 | Pass | "📎 eval-brief.txt" with Remove; Remove clears it |
| S4 | Pass | 3 maps, newest first |
| S5 | Pass | "people" → the people map; "zzzz" → "No saved map matches “zzzz”." |
| S6 | Pass | Title, conversation, results, "Cost so far: $0.41" |
| S7 | Pass | Start screen, empty box, no title |
| M1 | Pass | "7 found in this map" |
| M2 | Pass | All 7, Pending Review 7, Parked 0, Verified 0; Parked filters to none |
| M3 | Pass | Ranks 1-5 in order |
| M4 | Pass | 2 folded, each with its reason ("Municipal/regional water quality and supply association; no agricultural irrigation efficiency focus shown") |
| M5 | Pass | Category, place, region, category type, Unit of, description, activities, focus, funding, why it matched, sources (new tab) |
| M6 | Pass | "Suggested sector: Agriculture" (5), "Water" (2) |
| M7 | **Fail** | See above |
| M8 | Pass | `um6p-map.xlsx` (8 KB) and `um6p-map.pptx` (40 KB), both 200 |
| M9 | Pass | Send disabled; the research-off note at the top |
| M10 | Pass | Monitor this topic shown, disabled |
| M11 | Pass | "Save verified to Compass (0)", disabled |
| C1 | Pass | MyLand: Parked, Unpark; Parked 1; Unpark → Pending Review |
| C2 | Pass | "Remove Water Conservation Management Program from this map? This can't be undone."; Cancel keeps it |
| C3 | Pass | Yes, reject → card gone; "6 found in this map" |
| C4 | Pass | "Confirm the sector before saving", Agriculture preselected, "Suggested by the platform", its definition; Back closes, nothing saved |
| C5 | Pass | "✓ In the Directory", "✓ Saved to the Directory under Agriculture."; record Verified, origin Explore and Map, source_ref map:…, sector Agriculture, 2 sources, decision Verify |
| C6 | **Fail** | See above (the parent is kept as text in the database, as it should be) |
| C7 | Pass | "Write the new sector's name and its one-line definition, or pick a sector on the list." |
| C8 | Pass | "Saved to the Directory under Eval Irrigation Science." and "Eval Irrigation Science was added to the sector list." |
| C9 | Pass | Edit sector → Water: "Eval Irrigation Science was removed from the sector list: nothing else uses it."; database: sector gone, record Water |
| C10 | Pass | "Saved with no sector; it can be added later with Edit sector." then "✓ Saved to the Directory with no sector." |
| C11 | Pass | "✓ Already in the Directory"; one record only; Water kept, Agriculture added as another sector; empty fields filled (see quality findings) |
| C12 | Pass | Verified 4 |
| C13 | Pass | In the Directory: tag "AI mapped", "Found by Explore and Map", "Mapped for the Agriculture sector", its sources; Connections: unlinked parent as text, the person linked |
| V1 | Pass | "04/20/2027 – 04/22/2027 (Upcoming)", place and venue, format, frequency, organizer, type tag |
| V2 | Pass | 5 folded with reasons ("Held May 2026, already past", "Date unconfirmed…") |
| V3 | Pass | Field workshop saved as type Workshop |
| V4 | **Fail** | See above (the type is left empty in the database, as it should be) |
| V5 | Pass | AZ Water: 2027-04-20 to 04-22, Phoenix, AZ, venue, organizer, Conference, In person, Annual, Scheduled |
| P1 | Pass | Title, organization, place, profile link (new tab), expertise, relevant work |
| P2 | Pass | "No sector suggested: you choose one at Verify." (map made before the 14 Dec fix); the step starts on "No sector for now" |
| P3 | Pass | Debankur Sanyal: Maricopa, AZ, United States, topics, relevant work, last confirmed 2023 (bio empty: this old map has none) |
| P4 | Pass | Linked "affiliated with" University of Arizona Maricopa Agricultural Center, role Soil health specialist; under that record's Connections |
| X1-X6 | Couldn't check | Paid research; no budget named for this run |
| W1 | Pass | Every map request 200 (two 500s early in the run were the seed's fault: its first export left out the spending rows' reservations; fixed in the seed, not the app) |
| W2 | **Fail** | See above |
| W3 | See quality findings | |

## Quality findings (not failures of a line)

| Rule | Finding |
|---|---|
| Q1 | "Already in the Directory" lists database column names: "filled: category_type, description, match_reason, match_strength, other_names, other_sectors, source_urls, website, website_domain" |
| Q13 | Same card: "✓ Already in the Directory ; sector added: Agriculture." (space before the semicolon) |
| Q13 | A saved record's decision note is the map's whole conversation start ("Explore and Map: Map organizations … That plan is fine. Go ahead with the three searches…"), not the map's title |
| Q4 | "San Luis Valley" saved as a city: the save does not check the city against the state's city list (the 14 Dec fix is only in the research instructions) |
| Q7 | Card format "In-Person"; the Directory says "In person" (already on the checklist, 2 Dec) |
| – | The page asks for the saved maps list (`/api/maps`) very often: about 60 times in this run |

## Couldn't check

- **Paid research (X1-X6):** first message, plan and research, budget, follow-up, Find relevant people, Monitor this topic. About $1 on a research server would cover X1-X4.

## Re-run after the fixes (same day)

The four failures, and the "Already in the Directory" wording, were fixed and their lines run again on a freshly
seeded eval database: **all pass**, also after reloading the page.

| ID | Now |
|---|---|
| M7 | The old plan shows as its own summary in words: "I'll start with university and national-lab research centers in Arizona…" (a plan with no summary reads "(A search plan was written here as code; it is not shown.)"); the stored conversation is unchanged |
| C6 | Card: "✓ Saved to the Directory under Agriculture." then "Not in the Directory yet, kept as text: University of Arizona." |
| V4 | Card: "… kept as text: University of Arizona Cooperative Extension (Maricopa and Pinal County). Event type "field day" is not on the list, so it was left empty." |
| W2 | 375 px: page width 375, the dropdown ends at 357 |
| C11 (quality) | "✓ Already in the Directory; sector added: Agriculture." and "filled: category type, description, why it matched, match strength, other names, other sectors, sources, website" |

Still open from this run: the decision note copying the conversation start, a region saved as a city (no city check at save), and `/api/maps` asked for about 60 times per session.
