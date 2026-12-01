"""The versioned mapping between Data Feed template columns and the V2 schema.

One ``Field`` per template column: its exact header, the canonical key it is
staged under, whether it is required, its controlled vocabulary, and where an
admitted record keeps it (``target``). The templates, the parser, the
validator, the manual forms and the Field Guide are all made from this list,
so a column cannot mean one thing in the spreadsheet and another on the form.

Only user-editable import fields are here. Database ids, audit timestamps, fact
pointers, verification events, run ids and status are never columns: the
system sets them, and a record always starts waiting for Review.

Changing a column changes ``TEMPLATE_VERSION``; files made from an older
version are refused with a message to download the current template.
"""

from __future__ import annotations

from dataclasses import dataclass

TEMPLATE_VERSION = "2026-12-01.1"
# 12 Nov 2026: the columns the Ecosystem Directory shows and GHUS Notes were
# added; a file from the 2 Nov template has a subset of them and still reads.
# 29 Nov 2026: the headers use the platform's own names (Title Case), and the
# columns with no place in the database are gone. Older files still read: their
# old headers are recognised (OLD_HEADERS) and their retired columns are ignored.
# 1 Dec 2026: each template matches its table (actor, person, event). The
# startup's column is the table's Stage or TRL (published_stage_or_trl, back since
# migration 860); people gain Email (person.email) and lose Sector, which no
# person table keeps.
ACCEPTED_TEMPLATE_VERSIONS = (TEMPLATE_VERSION, "2026-11-29.1", "2026-11-12.1", "2026-11-02.1")
RECORD_TYPES = ("actor", "person", "event")
TYPE_LABELS = {"actor": "Organizations", "person": "People", "event": "Events"}
# Templates made before 2026-11-01 keep their old sheet, column and label names.
LEGACY_SHEET_NAMES = {"actor": "Actors"}
LEGACY_HEADERS = {"actor category": "category"}
# Headers of older templates, read as today's (29 Nov 2026). Case never matters.
OLD_HEADERS = {
    "actor": {
        "official name": "name",
        "organization category": "category",
        "category note": "classification note",
        "additional sectors": "other sectors",
        "relationship to parent": "link type",
        "international connection": "international / africa / morocco connection",
        "primary technical focus": "technical focus",
        "university: unit and its work on the topic": "university: relevant school / department / lab on the topic",
        "university: land-grant designation": "university: land-grant or other designation",
        "university: relevant centres and programmes": "university: main relevant centers and programs",
        "research centre: parent and type": "research center: parent and center type",
        "research centre: research focus": "research center: research focus on the topic",
        "research centre: active projects": "research center: active or recent projects",
        "research centre: main funders": "research center: main funders",
        "national lab: formal designation": "national lab: formal designation confirmed",
        "national lab: programme area": "national lab: relevant program area",
        "facility: type and operator": "facility: facility type and operator",
        "facility: what it tests": "facility: what it tests or demonstrates",
        "facility: current project": "facility: a current project",
        "hospital: clinical research focus": "hospital: clinical or research focus on the topic",
        "hospital: current initiative": "hospital: a current initiative",
        "company: ownership and size": "company: public or private and size",
        "company: segment or product on the topic": "company: relevant business segment or product",
        "company: where it operates in the us": "company: where it operates in the mapped geography",
        "startup: technology and problem": "startup: technology and problem addressed",
        "startup: development stage": "startup: stage or trl",
        "startup: founded (year and place)": "startup: founding year and location",
        "startup: pilot or customer": "startup: pilot or customer evidence",
        "platform: offerings": "platform: what it offers",
        "platform: scale": "platform: scale indicator",
        "investor: published fund size": "investor: fund size",
        "investor: thesis on the topic": "investor: investment thesis on the topic",
        "government: mandate or programme": "government: relevant mandate or program",
        "government: funding programmes": "government: funding programs",
        "foundation: mission and focus": "foundation: mission and sector focus",
        "foundation: relevant programme": "foundation: a relevant program",
        "foundation: programme or grant themes": "foundation: programs and grant themes",
        "association: sector and geographic scope": "association: sector focus and geographic scope",
        "association: current initiative": "association: current initiative or working group",
        "association: named members": "association: members",
        "association: locations or chapters": "association: network scope and locations",
    },
    "person": {
        "professional title": "title",
        "official biography url": "public profile",
        "public linkedin url": "linkedin",
        "short professional bio": "bio",
    },
    "event": {
        "event name": "name",
        "themes": "topic",
        "official event url": "website",
        "expected attendance": "scale",
    },
}
# Columns an older template had that no longer exist: ignored when present.
RETIRED_HEADERS = {
    "actor": {"technology and ip", "key constraints", "lifecycle role"},
    "person": {"department", "orcid", "sector"},
    "event": set(),
}
# Columns added after an accepted older template: a file from that template has
# none of them and still reads (1 Dec 2026).
ADDED_COLUMNS = {"actor": set(), "person": {"email"}, "event": set()}
SHEET_NAMES = {"actor": "Organizations", "person": "People", "event": "Events"}
FILE_STEMS = {"actor": "GHUS_Organizations_Template", "person": "GHUS_People_Template",
              "event": "GHUS_Events_Template"}
