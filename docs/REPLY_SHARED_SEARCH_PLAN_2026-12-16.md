# Reply to the shared search plan (16 Dec 2026)

**From:** Ismail. **For:** Nouhaila.
**About:** `docs/SHARED_SEARCH_PLAN_2026-12-16.md` and your commits of 16 Dec
(`7ec2309` to `a8647a4`).

## In short

- I agree with the plan: one page reader, one field list, one naming rule for
  Explore and Map and for Monitor. Your comparison makes the case well: ask every
  agreed field, then keep my reader's quote checks.
- One bug in `34ec02a` broke every Update run. I have fixed it (below).
- Your questions are answered one by one in the table further down.
- Three things need you: the column pairs to split, the note about Other Sectors,
  and who applies migrations 017 and 018.

## 1. A bug I fixed in your commit

| | |
|---|---|
| **Where** | `ghus-backend/agents/collection/directory_updates.py`, `run_check` |
| **What** | The new line `reader.other_names = ... org.get("other_names")` came one line before `org = load_organization(...)`. |
| **Effect** | Every update check stopped with an `UnboundLocalError`: Update Existing Records and Complete and Update could not run at all. 15 backend tests failed. |
| **Fix** | The line now comes after the organization is loaded (`78f2d2c`). |
| **Tests after the fix** | Backend 1,672 pass. Platform 1,080 pass. Page tests 249 pass, the same 2 old failures (Dashboard spending, map page). |

## 2. Your questions, answered

| Your item | My answer | Status |
|---|---|---|
| **PDF type becomes `text/plain`**: does anything rely on `application/pdf`? | No. The only other PDF rule in my code is in `triage.py`: a search result whose address ends in `.pdf` is set aside as a document, by its address, before any fetch. Your change does not touch it. | Fine as built |
| **(a) The field list comes from the agreed fields file** | Agreed, keep it. Reading Description, Parent Organization, Operated By and the nonprofit fields makes each organization cost a little more; I will measure it on my next paid run and send you the number. | Kept |
| **(b) No follow-up search for Technical Focus, Technical Approach, Other Names, Other Sectors** | Yes, on purpose. The organization's own site is the right source for all four; another site describing its technical focus is more often wrong than right, and each extra search costs about $0.02 per empty field. I wrote the reason into each field's spec so it is not a mystery next time. | Done in the specs |
| **(c) Old boxes with no column** (association Type, Sector Focus and Geographic Scope, Investor Type) | Your change already settles it: the file decides. They are not in the file and have no column, so they are not read. Startup Stage or TRL saving to `development_stage` is right. No new columns from me. | Settled |
| **(d) The identity check was too strict** | Agreed with the new rule (short name, other names, parent prefix, acronym, website link). One change from me: an acronym now counts only with at least **3** letters ("CAP", "ABWC"), so a 2-letter one ("EP", "PG") cannot match ordinary text. "The Water Council" is not a step back: my old check behaved the same. | Agreed, 1 small change |
| **(e) The map calls my reader for its cards** | Yes, please go ahead, it is your side. With (a) in, both already ask the same fields. | Yours |
| **(f) Text per page: 16,000 vs 3,500 characters** | Let us measure first. My 16,000 is a ceiling, not a target: the reader picks the parts of each page that match each field. I would not lower it until the recall check (your step 4) shows a smaller cut loses nothing. | After step 4 |
| **Boxes that hold two fields in one column** (company public/private and size, hospital type and scale, founding year and location, fund size and assets, investment sector and stage) | They need a migration to split. Better one migration for all of them, after 018, than one at a time. I will write it. | Needs your list |
| **Funding Summary asked directly on the map** | Agreed: build it from the Funding Signal entries, as the file says. | Yours |

## 3. What I need from you

1. **The exact column pairs to split**, taken from the field definitions file, so I can write
   the split migration.
2. **One line in your plan to update:** it says Other Sectors takes "only GHUS's sectors".
   Since `178a012` an agent may also *suggest a new sector* with its definition; it joins the
   sector list only when a reviewer approves it in Review. Your merge kept this and its test
   passes; only the note is out of date.
3. **Migrations 017 and 018.** 017 (Washington DC, mine) and 018 (the 17 field descriptions,
   yours) are both ready and neither is applied. Let us agree who applies them and when; each
   needs a fresh backup first and a row in `directory.migration_ledger`.

## 4. Also on the branch from me

| Commit | What it does |
|---|---|
| `8c393c4` | **New Requests find more of what was asked.** A request with no topics of its own is first turned into the specific subjects such organizations name on their sites (one small AI call), used by its searches, its page check and its leads. Company and startup searches ask for technology, facilities and products instead of "funding award" and "programs". List pages ("Top 80 battery startups") are read for the names they list, and each named company's own website is looked up (up to 10 per run). Pages that refuse to load are a note on a finished run, not a "Stopped". In `phase2.py` and `run.py` next to your PDF change; nothing clashed. |
| `9798f7c` | The Directory no longer shows "Saved. The record is updated..." after an edit; the page shows the saved record. |
| `78f2d2c` | The fix in section 1. |

Why `8c393c4`: the battery request ("Startups and Companies working on battery
sustainability and production for electrical cars") brought only 2 companies. Of its 67
results, 25 were news, 14 were lists and 7 Wikipedia pages: pages *about* battery companies,
not the companies' own sites. The companies those pages named were dropped because their
websites were never looked up.
