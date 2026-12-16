# One search process for Explore and Map and for Monitor (16 Dec 2026)

**From:** Nouhaila. **For:** Ismail, who owns Monitor, its readers and `ghus-backend/`.
**Status:** step 1 built and tested (not pushed); steps 2-4 proposed, nothing built.

## Why

Both pages search the web for the same kinds of records, but each has its own page
reader, its own light pull and its own query habits. A fix made on one side does not
reach the other (the map learned to read PDFs on 16 Dec; Monitor had not), and the two
light pulls ask different field lists. The 15 Dec comparison
(`docs/evals/runs/2026-12-15-light-pull-comparison.md`) showed what each does better:
the map's single call finds about twice as many values, your reader is never wrong.

## What stays separate

| | Explore and Map | Monitor and Update |
|---|---|---|
| Planning | A chat plan the person approves | A saved request, run every month |
| Judging | Against the person's exact words (rank, fold with reasons) | Your rubric score (strong / moderate) |
| Output | Map cards, exports | Review cards |

## What becomes shared

1. **Page reader** - what a fetched file says, as text. **Built (step 1).**
2. **Find candidates** - names from pages, snippets and list pages; only the breadth
   differs (map about 4-8 searches, Monitor up to 16).
3. **Directory match** - already shared (`same_record`), no change.
4. **Light pull** - one reader for the map's cards, Monitor's new records *and* Update
   Existing Records: the agreed field list (`field_definitions.json`), own site first,
   then registers, then one search per empty field, every value checked against its
   quote. Built on your `DefinitionsUpdateReader`, since its checks are the strict ones.
5. **Writer** - already the rule.

## Step 1, built: the shared page reader

- New package **`page_reader/`** at the repository root (beside `writer/`, because
  ghus-backend has its own `src`): `might_be_pdf`, `is_pdf`, `pdf_text`, `Unreadable`.
  PDFs are read from their text layer with pypdf: at most 8 MB, 40 pages, 60,000
  characters; a scanned, protected, broken or too-large file is `Unreadable`.
- **Your code, `agents/discovery/search/phase2.py`:** `OpenWebEventSource.fetch` now
  passes a PDF through `pdf_as_text` (new, same file). Before, a PDF reached the page
  scorer and the Light Pull as its raw bytes decoded as text. An unreadable PDF comes
  back as an empty page with `meta["unreadable"]`, **never as an error**, because an
  error would put the whole host on the refused list for a day
  (`site_access.COOLDOWN["error"]`). Web pages and other downloads are unchanged.
- **`ghus-backend/requirements.txt`:** `pypdf==6.19.0`, the version
  `requirements-deploy.txt` already pins (the hosted image had it; a local backend
  venv did not).
- **Map side (Nouhaila's):** `src/map_agent/search_backend.py` uses the same package
  and now follows redirects within the same site (http to https, "www.", a moved
  page), at most 3, each new address checked for a public IP and robots.txt; a
  redirect to another site is still refused.
- **Tests:** `tests/test_page_reader.py`, `tests/test_map_research.py`,
  `ghus-backend/tests/agent/test_open_web_pdf.py`. Backend: 1,589 pass, 1 failure that
  predates this (`test_484_is_generated_from_the_reviewed_csv`). Platform: 940 pass,
  2 failures that predate this (Node not installed; `GHUS_DISCOVERY_PYTHON` in the
  local `.env`).
- **Checked live:** ADWR's 2022 Conservation Report through `OpenWebEventSource`
  (60,000 characters of text, was raw bytes); the CAP homepage's http-to-https
  redirect through the map's reader (was lost).

**Please check:** that nothing downstream of `OpenWebEventSource.fetch` relied on a
PDF's `content_type` staying `application/pdf` (it is now `text/plain`, with
`meta["format"] = "pdf"`).

## Steps 2-4, proposed (nothing built)

2. **Shared light pull.** Extend your reader to the full agreed list (today
   `COMMON_READ_FIELDS` never asks Description, Other Names, Topic, Parent
   Organization, Current Activities, Technical Focus, Technical Approach or Other
   Locations), choose each page's excerpt by the fields still missing, loosen the
   identity check for short names and abbreviations (3 of 7 false stops in the
   comparison: "ABWC", "CAP", "Maricopa Agricultural Center"), and give each old box a
   new-database column (`relevant_centers_programs`, `association_type`,
   `sector_geographic_scope`, `published_stage_or_trl` have none). The map then calls
   it for each selected card instead of filling fields in its extraction call.
3. **Shared query rules** for both planners: 3-6 words per query, never name an
   organization already known, include list pages (members, districts, programmes).
4. **Recall check** in the eval loop: an answer key per test topic, measured before
   and after each step.

Step 2 changes your reader, so it waits for your agreement on the design above.