REQUIRED_MARK = " *"
LIST_SEPARATOR = ";"
EXAMPLE_PREFIX = "EXAMPLE"


@dataclass(frozen=True)
class Field:
    key: str
    header: str
    kind: str                      # text, long_text, url, date, enum, multi_enum, list
    description: str
    example: str = ""
    required: bool = False
    vocab: str | None = None       # a list in reference.vocabularies()
    max_length: int | None = 255
    target: str = ""               # where an admitted record keeps it
    category: str | None = None    # actor Light Pull box for one category only
    strict: bool = True            # dropdown refuses other values
    hint: str = ""                 # the one line the manual form shows, only when it matters

    @property
    def template_header(self) -> str:
        return self.header + (REQUIRED_MARK if self.required else "")


def _box(key, header, category, description, example="", kind="text"):
    """One category-specific Light Pull box (Architecture V2 section 5.2)."""
    return Field(key, header, kind, description, example, category=category, max_length=1000,
                 target=f"actor_fact (Light Pull, layer 1): {key}")


ACTOR_FIELDS: tuple[Field, ...] = (
    Field("name", "Name", "text", "The organization's official name, as it writes it.",
          "Prairie Water Lab", required=True, target="actor.name"),
    Field("alternate_names", "Other Names", "list",
          "Former names or abbreviations, separated by ';'.", "PWL; Prairie Water Laboratory",
          max_length=1000, target="actor.alt_names"),
    Field("website", "Website", "url", "Its official website (https://...).",
          "https://prairiewaterlab.org", max_length=500, target="actor.website"),
    Field("actor_category", "Category", "enum",
          "What the organization IS (one of the 12 GHUS categories) - never its sector.",
          "Company / Corporate Organization", required=True, vocab="actor_categories",
          target="actor.actor_category"),
    Field("category_type", "Category Type", "enum",
          "Which kind of that category. Leave empty when unknown: it stays Pending "
          "Classification for enrichment. 'Not Applicable' needs a Classification Note.",
          "Small / Mid-Size Company", vocab="category_types", target="actor.category_type",
          hint="Leave empty if unknown. 'Not Applicable' needs a Classification Note."),
    Field("category_note", "Classification Note", "text",
          "One line explaining a doubt about the category or type.", "", max_length=500,
          target="actor.category_note"),
    Field("description", "Description", "long_text",
          "1-3 plain, factual sentences: what it is and what it mainly does. Review's "
          "classification check reads it as the evidence of the organization's main job.",
          "A company that builds low-cost water-quality sensors for farms.", required=True,
          max_length=1000, target="actor.description; classification evidence (main job)"),
    Field("primary_sector", "Sector", "enum", "The GHUS sector it was added for.", "Water",
          required=True, vocab="sectors", target="actor_sector (primary)"),
    Field("additional_sectors", "Other Sectors", "multi_enum",
          "Other sectors it also fits, separated by ';'.", "Agriculture", vocab="sectors",
          max_length=200, target="actor_sector"),
    Field("city", "City", "text", "City of its headquarters or this location.", "Wichita",
          max_length=120, target="actor.city"),
    Field("state_code", "State", "enum", "US state (name or two-letter code).", "Kansas",
          vocab="states", target="actor.state_code"),
    Field("region", "Region", "enum",
          "Set automatically from the state. Leave empty; if filled it must match the state.",
          "", vocab="regions", target="actor.region_code (derived)",
          hint="Set automatically from the state."),
    Field("country", "Country", "enum", "Country. Use 'USA' for US organizations.",
          "USA", vocab="countries", strict=False, max_length=80,
          target="actor.country"),
    Field("parent_name", "Parent Organization", "text",
          "The organization it belongs to, if any: its exact name or website on the map.",
          "", max_length=255, target="entity_edge (unit_of / operated_by)"),
    Field("parent_relationship", "Link Type", "enum",
          "How it belongs to the parent. Required when a parent is given.", "",
          vocab="parent_links", target="entity_edge.relationship_type",
          hint="Required when a parent is given."),
    Field("source_url", "Source URL", "url",
          "Where this information can be checked. A Website or a Source URL is required.",
          "https://prairiewaterlab.org/about", max_length=1000, target="source.url",
          hint="A Website or a Source URL is required."),
    Field("recent_activity", "Recent Activity", "long_text",
          "One dated, documented project or development (its date goes in Recent Activity Date).",
          "Opened a sensor pilot with Kansas State University.", max_length=1000,
          target="actor_fact (Light Pull): recent_activity"),
    Field("recent_activity_date", "Recent Activity Date", "date",
          "The date of that activity (MM/DD/YYYY).", "05/14/2026", max_length=None,
          target="actor_fact (Light Pull): recent_activity",
          hint="Required when Recent Activity is given."),
    Field("funding_signal", "Funding Signal", "long_text",
          "One documented grant, award or investment.", "USDA SBIR Phase I, 2025",
          max_length=1000, target="actor_fact (Light Pull): funding_signal"),
    Field("international_connection", "International / Africa / Morocco Connection", "long_text",
          "A documented programme, office or partner outside the United States.", "",
          max_length=1000, target="actor_fact (Light Pull): international_connection"),
    Field("primary_technical_focus", "Technical Focus", "long_text",
          "What it works on, technically.", "", max_length=1000,
          target="actor.primary_technical_focus"),
    Field("technical_approach", "Technical Approach", "long_text",
          "How it does that work.", "", max_length=1000, target="actor.technical_approach"),
    Field("current_activities", "Current Activities", "long_text",
          "What it is doing now.", "", max_length=1000, target="actor.current_activities"),
    Field("funding_summary", "Funding", "long_text",
          "Its funding, as stated by a source.", "", max_length=1000,
          target="actor.funding_summary"),
    Field("ghus_notes", "GHUS Notes", "long_text",
          "GHUS's own notes: meetings, contacts, who attended, links to reports. Kept on the "
          "record in the Ecosystem Directory once it is added.",
          "", max_length=5000, target="actor.ghus_notes (GHUS Notes)"),
    Field("um6p_ocp_connection", "UM6P/OCP Connection", "long_text",
          "A documented link with UM6P, OCP Group or INNOVX, with its source.", "",
          max_length=1000, target="actor_fact (Light Pull): um6p_ocp_connection"),
    # Category-specific Light Pull boxes, in the actor table's order. Rankings need
    # structured, published evidence (publisher, ranking, year, position) and are
    # left to the Light Pull reader.
    _box("topic_unit_and_work", "University: Relevant School / Department / Lab on the Topic",
         "university_academic", "The school, department or centre working on the topic."),
    _box("institution_control", "University: Public or Private", "university_academic",
         "Public or private, as it states it.", "Public"),
    _box("land_grant_designation", "University: Land-Grant or Other Designation",
         "university_academic", "Whether it states it is a land-grant institution."),
    _box("relevant_centers_programs", "University: Main Relevant Centers and Programs",
         "university_academic", "Named centres or programmes on the topic."),
    _box("parent_and_center_type", "Research Center: Parent and Center Type", "research_center",
         "Its parent institution and the kind of centre."),
    _box("topic_research_focus", "Research Center: Research Focus on the Topic", "research_center",
         "What it researches on the topic."),
    _box("active_recent_projects", "Research Center: Active or Recent Projects", "research_center",
         "Named current or recent projects."),
    _box("main_funders", "Research Center: Main Funders", "research_center",
         "Funders it names."),
    _box("sponsoring_agency", "National Lab: Sponsoring Agency", "national_laboratory",
         "The federal agency that sponsors it.", "DOE"),
    _box("formal_national_designation", "National Lab: Formal Designation Confirmed",
         "national_laboratory", "Its formal designation (e.g. 'DOE national laboratory')."),
    _box("topic_program_area", "National Lab: Relevant Program Area", "national_laboratory",
         "Its programme area on the topic."),
    _box("facility_type_operator", "Facility: Facility Type and Operator", "applied_facility",
         "What kind of facility and who operates it."),
    _box("testing_demonstration_scope", "Facility: What It Tests or Demonstrates", "applied_facility",
         "What can be tested or demonstrated there."),
    _box("current_project", "Facility: A Current Project", "applied_facility",
         "A named current project."),
    _box("clinical_research_focus", "Hospital: Clinical or Research Focus on the Topic",
         "hospital_clinical", "Its clinical research focus."),
    _box("parent_academic_link", "Hospital: Parent or Academic Link", "hospital_clinical",
         "Its parent health system or academic link."),
    _box("hospital_type_scale", "Hospital: Type and Scale", "hospital_clinical",
         "Hospital type and stated scale (beds, sites, patients)."),
    _box("current_initiative", "Hospital: A Current Initiative", "hospital_clinical",
         "A named current initiative."),
    _box("ownership_and_size", "Company: Public or Private and Size", "company",
         "Ownership (public, private, subsidiary of ...) and stated size."),
    _box("topic_business_segment_product", "Company: Relevant Business Segment or Product",
         "company", "Its business segment or product on the topic."),
    _box("mapped_geography_operations", "Company: Where It Operates in the Mapped Geography", "company",
         "Where it operates in the US, as stated."),
    _box("technology_and_problem", "Startup: Technology and Problem Addressed", "startup",
         "Its technology and the problem it addresses."),
    _box("founding_year_location", "Startup: Founding Year and Location", "startup",
         "Founding year and place, as stated.", "2021, Lawrence KS"),
    # The table's published_stage_or_trl (migration 860). The key stays
    # development_stage: the backend's classification check reads it under that name.
    Field("development_stage", "Startup: Stage or TRL", "text",
          "For a startup: its development stage or TRL exactly as it publishes it "
          "(e.g. 'pilot deployments with two utilities', 'TRL 6'). Never estimated.", "",
          category="startup", max_length=300,
          target="actor.published_stage_or_trl (Light Pull fact); classification evidence (startup)",
          hint="For a startup, exactly as it publishes it; empty when not found."),
    _box("funding_stage", "Startup: Funding Stage", "startup",
         "Its funding stage or latest round, as stated.", "Seed"),
    _box("pilot_customer_evidence", "Startup: Pilot or Customer Evidence", "startup",
         "A named pilot, customer or deployment."),
    _box("platform_type_operator", "Platform: Type and Operator", "innovation_platform",
         "What kind of platform it is and who runs it."),
    _box("sector_focus", "Platform: Sector Focus", "innovation_platform",
         "The sectors it focuses on."),
    _box("platform_offerings", "Platform: What It Offers", "innovation_platform",
         "What it offers participants."),
    _box("scale_indicator", "Platform: Scale Indicator", "innovation_platform",
         "A stated figure for its scale (startups supported, members...)."),
    _box("investor_type_headquarters", "Investor: Type and Headquarters", "investor",
         "Investor type and headquarters."),
    _box("sector_stage_focus", "Investor: Sector and Stage Focus", "investor",
         "The sectors and stages it invests in."),
    _box("geographic_focus", "Investor or Foundation: Geographic Focus", "investor",
         "Where it works or invests, as stated."),
    _box("published_fund_size", "Investor: Fund Size", "investor",
         "A fund size it publishes."),
    _box("topic_investment_thesis", "Investor: Investment Thesis on the Topic", "investor",
         "Its investment thesis on the topic."),
    _box("jurisdiction_parent_agency", "Government: Jurisdiction and Parent Agency",
         "government", "Its jurisdiction and parent agency."),
    _box("topic_mandate_program", "Government: Relevant Mandate or Program", "government",
         "Its mandate or programme on the topic."),
    _box("visible_funding_programs", "Government: Funding Programs", "government",
         "Funding programmes it lists (grants, rebates, loans)."),
    _box("mission_sector_focus", "Foundation: Mission and Sector Focus", "foundation_nonprofit",
         "Its mission and sector focus."),
    _box("relevant_program", "Foundation: A Relevant Program", "foundation_nonprofit",
         "A named programme relevant to the topic."),
    _box("programs_grant_themes", "Foundation: Programs and Grant Themes",
         "foundation_nonprofit", "Its programme or grant themes."),
    _box("association_type", "Association: Type", "association_network",
         "What kind of association or network it is."),
    _box("sector_geographic_scope", "Association: Sector Focus and Geographic Scope",
         "association_network", "The sectors and geography it covers."),
    _box("member_types", "Association: Member Types", "association_network",
         "The kinds of members it has."),
    _box("current_initiative_working_group", "Association: Current Initiative or Working Group",
         "association_network", "A named current initiative or working group."),
    _box("linked_members", "Association: Members", "association_network",
         "Members it names."),
    _box("network_scope_locations", "Association: Network Scope and Locations",
         "association_network", "Locations or chapters of the network."),
)
# geographic_focus is a box for both investors and foundations.
BOX_CATEGORIES = {"geographic_focus": ("investor", "foundation_nonprofit")}

