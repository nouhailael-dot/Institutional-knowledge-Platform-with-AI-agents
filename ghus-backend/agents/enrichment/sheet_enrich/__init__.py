"""Sheet enrichment agent: fills the empty fields of an organizations spreadsheet.

A standalone agent built only for enriching a spreadsheet of organizations (first
use: the historical COMPASS organizations, 4 Dec 2026). It is separate from the
Complete and Update agent (``agents/collection/actor_updates.py``) and never writes
the database: it reads an .xlsx whose columns are the light actor fields
(``field_definitions.json`` doc keys) and writes an enriched copy.

Per organization:

1. identity   - only when the website is empty: Claude Sonnet 5.5 with web search
                finds the official site, which is accepted only if the page itself
                names the organization.
2. pages      - the organization's own pages are fetched for free (home, about,
                research, programs, partners, funding, news...).
3. classify   - only when the category is empty: Sonnet picks the category and
                type from the catalog.
4. read       - one Sonnet call reads the pages and returns every field it can
                find, each with exact quotes and their URLs.
5. follow-up  - Sonnet with web search looks for important fields still missing.
6. verify     - code checks every quote against the page it cites; a value whose
                quotes are not on the page is never written.
7. check      - Claude Opus 5.5 checks the risky fields (category, parent,
                funding, founding year, UM6P/OCP link, description...) against
                their quotes and keeps, corrects or rejects each.
8. derive     - region from the state, source URLs from the evidence; GHUS notes
                are never touched.

Rules: empty cells are filled, filled cells are never overwritten (a different
finding goes to the "Proposed changes" sheet), missing evidence stays empty and is
listed as not found, and nothing is invented. Dry run is the default: it fetches
pages and estimates the cost without calling Claude.
"""
