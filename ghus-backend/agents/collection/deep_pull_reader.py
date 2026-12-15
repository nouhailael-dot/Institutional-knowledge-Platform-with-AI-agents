"""Read and search for a SELECTED set of Deep Pull boxes of one organisation.

Phase 10 built the Deep Pull gate (``deep_pull.actor_is_verified_for_topic``)
and its writer (``deep_pull.append_deep_pull``) but no reader, so a Deep Pull
could never run. This is that reader. It is the Light Pull reader with the
Deep boxes' criteria and instructions: the same three pages at most, the same
single model call, the same quote check - a quote that is not on the page it
names is not evidence, and the box is ``not_found``.

What the Deep boxes ask for comes from Architecture V2 section 5.2: selected,
topic-relevant detail on what the organisation does on the topic - never an
exhaustive record. Complete catalogues, portfolios and grant histories are a
Layer 3 specific ask, not a Deep Pull.

``select_fields`` keeps a Deep Pull selected: at most ``MAX_DEEP_FIELDS``
boxes, those with nothing recorded first, and always fewer than the
category's whole Deep schema (``deep_pull.validate_deep_request``).

7 Dec 2026 (GHUS: "run a deep pull and then the agent does a search for the
fields of the deep pull"): a Deep Pull no longer stops at three of its own
pages. It reads as wide as an organization update (``update_reader``): more of
its own site, then the own-site pages whose links or sitemap addresses best
match each Deep box still missing (``DEEP_PAGE_HINTS``), then the web - each
missing box's searches in turn (``DEEP_FIELD_SEARCHES``) until one finds it,
reading only pages that name the organisation in full. Every answer still
carries quotes checked against the page it names; nothing is inferred, and a
box no page states stays ``not_found``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from agents.collection.deep_pull import DEEP_FIELDS
from agents.collection.org_rules import ORG_SYSTEM
from agents.collection.update_reader import UpdateReader

# Selected, not exhaustive: one read answers at most this many boxes.
MAX_DEEP_FIELDS = 4

_SELECTED = (" Selected and topic-relevant only: at most five items, each named, those that "
             "matter most for the topic. Not a complete list.")

DEEP_FIELD_CRITERIA: dict[str, str] = {
    # ---- university_academic
    "topic_research_units": "Research centres and labs of this university that work on the "
                            "topic, each by name, with what it does on the topic." + _SELECTED,
    "topic_education_programs": "Degree, executive or professional education programmes on the "
                                "topic, each by name, with format, length and audience where a "
                                "page gives them." + _SELECTED,
    "applied_facilities": "Applied facilities on the topic - farms, testbeds, pilot plants, "
                          "demonstration sites - each by name." + _SELECTED,
    "funded_projects": "Funded projects on the topic, each with its name and the funder or "
                       "amount a page gives." + _SELECTED,
    "industry_international_collaborations": "Named industry partners and partners outside the "
                                             "United States it collaborates with on the topic."
                                             + _SELECTED,
    "commercialization_units": "Its technology-transfer office, accelerator, incubator or "
                               "venture unit, by name.",
    "exchange_programs": "Named student or faculty exchange programmes relevant to the topic.",
    "recurring_events": "Events it holds regularly on the topic (an annual conference, a "
                        "yearly summit), each by name, with how often a page says it is held.",
    "topic_specific_programs": "Extension, outreach or other programmes specific to the topic "
                               "(e.g. an agriculture extension programme when the topic is "
                               "agriculture), each by name." + _SELECTED,
    # ---- research_center
    "research_themes": "Its research themes on the topic, as a page names them.",
    "recent_projects_outputs": "Recent projects or outputs on the topic (a report, a "
                               "prototype, a dataset), each named, with the date a page gives."
                               + _SELECTED,
    "validation_facilities": "Applied or validation facilities it runs (test beds, pilot "
                             "lines, labs open to partners), each by name.",
    "funded_initiatives": "Funded initiatives on the topic, each with its name and the funder "
                          "or amount a page gives." + _SELECTED,
    "collaborations": "Named organisations it collaborates with on the topic." + _SELECTED,
    "fellowships": "Named fellowships or residencies it offers.",
    "spinouts": "Companies spun out of it, each by name.",
    "scale": "A figure for its scale a page gives (staff, researchers, budget, area, "
             "capacity), with the unit as written.",
    "events": "Events it holds on the topic, each by name and date where a page gives it."
              + _SELECTED,
    # ---- national_laboratory
    "programs_flagship_projects": "Its programmes and flagship projects on the topic, each by "
                                  "name." + _SELECTED,
    "user_facilities": "User facilities it operates that outside researchers can use, each by "
                       "name.",
    "workforce_training": "Workforce or training programmes it runs, each by name.",
    "technology_transfer": "Its technology-transfer or licensing office or programme, by name, "
                           "with what it offers.",
    "international_programs": "Programmes with partners outside the United States, each by "
                              "name and partner.",
    # ---- applied_facility
    "testing_methods": "What is tested there and how - the methods, standards or conditions a "
                       "page names.",
    "deployments_partners": "Named deployments and the partners or clients it works with."
                            + _SELECTED,
    "monitoring_capabilities": "What it can measure or monitor (instruments, sensors, data "
                               "it collects), as a page names it.",
    "public_events": "Public events it hosts (open days, demonstrations), each by name and date "
                     "where given.",
    "funding": "Who funds it, or a funding amount a page gives for it, with the funder's name.",
    # ---- hospital_clinical
    "clinical_programs": "Clinical programmes on the topic, each by name." + _SELECTED,
    "research_programs": "Research programmes on the topic, each by name." + _SELECTED,
    "digital_health_ai_units": "Its digital health, data science or AI units, each by name, "
                               "with what each does.",
    "medical_education": "Medical education, residency or training programmes relevant to the "
                         "topic, each by name.",
    "partnerships": "Named partners on the topic and what the partnership does." + _SELECTED,
    "global_health_programs": "Programmes outside the United States, each by name and country.",
    # ---- company
    "relevant_products": "Its products or services on the topic, each by name - not the whole "
                         "portfolio." + _SELECTED,
    "rd_innovation": "Its R&D or innovation initiatives on the topic: a named lab, centre, "
                     "programme or investment.",
    "industrial_sites": "Named plants, sites or facilities relevant to the topic, with where "
                        "each is.",
    "topic_funding": "Funding it received or committed on the topic: an amount, a grant, a "
                     "named funder or a named investment.",
    "public_sustainability_commitments": "A public commitment on the topic a page states, with "
                                         "its target and year (e.g. 'net zero by 2040').",
    "corporate_training": "Training programmes it runs on the topic, each by name.",
    # ---- startup
    "technical_approach_maturity": "How its technology works, and the evidence a page gives of "
                                   "its maturity (a TRL, a pilot, a certification, a product "
                                   "on sale).",
    "pilots_deployments": "Named pilots or deployments, with the partner or site." + _SELECTED,
    "funding_rounds_investors": "Its funding rounds (stage, amount, date) and the investors a "
                                "page names.",
    "public_ip_when_needed": "Patents or patent applications a page states, each by number or "
                             "title.",
    # ---- innovation_platform
    "programs_cohorts": "Its programmes or cohorts on the topic, each by name and year."
                        + _SELECTED,
    "linked_supported_startups": "Startups it supports on the topic, each by name."
                                 + _SELECTED,
    "corporate_investor_connections": "Named corporate partners and investors connected to it.",
    "facilities_offered": "Facilities it offers participants (lab space, prototyping, "
                          "co-working), as a page names them.",
    # ---- investor
    "linked_selected_investments": "Its investments on the topic, each by company name."
                                   + _SELECTED,
    "university_accelerator_relationships": "Named universities and accelerators it works "
                                            "with.",
    "programs_run": "Programmes it runs (a fellowship, an accelerator, a challenge), each by "
                    "name.",
    # ---- government
    "programs_funding_opportunities": "Its programmes and funding opportunities on the topic, "
                                      "each by name, with amounts where given." + _SELECTED,
    "public_initiatives": "Its public initiatives on the topic, each by name and year."
                          + _SELECTED,
    "operated_facilities": "Facilities it operates, each by name.",
    "relevant_policy_context": "A law, plan or policy on the topic a page names (by title and "
                              "year) that this agency administers or carries out.",
    # ---- foundation_nonprofit
    "selected_grants": "Grants it made on the topic, each with the recipient and the amount or "
                       "year a page gives." + _SELECTED,
    "linked_supported_organizations": "Organisations it supports on the topic, each by name."
                                      + _SELECTED,
    "international_activity": "Its work outside the United States: named programmes, partners "
                              "or countries.",
    # ---- association_network
    "working_groups_standards": "Its working groups, committees or standards on the topic, "
                                "each by name." + _SELECTED,
    "key_reports": "Reports it published on the topic, each by title and year." + _SELECTED,
}

# Where each Deep box is looked for when the first pages are silent: the words of
# its own-site links most likely to state it, then web searches, best first.
# {name} is the organisation's quoted name, {topic} the sector, {year} this year.
_EVENTS = ("events", "conference", "symposium", "workshop", "summit")
_PARTNERS = ("partners", "partnerships", "collaborations", "industry", "alliances")
_FUNDED = ("projects", "grants", "funded", "awards", "funding")
_FACILITIES = ("facilities", "labs", "laboratories", "core-facilities", "equipment")
_PROGRAMS = ("programs", "programmes", "initiatives", "projects")

DEEP_PAGE_HINTS: dict[str, tuple[str, ...]] = {
    # ---- university_academic
    "topic_research_units": ("research", "centers", "institutes", "labs", "departments"),
    "topic_education_programs": ("academics", "degrees", "programs", "graduate", "courses"),
    "applied_facilities": _FACILITIES + ("testbed", "pilot"),
    "funded_projects": _FUNDED,
    "industry_international_collaborations": _PARTNERS + ("international", "global"),
    "commercialization_units": ("innovation", "technology-transfer", "tech-transfer",
                                "commercialization", "ventures", "incubator"),
    "exchange_programs": ("exchange", "study-abroad", "international", "visiting"),
    "recurring_events": _EVENTS,
    "topic_specific_programs": _PROGRAMS,
    # ---- research_center
    "research_themes": ("research", "themes", "focus-areas", "areas", "thrusts"),
    "recent_projects_outputs": ("projects", "publications", "news", "reports"),
    "validation_facilities": _FACILITIES + ("testbed", "demonstration"),
    "funded_initiatives": _FUNDED + ("initiatives",),
    "collaborations": _PARTNERS,
    "fellowships": ("fellowships", "fellows", "scholarships", "postdoc"),
    "spinouts": ("spinouts", "spin-offs", "startups", "ventures", "commercialization"),
    "scale": ("about", "facts", "at-a-glance", "by-the-numbers", "people"),
    "events": _EVENTS,
    # ---- national_laboratory
    "programs_flagship_projects": _PROGRAMS + ("research",),
    "user_facilities": ("user-facilities", "facilities", "user-programs", "capabilities"),
    "workforce_training": ("education", "internships", "training", "workforce", "careers"),
    "technology_transfer": ("technology-transfer", "partnerships", "licensing",
                            "commercialization", "industry"),
    "international_programs": ("international", "global", "partnerships"),
    # ---- applied_facility
    "testing_methods": ("testing", "services", "capabilities", "methods", "standards"),
    "deployments_partners": ("projects", "deployments", "partners", "case-studies"),
    "monitoring_capabilities": ("monitoring", "capabilities", "data", "sensors"),
    "public_events": _EVENTS + ("tours", "open-house"),
    "funding": ("funding", "sponsors", "supporters", "grants", "about"),
    # ---- hospital_clinical
    "clinical_programs": ("programs", "services", "departments", "centers", "specialties"),
    "research_programs": ("research", "clinical-trials", "institutes", "programs"),
    "digital_health_ai_units": ("digital-health", "ai", "innovation", "informatics", "data-science"),
    "medical_education": ("education", "residency", "fellowships", "training", "school"),
    "partnerships": _PARTNERS,
    "global_health_programs": ("global-health", "international", "global"),
    # ---- company
    "relevant_products": ("products", "solutions", "technology", "services"),
    "rd_innovation": ("innovation", "research", "r-d", "technology", "labs"),
    "industrial_sites": ("locations", "facilities", "plants", "sites", "operations"),
    "topic_funding": ("investors", "news", "press", "funding", "grants"),
    "public_sustainability_commitments": ("sustainability", "esg", "climate", "impact",
                                          "responsibility"),
    "corporate_training": ("training", "academy", "education", "careers", "learning"),
    # ---- startup
    "technical_approach_maturity": ("technology", "how-it-works", "solution", "science"),
    "pilots_deployments": ("pilots", "projects", "case-studies", "customers", "news"),
    "funding_rounds_investors": ("investors", "news", "press", "funding", "about"),
    "public_ip_when_needed": ("patents", "technology", "ip", "science"),
    # ---- innovation_platform
    "programs_cohorts": ("programs", "accelerator", "cohort", "apply", "incubator"),
    "linked_supported_startups": ("portfolio", "startups", "companies", "cohort", "alumni"),
    "corporate_investor_connections": ("partners", "sponsors", "investors", "corporate"),
    "facilities_offered": ("facilities", "space", "labs", "amenities", "coworking"),
    # ---- investor
    "linked_selected_investments": ("portfolio", "investments", "companies"),
    "university_accelerator_relationships": ("partners", "programs", "university", "ecosystem"),
    "programs_run": ("programs", "accelerator", "fellowship", "initiatives"),
    # ---- government
    "programs_funding_opportunities": ("funding", "grants", "programs", "opportunities", "loans"),
    "public_initiatives": ("initiatives", "programs", "projects", "plans"),
    "operated_facilities": ("facilities", "locations", "sites", "labs", "operations"),
    "relevant_policy_context": ("policy", "plans", "regulations", "laws", "strategy"),
    # ---- foundation_nonprofit
    "selected_grants": ("grants", "grantees", "awarded", "funding", "impact"),
    "linked_supported_organizations": ("grantees", "partners", "portfolio", "supported"),
    "international_activity": ("international", "global", "countries", "where-we-work"),
    # ---- association_network
    "working_groups_standards": ("working-groups", "committees", "standards", "councils",
                                 "task-forces"),
    "key_reports": ("reports", "publications", "resources", "research", "library"),
}

DEEP_FIELD_SEARCHES: dict[str, tuple[str, ...]] = {
    # ---- university_academic
    "topic_research_units": ("{name} {topic} research center institute lab",
                             "{name} {topic} research"),
    "topic_education_programs": ("{name} {topic} degree program", "{name} {topic} courses"),
    "applied_facilities": ("{name} {topic} facility testbed pilot plant",
                           "{name} {topic} laboratory facility"),
    "funded_projects": ("{name} {topic} grant awarded {year}", "{name} {topic} funded project"),
    "industry_international_collaborations": ("{name} {topic} partnership industry",
                                              "{name} {topic} international collaboration"),
    "commercialization_units": ("{name} technology transfer office startups",
                                "{name} innovation center incubator {topic}"),
    "exchange_programs": ("{name} {topic} exchange program", "{name} visiting scholars {topic}"),
    "recurring_events": ("{name} {topic} annual conference", "{name} {topic} symposium {year}"),
    "topic_specific_programs": ("{name} {topic} program initiative",
                                "{name} {topic} initiative"),
    # ---- research_center
    "research_themes": ("{name} research areas {topic}", "{name} {topic} research focus"),
    "recent_projects_outputs": ("{name} {topic} project {year}", "{name} {topic} report {last_year}"),
    "validation_facilities": ("{name} test facility {topic}", "{name} demonstration facility"),
    "funded_initiatives": ("{name} {topic} grant {year}", "{name} {topic} funding awarded"),
    "collaborations": ("{name} {topic} partnership", "{name} collaboration {topic}"),
    "fellowships": ("{name} fellowship {topic}", "{name} fellows program"),
    "spinouts": ("{name} spinout company", "{name} startup spin-off {topic}"),
    "scale": ("{name} researchers staff budget", "{name} annual report"),
    "events": ("{name} {topic} conference {year}", "{name} {topic} workshop"),
    # ---- national_laboratory
    "programs_flagship_projects": ("{name} {topic} program", "{name} {topic} flagship project"),
    "user_facilities": ("{name} user facility", "{name} {topic} user facility"),
    "workforce_training": ("{name} internship training program {topic}",
                           "{name} workforce development"),
    "technology_transfer": ("{name} technology transfer licensing {topic}",
                            "{name} industry partnership {topic}"),
    "international_programs": ("{name} international partnership {topic}",
                               "{name} international program"),
    # ---- applied_facility
    "testing_methods": ("{name} testing services {topic}", "{name} test methods capabilities"),
    "deployments_partners": ("{name} {topic} deployment partner", "{name} {topic} pilot project"),
    "monitoring_capabilities": ("{name} monitoring {topic}", "{name} sensors data {topic}"),
    "public_events": ("{name} open house tour", "{name} {topic} event {year}"),
    "funding": ("{name} funded by", "{name} funding grant {topic}"),
    # ---- hospital_clinical
    "clinical_programs": ("{name} {topic} clinical program", "{name} {topic} center"),
    "research_programs": ("{name} {topic} research program", "{name} {topic} clinical trial"),
    "digital_health_ai_units": ("{name} digital health AI", "{name} artificial intelligence center"),
    "medical_education": ("{name} {topic} residency fellowship", "{name} medical education {topic}"),
    "partnerships": ("{name} {topic} partnership", "{name} partners with {topic}"),
    "global_health_programs": ("{name} global health program", "{name} international health {topic}"),
    # ---- company
    "relevant_products": ("{name} {topic} product", "{name} {topic} solution"),
    "rd_innovation": ("{name} {topic} research and development", "{name} {topic} innovation center"),
    "industrial_sites": ("{name} plant facility {topic}", "{name} manufacturing site United States"),
    "topic_funding": ("{name} {topic} investment {year}", "{name} {topic} grant award"),
    "public_sustainability_commitments": ("{name} sustainability commitment {topic}",
                                          "{name} {topic} target 2030"),
    "corporate_training": ("{name} {topic} training program", "{name} academy training"),
    # ---- startup
    "technical_approach_maturity": ("{name} technology how it works", "{name} {topic} pilot TRL"),
    "pilots_deployments": ("{name} pilot deployment {topic}", "{name} customer {topic} {year}"),
    "funding_rounds_investors": ("{name} raises funding round", "{name} seed series investors"),
    "public_ip_when_needed": ("{name} patent", "{name} patent {topic}"),
    # ---- innovation_platform
    "programs_cohorts": ("{name} accelerator cohort {year}", "{name} {topic} program"),
    "linked_supported_startups": ("{name} portfolio startups {topic}",
                                  "{name} cohort companies {year}"),
    "corporate_investor_connections": ("{name} corporate partners sponsors",
                                       "{name} investor network"),
    "facilities_offered": ("{name} lab space facilities", "{name} coworking space"),
    # ---- investor
    "linked_selected_investments": ("{name} portfolio {topic}", "{name} invests in {topic}"),
    "university_accelerator_relationships": ("{name} university partnership",
                                             "{name} accelerator partnership"),
    "programs_run": ("{name} program fellowship accelerator", "{name} {topic} program"),
    # ---- government
    "programs_funding_opportunities": ("{name} {topic} funding opportunity",
                                       "{name} {topic} grant program {year}"),
    "public_initiatives": ("{name} {topic} initiative", "{name} {topic} plan"),
    "operated_facilities": ("{name} facility {topic}", "{name} operates facilities"),
    "relevant_policy_context": ("{name} {topic} policy plan", "{name} {topic} rule regulation"),
    # ---- foundation_nonprofit
    "selected_grants": ("{name} grant {topic} {year}", "{name} awards grant {topic}"),
    "linked_supported_organizations": ("{name} grantees {topic}", "{name} supports {topic}"),
    "international_activity": ("{name} international program {topic}",
                               "{name} global work countries"),
    # ---- association_network
    "working_groups_standards": ("{name} working group {topic}", "{name} {topic} standard committee"),
    "key_reports": ("{name} {topic} report {year}", "{name} {topic} report {last_year}"),
}

DEEP_SEARCHES_PER_BOX = 2

# 14 Dec 2026 (agent optimization 7): the organisation rules every reader uses
# (``org_rules``), with the Deep Pull's own scope added.
DEEP_RULES = """

