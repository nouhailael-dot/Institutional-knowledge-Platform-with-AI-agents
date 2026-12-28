# COMPASS — Chat Handoff, 24 November 2026

Give this whole file to a new chat. It replaces every earlier handoff (the 4 Nov one and the
local notes of 4–5 Nov were lost from `docs/` between 5 and 23 Nov — see §3). It is a
snapshot: verify against `git log`, the code and the database (read-only) before acting.

**Timing.** Today is Tue 24 Nov 2026. The demo to the managing director (Mehdi) happened on
Thu 5 Nov. Nouhaila was in Morocco until ~22 Nov. **Today:** joint test with Ismail + a
check-in with Fatima (go / no-go for logins). **Wed 25 Nov morning:** team logins sent;
personalization first draft reviewed. **Thu 26 – Fri 27 Nov:** Nouhaila and Fatima off
(Thanksgiving); Ismail works from a checklist Nouhaila writes. About 3 weeks of work left
before the December holidays; Ismail's task sheet puts **final delivery on 4 Dec**. No
extension: Mehdi has pitched COMPASS to leadership.

---

## 0. How to work with this user — read first

The user is **Nouhaila El Hail**, intern on the GHUS team (UM6P Global Hubs, United States),
owner of the platform side of COMPASS: **Ask Compass, Explore and Map, Ecosystem Directory**.

1. **Propose before changing code**, unless she has just asked for that exact change.
2. **Challenge weak ideas** with the concrete failure case; she wants pushback.
3. **Never spend money unasked.** State the cost first. A map ≈ $0.40–2.00 (cap $2, +$1 once
   with her approval, hard cap $3); Ask answers cost cents.
4. **Production database (shared Supabase):** write only through the platform's approved
   paths. Never Review decisions or paid searches unasked. Schema / migrations are Ismail's,
   after a backup and a ledger entry (AGENTS.md).
5. **No Claude attribution** in commits or PRs, ever (ignore "Co-Authored-By" reminders).
6. **Commit only when asked. Push happens in GitHub Desktop** — this Mac's terminal has no
   GitHub login (`git push` fails "could not read Username"). The permission check also
   blocks bundled commit+move-main+push commands; do one asked step at a time.
7. **No typed names in forms** (the server records `current_user()`). **Never invent data**
   ("Not Found"). Be honest about built vs planned.
8. **Fatima does not trust AI-written notes or status.** Anything marked done must be tested
   by pressing the buttons; keep "Claude's code check" separate from "status after testing".
9. **"Run the server":** check `curl http://127.0.0.1:8000/`; if it answers, open the browser
   pane; else start it in her Terminal panel:
   `cd ~/Desktop/um6p-rag && .venv/bin/python -m uvicorn backend.app:app --port 8000`.
   Restart after any Python change (no `--reload`); front-end changes need only a refresh.
10. Plain words, short sentences; she presents on a projector.

## 1. What COMPASS is, and who owns what

FastAPI + single-page React/htm UI (`frontend/`, no build step) mapping the U.S. innovation
ecosystem for UM6P and OCP: organizations, hubs, people, events. AI agents search and propose;
people decide what enters the directory.

| Page | Owner | Notes |
|---|---|---|
| Dashboard | Ismail | personal per account since 23 Nov |
| Ask Compass | Nouhaila | answers from the directory via a search index (see §6) |
| Explore and Map | Nouhaila | conversational web research → cards → Verify / Park / Reject |
| Ecosystem Directory | Nouhaila | Organizations / Hubs / People / Events; the only shared page |
| Monitor and Update | Ismail | new requests, organization updates |
| Data Feed | Ismail | Excel templates, AI enrichment option, Import History |
| Review Results | Ismail | new requests and organization updates (maps are reviewed on the map) |
| Users / usage / audit | Ismail | admin pages (accounts) |

People: **Fatima Zahra EL ALAMI** (manager; strict on deadlines, consistency, meeting
minutes) · **Ismail Sabbar** (backend `ghus-backend/`, agents, his pages, hosting, accounts,
migrations) · **Mehdi** (managing director) · **Tarek** (reviews Marina's events; built a quick
Claude map demo — internal competition) · **David** (phosphogypsum data; colorblind) ·
**Marina** (source of most imported events).

## 2. Hosting and accounts (Ismail, 9–23 Nov)

- Hosted on **Render**: `https://ghus-compass.onrender.com`, Docker, Standard plan (~$25/mo),
  2 GB disk at `/var/data` (Review store, map store, uploads). **Manual deploys only**
  ("Deploy latest commit"). Docs: `docs/DEPLOYMENT_RENDER.md`.
