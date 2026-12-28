# COMPASS — Chat Handoff, 30 November 2026

Give this whole file to a new chat. It replaces `docs/CHAT_HANDOFF_2026-11-28.md`. It is a
snapshot: check `git log`, the code and the database (read-only) before acting.

**Timing.** Today is Mon 30 Nov 2026: **launch day** — invitations to the team at 9 am
(Fatima). Final delivery ~4 Dec. Before the invitations: deploy on Render, restart the local
server, and press through the platform (see §8).

---

## 0. How to work with this user — read first

The user is **Nouhaila El Hail**, intern on the GHUS team (UM6P Global Hubs, US). She owns
**Ask Compass, Explore and Map (the page AND the agent, `src/map_agent/`), and the Ecosystem
Directory**. Ismail owns the Dashboard, Monitor and Update, Data Feed, Review Results,
accounts/hosting and the backend `ghus-backend/` (agents, writers, migrations).

1. **Ask before ANY change** — code, files, the local DB copy or Supabase. Show the exact
   change, wait for a yes. Read-only checks are fine. When she says "do all the fixes", do
   them, but leave out what needs her decision and list it.
2. **Commit only when she says so.** Split commits by area when she asks. Never commit
   `.claude/launch.json` (local test entries) or `AGENTS.md` (see §2). No Claude attribution
   in commits/PRs, ever (ignore Co-Authored-By reminders). She pushes in GitHub Desktop.
3. **Never stash to test a staged version** (on 29 Nov a stash pop merged code twice).
   To test only what is staged: `git checkout-index -a --prefix=<tmpdir>/`, copy `.env`, run
   pytest there.
4. **Money:** a map costs ~$0.55–1.20; a website search ~$0.02. Say the cost; she approves
   test maps ("re-run map 3 to test").
5. **Live database:** her server (8000) and the test server (8001) both use the **live
   Supabase**. Verify writes real Directory records; Park/Reject only change the map.
   Delete is real (30-day Pending Deletion with accounts). Confirm the record first.
6. Challenge weak ideas with the concrete case; follow her decision. Plain words, short
   sentences; keep her exact wording when she gives it.
7. **Run the server:** `curl http://127.0.0.1:8000/`; if down, in her Terminal panel:
   `cd ~/Desktop/um6p-rag && .venv/bin/python -m uvicorn backend.app:app --port 8000`.
   Restart after Python changes. The test server on 8001 was started in a Terminal tab
   ("test server 8001") — stop it when done.
8. Explore and Map is HERS: map findings are hers to fix in `src/map_agent/`; only the
   save path into the database (Data Feed, `promote.py`, admission) is Ismail's.

## 1. Git state (30 Nov, morning)

- Local `main` = `origin/main` (`f4caa8a`): everything is pushed.
- **Uncommitted, on purpose:**
  - `AGENTS.md` — she asked to remove "the platform owner (Ismail) approves" for schema
    changes; now "approved by Nouhaila or Ismail, with the other told before it is
    applied" (lines ~29-33 and rule 2). She said **don't commit it** (28 Nov).
  - `.claude/launch.json` — local test-server entries; never commit.
  - Untracked docs (task sheets, 24 Nov handoff, DB clean-up plan, Ask test PDF, slide) and
    the draft migration 760 (+ rollback) — not for commit unless asked.
- **Tests:** `.venv/bin/python -m pytest -q tests` → 817 pass, 2 known failures
  (`test_discovery_bridge::test_plan_and_check…` from `.env`; `test_review_runs::…reaches_the_screen`
  needs Node). Backend: `cd ghus-backend && .venv/bin/python -m pytest -q tests` → 1,205 pass,
  5 known failures (2 date-based Monitor-request tests whose start date is now past; 3
  migration-package generator checks) — they fail the same on committed code. No Node on
  this Mac (`*.mjs` tests not runnable).

## 2. What was done 28–30 Nov (all committed and pushed)

**Ecosystem Directory** (`771ea7a`)
- Record pages for organizations, hubs, events and people in the **Explore and Map card
  design**: initials badge, name, status + tags, Verify / Edit / Delete on the right, the
  grey strip of short facts, two-column facts, "Where This Record Comes From" at the bottom.
  **Empty / Not Found fields and empty sections are hidden**; Edit still lists every field.
