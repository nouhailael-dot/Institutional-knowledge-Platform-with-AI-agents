"""The reader an organization update uses: the Light Pull rules, read wider (25 Nov 2026).

GHUS found updates did too little: three to five pages of 7,000 characters each
left most boxes "not found" (Carnegie Mellon: three pages, eight facts). An
update is asked for one organization already on the map, so it reads more of
that organization's OWN site - up to ten pages, three topic pages, longer page
text, four follow-up pages for the boxes still missing - with the same quote
check and evidence rules as the Light Pull (``light_pull_reader``). Discovery's
Light Pull for new candidates keeps its bound.

``improve_description`` (``description_upgrade``) runs on what this reader read.

29 Nov 2026 (GHUS: "bring the most data, a higher cost is fine"): for every box
still missing after its own pages, the reader looks further, in this order:

1. more of its own site - the pages whose links (or, failing that, whose sitemap
   addresses) best match the missing boxes (``field_specs`` page hints);
2. the public registers that can state those boxes - Wikidata, ROR, NSF,
   USAspending, IRS filings, SEC - only records provably this organization
   (``registries``), exact and free;
3. the web: each missing box's searches in turn (``field_specs``), until one
   finds it, pages naming the organization in full only.

Every answer, from any source, carries quotes checked against the page it names
and passes the same evidence rules; nothing is inferred.
"""

from __future__ import annotations

from agents.collection import field_specs
from agents.collection.light_pull_reader import LightPullReader

UPDATE_MAX_PAGES = 10
UPDATE_TOPIC_PAGES = 3
UPDATE_PAGE_CHARS = 12000
UPDATE_FOLLOWUP_PAGES = 6
UPDATE_MAX_TOKENS = 6000
UPDATE_SEARCHES_PER_BOX = 2


class UpdateReader(LightPullReader):
    """A Light Pull reader that reads more of the organization's own pages, then the
    public registers, then the web, for every box still missing."""

    max_pages = UPDATE_MAX_PAGES
    topic_pages = UPDATE_TOPIC_PAGES
    page_chars = UPDATE_PAGE_CHARS
    followup_pages = UPDATE_FOLLOWUP_PAGES
    seek_all_missing = True
    use_registries = True
    searches_per_box = UPDATE_SEARCHES_PER_BOX
    evidence_searches = field_specs.searches()

    def __init__(self, client, fetch, *, max_tokens: int = UPDATE_MAX_TOKENS, **kwargs):
        super().__init__(client, fetch, max_tokens=max_tokens, **kwargs)


class DefinitionsUpdateReader(UpdateReader):
    """The update reader with GHUS's approved field definitions (Complete and Update,
    2 Dec 2026): every box the "Field definitions" document defines for the
    organization's category is read with the document's wording, word for word
    (``field_definitions``); a box the document does not cover keeps its built-in
    instruction. Everything else - pages, registers, searches, the quote check - is
    the update reader's."""

    # 3 Dec 2026: the model is told the box descriptions are definitions to follow.
    system = UpdateReader.system + (
        " Each box's description is its definition, GHUS's approved wording where GHUS "
        "has approved one: follow it exactly.")

    def read(self, *, name: str, website: str, actor_category: str | None, **kwargs):
        from agents.collection import field_definitions
        from agents.collection.light_pull_reader import FIELD_CRITERIA

        approved = field_definitions.criteria("actor", category=actor_category)
        self.criteria = {**FIELD_CRITERIA,
                         **{key: text for key, text in approved.items() if key in FIELD_CRITERIA}}
        return super().read(name=name, website=website, actor_category=actor_category, **kwargs)
