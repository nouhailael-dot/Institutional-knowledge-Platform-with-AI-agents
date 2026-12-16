# Light pull comparison: map-style call vs Ismail's reader, 15 Dec 2026

**Question (Nouhaila):** which way of reading an organization gives better light pull fields?

- **Organizations:** the 7 of the Arizona farm-water organizations map (paid test of 14 Dec,
  `docs/evals/fixtures/explore_map_maps.json`).
- **A, map-style call:** one Sonnet 5.5 call per organization, asking every agreed light pull
  field (`ghus-backend/agents/collection/definitions/field_definitions.json`, the same wording as
  Field definitions-2) with its definition as the instruction, plus a page and an exact quote for
  each value. Pages: the ones B read plus the map card's own sources. No checks after the answer.
- **B, Ismail's reader:** `DefinitionsUpdateReader`, built as Monitor builds it
  (`light_pull_candidates._reader`, $1.50 ceiling per organization, answer cache off): own site,
  identity check, then registers and web searches for missing boxes, every quote checked against
  its page.
- Same name, website, category and category type for both. Nothing written to any database.
  Scratch scripts and raw answers:
  `/private/tmp/claude-502/-Users-ghus--claude-spares-spare-guYBIf/3e621f1a-b27e-49ca-aa7a-3cdad5d34b64/scratchpad/compare/`.
- **Judged by hand** (Claude): each value against the page and quote it gave, and against its
  field's definition. Correct = stated on the page and fits the definition; Partly = stated but
  incomplete or in the wrong field; Wrong = not stated (inferred, no quote, another organization,
  or not this organization's own milestone).

## Result

| | A, map-style | B, Ismail's reader |
|---|---|---|
| Light pull fields filled (7 organizations) | 76 | 31 |
| **Correct** | **61** | **29** |
| Partly | 2 | 2 |
| **Wrong** | **13 (17%)** | **0** |
| Cost | $0.45 | $0.60 |
| Time per organization | 4-11 s | 12-77 s |

Spent in all: **$1.83** (B was run twice: the first run gave the category type as its label
instead of its code; results barely changed, the second run is the one counted).

### By organization (correct / filled)

| Organization | A | B | B stopped early? |
|---|---|---|---|
| UA Maricopa Agricultural Center | 9 / 11 | 4 / 4 | Yes: "the quote given for its identity does not name the organisation" |
| UA Cooperative Extension Water Irrigation Efficiency Program | 7 / 12 | 3 / 3 | Yes: "only listed by name… no dedicated page" |
| Water Conservation Management Program | 12 / 15 | 5 / 5 | Yes: it is a programme guided by Buckeye Valley NRCD |
| MyLand | 12 / 13 | 9 / 10 | No |
| Agribusiness & Water Council of Arizona | 5 / 6 | 2 / 2 | Yes: "quote does not name the organisation" |
| Southern Arizona Water Users Association | 8 / 10 | 3 / 4 | No |
| Central Arizona Water Conservation District | 8 / 9 | 3 / 3 | Yes: "quote does not name the organisation" |

## What A got wrong (13)

| Kind | Count | Examples |
|---|---|---|
| Inferred, not stated | 5 | Multi-Location "No" from a single address (4 times; CAWCD runs a 336-mile canal with many sites); University "Public" from a copyright line naming the Board of Regents |
| Value with no quote | 4 | WIEP current activities, recent activity, funding signal; SAWUA current activities |
| Another organization | 2 | WIEP: description and parent are Cooperative Extension's as a whole, not the programme's |
| Not its own milestone | 1 | WCMP recent activity: ADWR's Fifth Management Plan taking effect |
| Malformed answer | 1 | SAWUA: current activities returned as one JSON string with stray `page`/`quote` keys |

All 13 are the kind B's own checks catch: a value whose quote is not on its page is dropped, yes/no
fields need a statement, and the identity check flags pages about another organization.

## What B missed

- **It stopped early on 5 of 7** (no own-site follow-up, registers or web search). Three of the five
  are false alarms: MAC, ABWC and CAWCD pages do name them (by short name or abbreviation: "Maricopa
  Agricultural Center", "ABWC", "CAP"). The two others (WIEP, WCMP) are real: both are programmes,
  not organizations, which the map card did not notice.
- **It never asks** Description, Other Names, Topic, Parent Organization, Current Activities,
  Technical Focus, Technical Approach or Other Locations (not in `COMMON_READ_FIELDS`); A filled
  these 33 times, 29 of them correct.
- **Missed facts on pages it read:** MyLand's $23 million round of January 2025 (only a $50,000
  grant kept); SAWUA's named members and its agricultural member types; CAWCD's binational
  conservation projects with Mexico; WCMP's ADWR operating grant (its check rejected it).
- **Old boxes with no column on the new database:** `relevant_centers_programs`,
  `association_type`, `sector_geographic_scope`, `published_stage_or_trl` (MyLand's development
  stage was found but has nowhere to go).

## Conclusion

- **A finds twice as much, B is never wrong.** A's 13 errors are all of kinds B already checks with
  code, at no extra AI cost.
- **Best of both:** ask every agreed field (A's list and single call), then run B's checks on the
  answer: quote on its page for every value and every entry, yes/no only when stated, the identity
  check. On these 7 organizations that would have kept about 61 correct values and dropped all 13
  wrong ones.
- **B's identity check is too strict** for a short name or abbreviation (3 of 7 here). That is
  Ismail's code and affects Monitor today.

Limits: 7 organizations, one judge, A read the pages B chose (so page choice was the same), and A
had no follow-up searches for missing fields.