PERSON_FIELDS: tuple[Field, ...] = (
    Field("first_name", "First Name", "text", "The person's first (given) name.", "Ana",
          required=True, max_length=120, target="person.full_name (first part)"),
    Field("last_name", "Last Name", "text", "The person's last (family) name.", "Ruiz",
          required=True, max_length=120, target="person.full_name (last part)"),
    Field("role", "Title", "text", "Their current professional title.",
          "Professor of Hydrology", target="person.title"),
    Field("affiliation", "Organization", "text",
          "The institution they work for, by its full name. Never a department or a role.",
          "University of Arizona", required=True, target="actor_person (affiliation)",
          hint="The institution, never a department or a role."),
    Field("bio_url", "Public Profile", "url",
          "Their profile page on the organization's own site.",
          "https://www.arizona.edu/people/ana-ruiz", max_length=500,
          target="person.public_profile_url"),
    Field("linkedin_url", "LinkedIn", "url", "Their public LinkedIn profile.",
          "https://www.linkedin.com/in/ana-ruiz", max_length=500, target="person.linkedin_url"),
    Field("email", "Email", "text",
          "Their professional email, only as their organization publishes it. Never a "
          "private address.", "a.ruiz@arizona.edu", max_length=255, target="person.email",
          hint="Only a published professional address."),
    Field("bio", "Bio", "long_text",
          "Up to three sentences of professional biography. Never private details.",
          "Hydrologist working on groundwater recharge in arid regions.", max_length=800,
          target="person.bio", hint="Never private details."),
    Field("ghus_notes", "GHUS Notes", "long_text",
          "GHUS's own notes: meetings, contacts, who attended, links to reports. Kept on the "
          "record in the Ecosystem Directory once it is added.",
          "", max_length=5000, target="person.ghus_notes (GHUS Notes)"),
    Field("expertise", "Expertise", "list", "Research areas or specialisms, separated by ';'.",
          "groundwater; aquifer recharge", max_length=500,
          target="person.research_area"),
    Field("city", "City", "text", "Where they work (office or campus city).", "Tucson",
          max_length=120, target="person_fact: work_location"),
    Field("state_code", "State", "enum", "US state of their workplace.", "Arizona",
          vocab="states", target="person_fact: work_location"),
    Field("country", "Country", "enum", "Country of their workplace.", "USA",
          vocab="countries", strict=False, max_length=80, target="person_fact: work_location"),
    Field("source_url", "Source URL", "url",
          "Where this information can be checked. A Source URL, a Public Profile or a "
          "LinkedIn is required.", "https://www.arizona.edu/people/ana-ruiz",
          max_length=1000, target="source.url",
          hint="A Source URL, a Public Profile or a LinkedIn is required."),
)