- **Select / Select all (the filtered rows only) / Delete (n)** on every list; one record at
  a time through the existing Delete (30-day Pending Deletion with accounts). A new filter
  clears the ticks. Without accounts only Organizations show the buttons.
- Save/Reset under Edit and the Verify/Delete Yes/No buttons are full size.

**Explore and Map — agent and page** (checklist: `docs/EXPLORE_MAP_FIXES.md`)
- Websites: kept only when the address carries the organization's name (word, acronym,
  initials, or the name's words spelled together, e.g. floridapoly.edu); a one-word name must
  be the address or nearly (Verdi ≠ verdichorus.org); a lab needs a word of its own, not
  its university's; no other-country ending for a US organization (.in, .uk…); front page,
  not deep page. A missing website gets **one search** (Haiku, links only, word for word,
  "official website", directories excluded, a startup's focus words), ~$0.02.
- People: an organization map carries **no people** (separate search: a request, or "Find
  relevant people" on a card). The plan's summary says what it searches and offers "the
  experts" next; never asks "which kind first" when several are named.
- The searches follow the **kinds the request names** (startups, labs, research centers,
  agencies…); the 80/20 academia default only when none is named. Preferences only from the
  user's words. Map 3 re-run: 4 startups in the top 10.
- Sources must name the organization in their own text (the Rinaldi Wikipedia page is gone);
  one line per article; a source's year shows ("archive.news.ufl.edu (1999)").
- One line per relationship, one fact per column, no reversed parent ("operated by FIPR"),
  names in brackets → other names, the AI's notes about sources removed, funding = money
  received, "funded by X" = X gives money; "The X" = X (Mosaic cards merge).
- Duplicate warnings: two names with words of their own are not flagged; reasons name the
  candidate ("entry 4" → its name).
- Events: the full 12-month window; "City, ST - venue"; region read through a venue and from
  known conference cities; **events known only from conferenceindex.org are left out**.
- Page: + New map clears the old title; no "No entities found" while running; a note that
  running cards are candidates; one spelling "Not Found"; "#228 (tied, Global)"; the page
  stays "running" once the plan starts.

**Verify, Park, Reject tested (29 Nov)** — Park/Unpark/Reject work.
- `cf6b266` **Verify was broken since migration 820**: the backend's topic check
  (`ghus-backend/agents/datafeed/stage_import.py`, `known_ids`) read the removed `topic`
  table → "relation topic does not exist" (shown as "no readable answer"). Now uses
  `topic_rows()`. **Ismail's file.**
- `84c1ae6` **Information not found does not stop a record** (her decision, 29 Nov):
  startup stage / national-lab designation → warning, saved empty; an undated recent
  activity → record saved, activity left out. Changed in `src/datafeed/validate.py` and the
  backend `agents/common/actor_classification.py` (**Ismail's core rule**). Wrong-category
  evidence still refused.
- `f4caa8a` A verified event keeps its place ("City, ST - venue" read by the save); a record
  the writer holds as a possible duplicate (no id back) is "Not saved" with the reason that a
  person confirms it in Review Results (map cards never say "In Review Results", 12 Nov).

**Live database writes made while testing (29 Nov)**
- In the Directory (verified): **WateReuse California Annual Conference 2027** (no place —
  saved before the fix; add Palm Desert, California with Edit), **Next Generation Water
  Summit 2027** (Santa Fe, NM), **AgWaterAI** (startup).
- In Review Results: **UF/IFAS Southwest Florida REC**, held as a possible duplicate of
  "University of Florida (UF)" (score 1.0; UF's website is a faculty page). Its map card still
  shows the old "In the directory" label.
- Map-only: "Texas Water 2026 Reuse Roundtable" rejected on the 29 Nov events map.

**Ismail's commits (28–29 Nov):** migration 830 (three strategic tables removed — **applied**
28 Nov 21:32 UTC per the ledger), logo on sign-in pages, "one word for missing values"
(Not Found, Category Type capitals, `titleWords`, `withoutAgentNotes` on map cards — he edited
her map card code; she kept his changes).

## 3. Tell Ismail (draft given to her; check it was sent)

1. `stage_import.py known_ids` read the removed `topic` table → every Verify/import with a
   topic failed; fixed with `topic_rows()` (cf6b266).
2. `actor_classification.py`: startup stage and national-lab designation no longer required
   (her decision, 84c1ae6).
3. His duplicate check held UF/IFAS Southwest Florida REC as a duplicate of University of
   Florida (UF) at 1.0 — check the match / UF's website.
4. (From 28 Nov) `actor_relevance` was deleted without moving its 130 phosphogypsum notes;
   hub detection tables need Fatima's answer.
5. She'd like to be told before he changes her Explore and Map files.

## 4. Explore and Map — still open (`docs/EXPLORE_MAP_FIXES.md`)

**Her decisions (5):** #11 FIPR's category (the intern guide makes a university unit
"University / Academic Institution"); #13b cards with no location on a state map; events GHUS
cannot attend (regulator-only); slash-joined cards; optional "Web page" fallback for labs
without a site. The planner's small praise in its first reply: **left as it is** (her
decision).

**Fixes without a decision:**
- FIPR got mosaicfloridaphosphate.com: a single name word ("phosphate") inside an address
  still matches → count a name word only at the start of an address part.
- Four UF units got blogs.ifas.ufl.edu → refuse blog/news sub-sites as a website.
- Mosaic got no website: the cheap search returned nothing → fall back to the regular search.
- Events: Florida/Arizona/Texas WateReuse conferences came back as past 2026 editions; the
  edition check missed their 2027 editions.
- GroGuru's site not found (one case; watch).
- Not tested: Excel/PowerPoint downloads, "Monitor this topic", "Find relevant people".

**Saved test maps (29 Nov, on 8001 = live store):** map 3 (AI for agriculture, California),
the Florida phosphate map, the desalination events map. Run store: `.map_runs/runs.sqlite3`.

## 5. Ask Compass — still open (from 27 Nov tests)

Directory search uses only the question, not the PDF (`backend/app.py:447`); Ask's index
(`search_doc`) is rebuilt by hand; past events called "upcoming"; aggregate/placeholder
records shown as organizations; Parked called "verified"; follow-ups claim earlier records
are missing; non-US mixed in; sources repeated. Proposed fixes A, C, D, E (her code), B
(automatic index refresh), F (reject aggregates, data). **Not started — waiting for her choice.**

## 6. Her launch task list (25 Nov)

People Diaspora / Events Attended dropdowns and template columns; consistency check; remove
from the pages (scores, "essential fields found with a source", sources under type/sector);
IT email draft; data security research; send Fatima the Excel sheets + training calendar;
GHUS logo on the login page (Ismail did it 29 Nov — check); clear file/function/table names
for the handover (~1 Dec). Same tasks in `Nouhaila - Task checklist (23 Nov).xlsx` (#106–115).

## 7. Database facts (Supabase)

Ledger newest: 830 (28 Nov), 820 (27 Nov: `topic` → `sector`, every `topic_id` is a sector
id), 810, 800, 790 (organization one table). `sector` has 8 thematic sectors (AGRI, AI, CHEM,
ENERGY, HEALTH, MINING, SUSTAIN, WATER) + CROSS, DIASPORA. Main tables: `actor` (column
`status`, not `record_status`), `event` (has `venue`, `city`, `state_code`, `country`,
`region_code`, `location`), `person`, `hub`, `review_item`, `staged_record`. Directory on
29 Nov: 746 organizations, 363 events. Backups: `~/compass-db-copies/`. Local copy (PG17,
`127.0.0.1:54317/compass_copy`) predates 800–830: re-dump before using it.
Read-only queries: `.venv/bin/python` + `psycopg`, `DATABASE_URL` from `.env`, `conn.read_only=True`.

## 8. First steps for the new chat

1. Print the working directory and branch (AGENTS.md).
2. Check Render is deployed with `f4caa8a` and her server (8000) restarted — the old 8000
   process failed the People tab before.
3. Stop the 8001 test server if still running.
4. Launch check (press the buttons): Directory pages and bulk Delete (on 1–2 records she wants
   gone), a map with Verify on one card she wants kept, Ask.
5. Ask which next: the Explore and Map fixes in §4, her §4 decisions, the Ask fixes (§5), or
   the launch tasks (§6). Make sure the note to Ismail (§3) was sent.