6. Deep Pull boxes
GHUS has verified this organisation for the topic. The Deep Pull is selected and topic-relevant: it describes what this organisation does ON THE TOPIC, never a general profile and never a complete catalogue. A box is stated only when a page states it about THIS organisation and the topic: its own web pages first, then pages a web search found that name it. A list names at most five items, those that matter most for the topic, separated by semicolons. Give each item (a project, report, standard, programme, facility or capability) by its name, then, where a page states them, this organisation's role in it, its date and whether it is current, planned or completed. Each item must be in the quotes: give a quote for every item."""
_SYSTEM = ORG_SYSTEM + DEEP_RULES


class DeepPullReader(UpdateReader):
    """The update reader, answering the Deep boxes: its own pages read wide, then
    the own-site pages and web searches for every Deep box still missing. Gated and
    written elsewhere: this only reads (``actor_updates`` checks the gate before and
    after)."""

    criteria = DEEP_FIELD_CRITERIA
    definitions_layer = "deep"
    system = _SYSTEM
    tool_name = "fill_deep_pull_boxes"
    tool_description = "Answer every selected Deep Pull box from these pages only."
    box_page_hints = DEEP_PAGE_HINTS
    evidence_searches = DEEP_FIELD_SEARCHES
    searches_per_box = DEEP_SEARCHES_PER_BOX
    seek_all_missing = True
    # The public registers state Light boxes (founding year, location, funding),
    # never a Deep one: not consulted.
    use_registries = False

    def _judge(self, result, key, answer, texts, partial, **kwargs) -> None:
        """Every item of a Deep box must be in its quotes (agent optimization 8.3): an item
        riding on another item's quote is dropped; the box keeps the rest."""
        super()._judge(result, key, answer, texts, partial, **kwargs)
        got = result.evidence.get(key) or {}
        value = got.get("value")
        if got.get("collection_state") != "found" or not isinstance(value, str):
            return
        kept, dropped = deep_items_supported(value, got.get("quotes") or [])
        if not kept:
            result.evidence[key] = {**got, "collection_state": "not_found", "value": None}
            result.rejected[key] = "no item of the answer is in the quotes given"
        elif dropped:
            result.evidence[key] = {**got, "value": "; ".join(kept),
                                    "dropped_entries": [f"not in the quotes: {d}"[:200]
                                                        for d in dropped]}

    def _missing(self, result, wanted: Sequence[str], actor_category: str | None) -> list[str]:
        """Every selected Deep box no page has stated yet, in the order selected."""
        return [key for key in wanted
                if (result.evidence.get(key) or {}).get("collection_state") != "found"]