EVENT_FIELDS: tuple[Field, ...] = (
    Field("name", "Name", "text", "The event's official name.",
          "Great Plains Water Summit 2027", required=True, target="event.name"),
    Field("event_type", "Event Type", "enum", "What kind of event it is.", "Summit",
          required=True, vocab="event_types", target="event.event_type"),
    Field("organizer", "Organizer", "text",
          "Who organizes it, as stated. Leave empty when no host is confirmed.",
          "Kansas Water Office", target="event.organizer",
          hint="Leave empty when no host is confirmed."),
    # 12 Nov 2026: not required. An event whose exact date is not yet known
    # (Explore and Map found only "2026") was refused and never reached Review.
    Field("start_date", "Start Date", "date", "First day (MM/DD/YYYY); empty when not yet known.",
          "04/02/2027", max_length=None, target="event.start_date",
          hint="Leave empty when the exact date is not known yet."),
    Field("end_date", "End Date", "date", "Last day (MM/DD/YYYY); empty for one day.",
          "04/03/2027", max_length=None, target="event.end_date",
          hint="Empty for a one-day event."),
    Field("event_format", "Format", "enum", "In person, online or hybrid.", "Hybrid",
          vocab="event_formats", target="event.event_format"),
    Field("venue", "Venue", "text", "Venue name, if any.", "Century II Convention Hall",
          max_length=200, target="event.venue"),
    Field("city", "City", "text", "City where it takes place.", "Wichita", max_length=120,
          target="event.city"),
    Field("state_code", "State", "enum", "US state where it takes place.", "Kansas",
          vocab="states", target="event.state_code (event.region_code from it)"),
    Field("country", "Country", "enum", "Country where it takes place.", "USA",
          vocab="countries", strict=False, max_length=80, target="event.country"),
    Field("sectors", "Sector", "multi_enum", "GHUS sectors it covers, separated by ';'.",
          "Water; Agriculture", vocab="sectors", max_length=200,
          target="event_sector"),
    Field("themes", "Topic", "text", "Relevant themes or sessions, as stated.",
          "groundwater policy; irrigation technology", max_length=500,
          target="event.thematic_focus"),
    Field("description", "Description", "long_text", "A short factual description.",
          "A two-day summit on water management in the Great Plains.", max_length=1000,
          target="event.description"),
    Field("website", "Website", "url", "The event's own page.",
          "https://greatplainswatersummit.org", max_length=500, target="event.website"),
    Field("registration_url", "Registration URL", "url", "Where to register.", "",
          max_length=500, target="event.registration_url"),
    Field("recurring_pattern", "Frequency", "enum", "How often it takes place: annual, "
          "recurring or one-time.",
          "Annual", vocab="recurrence", target="event.recurring_pattern"),
    Field("expected_attendance", "Scale", "text",
          "Attendance as the organizer states it.", "About 400", max_length=120,
          target="event.expected_attendance"),
    Field("access_type", "Access", "text",
          "How to attend: open registration, invitation only, paid, free.", "Open registration",
          max_length=120, target="event.access_type"),
    Field("sponsoring_orgs", "Sponsors", "text", "Its sponsors, as stated, separated by ';'.",
          "", max_length=1000, target="event.sponsoring_orgs"),
    Field("ghus_notes", "GHUS Notes", "long_text",
          "GHUS's own notes: meetings, contacts, who attended, links to reports. Kept on the "
          "record in the Ecosystem Directory once it is added.",
          "", max_length=5000, target="event.ghus_notes (GHUS Notes)"),

    Field("source_url", "Source URL", "url",
          "Where this can be checked. A Website or a Source URL is required.",
          "https://greatplainswatersummit.org/agenda", max_length=1000, target="source.url",
          hint="A Website or a Source URL is required."),
)