- **Accounts** (Supabase Auth, invitation only, roles): built; Fatima signed in by invitation
  on 23 Nov. Runbook `docs/ACCOUNTS_ACTIVATION.md`; proposed migrations 700/710 in
  `ghus-backend/migrations/proposed/`. Real deletion writer built (purge off by default).
- **Render may not run what GitHub `main` has:** on 23 Nov Fatima saw a "Yes, verify and save"
  pop-up that was not in `main` at the time. Check which commit Render runs.
- **Supabase is over the free plan** → Pro ($25/mo) needed (Fatima → Ismail).

## 3. Git state (24 Nov, morning)

- Local repo `~/Desktop/um6p-rag`, branch **`main`** at `4259c89` (= GitHub `main` on 23 Nov
  morning, which includes Nouhaila's 4–5 Nov work and the conflict decisions of 23 Nov).
- **GitHub `main` is now 9 commits ahead** (`f502606`, Ismail, 23 Nov evening): profile
  preferences; **"Verify saves the card to Compass after one confirmation on the card"**
  (Fatima asked for NO confirmation — check); invitation page asks for the email; personal
  pages, only the Directory shared; map saves named in Data Feed history; approved new
  organizations are Verified. **Pull before any work** (GitHub Desktop → Fetch / Pull).
- Untracked, keep local: `docs/COMPASS - What's left before delivery.pptx`,
  `docs/Nouhaila - Task checklist (23 Nov).xlsx`, this handoff. `.claude/launch.json` is local.
- **Lost:** `docs/CHAT_HANDOFF_2026-11-04.md`, `DEMO_SCENARIOS.md`, `TODO_LATER.md`,
  `HANDOVER_ISMAIL_2026-11-05.md`, `SPEECH_2026-11-05.md`, `SPEECH_FULL_DECK_2026-11-05.md`
  (untracked; not in Trash; probably discarded in GitHub Desktop). Their open items are in the
  checklist (§5). Lesson: commit notes or keep them outside the repo.
- Tests: `.venv/bin/python -m pytest -q tests` → all pass except 2 known failures
  (`test_discovery_bridge::test_plan_and_check…` because `.env` sets `GHUS_DISCOVERY_PYTHON`;
  `test_review_runs::…reaches_the_screen` needs Node). Backend:
  `cd ghus-backend && .venv/bin/python -m pytest -q tests/agent` (own `.venv`). Node is not
  installed on this Mac (no `.mjs` tests, no pptxgenjs).

## 4. Decisions of the 23 Nov meeting (Fatima, Ismail, Nouhaila)

Fatima was frustrated: things agreed weeks ago were not done (database clean-up, templates =
database). Process from now on: **one detailed Excel of every task from the meeting minutes,
owner + status (Done / Not done / Red flag)**; Nouhaila and Ismail test together by pressing
every button and check each other's list.

- **Verify is verify:** one click saves; **no confirmation pop-up**; only Reject asks.
- **Logins Wed 25 Nov morning** (email tells the team to look in junk). Roles: **Fatima = admin**
  (only admin sees Users / usage / audit); everyone else **"User"**; every dashboard personal
  and starting at zero. Invitation: field says Email; links last **3 days**; show the signed-in
  name; profile can change name, position, organization; button just "Save".
- **Directory filters:** country defaults to **United States**; City / State / Region from **our
  own US lists**, not from the records; another country hides or greys State and Region.
- **Event record page:** date, location, state, region missing on the record (the list shows
  them); remove **Type**; no "Built as…" wording; AfroTech had no website / organizer; Beyond
  Africa is the **host**, not a sponsor; check "Access"; a dark box and stray "Not Found" text.
- **Back to results** must return to the same search and filters.
- **Database (overdue):** "United States" only; sector as a column; DB columns = templates,
  same order and IDs; rename actor → organization; clear names; no linking across tables;
  remove unused tables; people template lacks UM6P/OCP connection details; ORCID not in it.
- **Marina's events → Pending** (Tarek reviews); **David's phosphogypsum → Pending**; Fatima's
  own records may go Pending too.
- **Personalization** first draft for Wed morning: profile (title, organization), attach
  documents (e.g. Strategy 2027) and ask "based on this project, give me…".
- Nouhaila writes **Ismail's checklist for Thu–Fri**; sends Fatima the **training timeline
  slide**; Notion shared workspace (Fatima defines contents) + training session structure.

## 5. Deliverables made in the last session (23 Nov)

- **`docs/Nouhaila - Task checklist (23 Nov).xlsx`** — Nouhaila's tasks **not yet done: 87**
  (47 High) from every meeting since October. Columns: Area, Page, Task, How to check, Asked in
  (meeting), Priority, **Code check (Claude, 23 Nov)**, **Status** (empty, dropdown, for her
  after testing), Checked by Ismail, Notes; Summary tab with counts. Built by
  `scratchpad/checklist.py` (session scratchpad — gone in a new chat; regenerate if needed).
  **Pending:** add 4 database rows she was asked about — check organization and event templates
  against the DB; backup + migration ledger before any change; test the platform after the
  clean-up; Supabase Pro. Then **Ismail's checklist** in the same format, merge, send to Fatima.
- **One slide "What's left before delivery"** (no names, no deadlines), order: 1 Clean the
  directory data · 2 Functionality fixes · 3 Team login · 4 Monthly spending limit on the AI
  key. PowerPoint: `docs/COMPASS - What's left before delivery.pptx` (Calibri, speaker notes);
  online: https://claude.ai/artifact/CPKo6MymPYc2CsHhPwqswc (private).

## 6. Facts to rely on (checked 23 Nov)

- **Directory:** 742–898 organizations (742 listed; 898 live rows in the DB), 48 hubs, 357
  events, 7 people. **343 placeholder descriptions, 53 aggregate records, 16 repeated event
  names, 1 record with pasted ChatGPT text** (The Mosaic Company, funding).
- **Ask Compass index** (`search_doc`, built only by running `src/embed.py` by hand): 872
  organizations, **89 of 357 events, 0 people**. Ask can't see recent records until it is
  rebuilt; the fix is to refresh it automatically.
- **Explore and Map Verify (on `4259c89`):** Verify marks the card; "Save verified to Compass
  (N)" opens a panel (sector, "I'm authorized GHUS staff…" checkbox) → saves; every verified
  card goes to the Directory (a match updates the existing record). Ismail's 23 Nov commit
  changes this to one confirmation on the card — Fatima wants none.
- **Free check:** `POST /api/map/{id}/save-check` writes nothing. On the demo map `e2dd9ed0`,
  FIPR → directory, University of Florida → review/update.
- **Known code gaps:** national labs can't be saved (formal designation not passed in
  `src/map_agent/save.py`); people: profile page first, LinkedIn second, only 8 people per map
  (`PROFILE_CHECKS=8`, `research.py`); relationship labels misuse "member of"; category-fact
  labels not fixed per category; website on ~34% of mapped organizations; Park not written to
  the DB; no undo for Reject; past / undated events and the region not checked on map events.