def deep_items_supported(value: str, quotes: Sequence[str]) -> tuple[list[str], list[str]]:
    """The items of a Deep box (split on semicolons or lines) that its quotes support,
    and those they do not. One item is judged by the reader's quote check alone."""
    from agents.common.fact_parts import part_supported

    items = [i.strip(" .") for i in re.split(r"\s*(?:;|\n)\s*", value) if i.strip(" .")]
    if len(items) < 2:
        return items, []
    said = " ".join(str(q) for q in quotes)
    kept = [i for i in items if part_supported(_item_name(i), said)]
    return kept, [i for i in items if i not in kept]


def _item_name(item: str) -> str:
    """An item's name: what comes before its role, date or status."""
    return re.split(r"\s+[-\u2013\u2014(]\s*|,\s+", item, maxsplit=1)[0]


def deep_schema(actor_category: str | None) -> list[str]:
    """The category's Deep boxes, or none for a category with no Deep schema."""
    return list(DEEP_FIELDS.get(actor_category or "", ()))


def select_fields(actor_category: str | None, current: Mapping[str, Mapping],
                  *, wanted: Sequence[str] = (), limit: int = MAX_DEEP_FIELDS) -> list[str]:
    """A selected, non-exhaustive set: boxes asked for first, then those with nothing
    recorded, then the oldest - never the whole schema."""
    schema = deep_schema(actor_category)
    if not schema:
        return []
    limit = max(1, min(int(limit), len(schema) - 1 if len(schema) > 1 else 1))
    asked = [f for f in wanted if f in schema]

    def empty_first(key: str) -> tuple[int, str]:
        row = current.get(key) or {}
        found = row.get("collection_state") == "found"
        return (1 if found else 0, str(row.get("retrieved_at") or ""))

    rest = sorted((f for f in schema if f not in asked), key=empty_first)
    return [*asked, *rest][:limit]
