# One search process for Explore and Map and for Monitor (16 Dec 2026)

**From:** Nouhaila. **For:** Ismail, who owns Monitor, its readers and `ghus-backend/`.
**Status:** step 1 committed (a446d20). Step 2 (a) and (d) and the shared HTML reader built and tested on 16 Dec, not committed; the rest of step 2 and steps 3-4 proposed.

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

2. **Shared light pull**, built on your reader.

   **Already done by you (16 Dec, `43616d6`):** Current Activities, Technical Focus,
   Technical Approach, Other Names and Other Sectors are read for every organization;
   the old per-category project boxes read into Current Activities and a research
   centre's research focus into Technical Focus; Other Names only when quoted, Other
   Sectors only GHUS's sectors. Each field's page hints already choose pages by field.

   **Still to do:**

   a. **The field list comes from the agreed fields file, not from code** (Nouhaila,
      16 Dec). Today `field_definitions.json` gives only the *wording*:
      `approved_criteria` takes a definition only `if key in base`, so a field in the
      file but not on the code's list (`COMMON_READ_FIELDS`, `EVERY_ORGANIZATION`,
      `CATEGORY_LIGHT_FIELDS`) is never asked. Per category the file has 27-30 light
      fields; the reader asks 12-15. Proposed: the reader asks every light field of the
      organization's category in the file, minus one short, written-down list of fields
      not read from pages:
      - set by the search or the card: name, website, category, category type, primary
        sector, source URL;
      - the address: city, state, country, region (read through the Location box);
      - written by people: GHUS notes, the reviewer's category note;
      - built from other fields: the funding summary (from the Funding Signal entries).

      Then a change to the file changes what both the map and Monitor look for, with no
      code change, and **Description and Parent Organization**, in the file for every
      category and never asked today, are read.
   b. **Follow-up searches for the new fields.** Technical Focus, Technical Approach,
      Other Names and Other Sectors are `sought=False`: when the organization's own site
      does not state them, nothing searches further. Deliberate, to save money? If so,
      say so in the field's spec.
   c. **Three old boxes still have nowhere to go:** association Type, Sector Focus and
      Geographic Scope, startup Stage or TRL (MyLand's stage was found in the comparison
      and dropped). A new-database column each, or a decision to drop them (with (a),
      the file decides).
   d. **The identity check is too strict.** `names_this_organisation` needs every
      distinct word of the name on the page, so a page naming it by its short name or
      acronym fails: 3 of the 7 false stops in the comparison ("ABWC", "CAP",
      "Maricopa Agricultural Center"). Accept its Other Names and the acronym too.
   e. **The map uses it** (Nouhaila's side): for each selected card, instead of
      filling fields in its single extraction call, where no value is checked against a
      quote. Starts once (a) is in.
   f. **Text cut per page:** 16,000 characters on Monitor's side, 3,500 per page in the
      map. The smaller part of the field-aware excerpt; measure with the recall check
      before changing.

   (a) to (d) are your code and wait for your agreement; (e) is the map's.
3. **Shared query rules** for both planners: 3-6 words per query, never name an
   organization already known, include list pages (members, districts, programmes).
4. **Recall check** in the eval loop: an answer key per test topic, measured before
   and after each step.

## Built on 16 Dec (afternoon), in your files too - please review

Nouhaila asked for these three before your agreement; each keeps your code's structure and
only changes where its inputs come from. Tests on both sides pass (the same 3 old failures).

1. **The field list comes from the file** (step 2a). `writer/boxes.py` (repository root,
   beside `BOX_COLUMNS`) now has `agreed_boxes(category)`, `column_of(box)`, `READ_AS`,
   `NOT_FROM_PAGES`, `NOT_READ_YET` and `unread_fields`. It loads your
   `field_definitions.py` by its file path, so `STORAGE` stays in one place.
   - Your `directory_updates.read_fields`, `category_read_fields` and `column_of` call it.
     `EVERY_ORGANIZATION` is kept (tests use it); every box in it is in the file anyway.
   - Now read: Description, Parent Organization, Operated By (its own box: it shared
     `parent_name` with Parent Organization, so a national lab's operator would have been
     saved as its parent), and for nonprofits Financial Scale and Tax-Exempt Status
     (`STORAGE` entries added, ProPublica as their register). New `FieldSpec`s for these
     five, `sought=False` except the two register fields.
   - `BOX_COLUMNS`: `parent_name -> parent_organization`,
     `published_stage_or_trl -> development_stage` (both had columns and were dropped).
   - No longer read: `association_type`, `sector_geographic_scope`,
     `investor_type_headquarters`, `platform_type_operator`, `sector_focus` - not in the
     file and with no column, so they were paid for and dropped (step 2c, decided by the
     file).
   - Not read yet, said in `NOT_READ_YET`: Other Locations and Multi-location (the
     Location box reads one address).
   - Explore and Map asks the same list in the file's words (`actor_profile.DETAIL_FIELDS`,
     about 6,500 more prompt tokens per extraction call, about $0.05 a map), and its save
     (`src/map_writes._agreed_details`) now writes them to their columns through the same
     `column_of`, shaped as the Directory's Edit shapes them (`src/org_fields.edited_value`).
     Before, a map card's category facts and rankings were never saved on the new database.
2. **One naming rule** (step 2d): `page_reader/naming.py`. Your `quote_names_itself` and
   `check_record`'s "no page names it" use it, with the record's other names passed like
   `sector_names` (`reader.other_names`, set in `directory_updates` and `directory_found`).
   Full name, a part of a compound name, the name without a parent's short prefix ("UA"),
   an other name, an acronym in capitals, or a link to its website; shared words never.
   The comparison's three false stops ("ABWC", "CAP", "Maricopa Agricultural Center") now
   pass; "The Water Council" still does not match "water council". `names_in_full` and
   `site_access.identity` are unchanged.
3. **One HTML reader** (step 1, finished): `page_reader/html.py` is your
   `_visible_html_text`, `_footer_text` and `page_facts.page_text`, moved unchanged; those
   three now call it, so your quote checks read exactly the same text. Explore and Map
   reads it too instead of its own parser (the CAP homepage: 3,492 characters starting with
   its title and description, against 10,275 with its menus). `beautifulsoup4` added to the
   platform's `requirements.txt` (the deploy image had it).

Still open in step 2: (b) follow-up searches for the `sought=False` fields, (e) the map
calling your reader for its cards, (f) the text cut. Also: boxes that still hold two agreed
fields in one column (hospital type and scale, company public/private and size, founding
year and location, fund size and assets, investment sector and stage), and the map still
asks Funding Summary directly though the file builds it from the Funding Signal entries.