FIELDS = {"actor": ACTOR_FIELDS, "person": PERSON_FIELDS, "event": EVENT_FIELDS}


def fields(record_type: str) -> tuple[Field, ...]:
    if record_type not in FIELDS:
        raise ValueError(f"unknown record type {record_type!r}")
    return FIELDS[record_type]


def header_key(header: object, record_type: str | None = None) -> str:
    """A header as the parser compares it: no required mark, case or spacing; an
    older template's header reads as today's (the old names never clash between
    record types, so the type is optional)."""
    text_ = " ".join(str(header or "").replace("*", " ").split()).casefold()
    text_ = LEGACY_HEADERS.get(text_, text_)
    if record_type:
        return OLD_HEADERS.get(record_type, {}).get(text_, text_)
    return _ANY_OLD_HEADER.get(text_, text_)


_ANY_OLD_HEADER = {old: new for pairs in OLD_HEADERS.values() for old, new in pairs.items()}
assert len(_ANY_OLD_HEADER) == sum(len(p) for p in OLD_HEADERS.values()), "an old header clashes"


def is_retired(header: object, record_type: str) -> bool:
    """A column an older template had and today's has not (it is ignored)."""
    return header_key(header) in RETIRED_HEADERS.get(record_type, set())


def by_header(record_type: str) -> dict[str, Field]:
    return {header_key(f.header): f for f in fields(record_type)}


def box_categories(field: Field) -> tuple[str, ...]:
    return BOX_CATEGORIES.get(field.key, (field.category,) if field.category else ())


def as_payload() -> dict:
    """The contract for the page: one entry per column, in template order."""
    return {
        "template_version": TEMPLATE_VERSION,
        "types": {
            record_type: {
                "label": TYPE_LABELS[record_type],
                "fields": [{
                    "key": f.key, "header": f.header, "kind": f.kind, "required": f.required,
                    "vocab": f.vocab, "description": f.description, "example": f.example,
                    "max_length": f.max_length, "target": f.target,
                    "categories": list(box_categories(f)), "strict": f.strict, "hint": f.hint,
                } for f in fields(record_type)],
            } for record_type in RECORD_TYPES
        },
    }