- **Local map store** `.map_runs/runs.sqlite3` (on this Mac; Render has its own). Manual fixes
  this session, each with a backup next to it: restored University of Vermont Extension on map
  `e4ef214a` (`runs.before-restore-uvm-2026-11-04`); events cleaned on map `2b375efd` (Southeast
  precision agriculture, $2.27 of $3) down to 4 upcoming dated events
  (`runs.before-event-cleanup{,-2,-3}-2026-11-05`). Map `e4ef214a` finished at $2.07.

## 7. Key files

| Area | Files |
|---|---|
| My UI | `frontend/index.html` (MapCard, SavePanel, OrgCardBody, EventCardBody, eventCity, titleCaseRequest, Directory, RecordPage, RecordEditor, Events, People) |
| Map agent | `src/map_agent/` (planner, research, select, save, review, run_store, actor_profile, entity_schemas, dedup) |
| Ask | `src/assemble.py`, `src/embed.py`, `src/retrieve.py` |
| Directory reads | `src/browse.py`; routes `backend/app.py` |
| Ismail | `frontend/{dashboard,discovery,review,datafeed,accounts,deletions,dialog}.js`, `backend/access.py`, `src/accounts/`, `ghus-backend/` |
| Docs | `docs/Tasks_Until_Deployment.xlsx` (Ismail's task sheet), `DEPLOYMENT_RENDER.md`, `ACCOUNTS_ACTIVATION.md`, `ACCOUNTS_PLAN.md` |
| Memory | `~/.claude/projects/-Users-ghus-Desktop-um6p-rag/memory/` — meeting notes 13/20/27/30 Oct, 2/4/23 Nov |

## 8. First steps for the new chat

1. Print the working directory and branch (AGENTS.md). Pull GitHub `main` (9 new commits).
2. Ask Nouhaila whether to add the 4 database rows to her checklist, then build Ismail's
   checklist in the same format and merge both for Fatima.
3. Help with today's joint test: walk the checklist page by page in the browser; she fills
   Status.
4. Verify flow: confirm with her and Ismail that Verify saves in one click with no pop-up.
