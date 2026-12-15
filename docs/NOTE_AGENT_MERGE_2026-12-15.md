# Agent optimization merged into new-database (note for Nouhaila, 15 Dec 2026)

Ismail's agent optimization (branch `complete-update-quality`, phases 0-5 plus the final
verification fixes) is merged into `new-database` (merge `e38b56d`). No migration, no
change to the new project's data.

What changes for you:
- **Agents' models:** the readers use Sonnet 5.5 and the checks use Opus 5.5. Ask and
  Build the Map are not touched by this merge.
- **Duplicate check (`src/datafeed/matching.py`, and Explore and Map's `src/map_agent/dedup.py`):** Data Feed, Explore and Map saves and
  Monitor now use the one duplicate rule (`same_record`), reading the new tables. Different
  from before:
  - a similar name (e.g. "Prairie Soil Lab" against "Prairie Soil Laboratory") is a
    possible duplicate;
  - units on their own subdomains of one university are two organizations, not a possible
    duplicate;
  - the same name with a different website is a possible duplicate;
  - a unit on its parent's website still links to the parent;
  - your 14 Dec "same unit written twice" flag is kept on top of the rule.
  Four tests in `tests/test_map_writes.py` and `tests/test_datafeed_new_database.py` were
  updated to these answers.
- **Data Feed "Complete and Update" now works on the new database, for organizations:**
  the import is stored, then each organization it stored is read like an update run,
  in the background, as an update request of its own named "Complete and Update:
  <import>" (cards in Review Results, spending on the Dashboard). It runs only when the
  box is ticked. People and events are refused for now.
- Asset versions are bumped to `20261215b` (review.js, review.css, discovery.js,
  datafeed.js).

Tests on the merge: backend 1,630 passed; platform 1,023 passed; page tests 247 passed.
The same 2 page tests fail as before (Dashboard spending, map page).
