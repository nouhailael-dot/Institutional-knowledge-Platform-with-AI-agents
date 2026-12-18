"""One definition per box: what to bring, where it is found, how fresh it must be.

Every box an organization's record has (Architecture V2 section 5, the Light
column) is defined here once (GHUS, 29 Nov 2026). The reader's instructions to
the model, the pages it opens on the organization's own site, the web searches
it makes, the public registers it consults, which boxes are essential and how
long a value stays fresh are all read from these definitions - before, that
knowledge sat in ten places and drifted apart.

A definition says precisely what the box holds (``brings``), what never counts
(``excludes``) and what a good value looks like (``example``), so the model knows
what to bring and the judge what to refuse. ``page_hints`` are the words of the
own-site links most likely to state it; ``searches`` are web searches, best
first, tried in order while the box is still missing; ``registries`` are the
public registers that can state it (``registries.py``), consulted before any
paid search because they are exact, dated and free.

The box keys and the categories they belong to are the database's
(``light_pull.CATEGORY_LIGHT_FIELDS``); this module only describes them.
"""

from __future__ import annotations

from dataclasses import dataclass

from agents.common import um6p_profile

ALL = "*"


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    brings: str
    excludes: str = ""
    example: str = ""
    essential_for: tuple[str, ...] = ()     # categories it is essential for; ALL = every one
    fresh_days: int | None = None           # time-sensitive: re-read after this many days
    page_hints: tuple[str, ...] = ()
    searches: tuple[str, ...] = ()          # {name}, {year}, {last_year}, {topic}
    registries: tuple[str, ...] = ()        # registries.REGISTRIES keys
    sought: bool = True                     # looked for further when the first read misses it
    entries: bool = False                   # a list of dated entries

    def criteria(self) -> str:
        """The instruction the model reads for this box."""
        text = self.brings.strip()
        if self.excludes:
            text += " Not this: " + self.excludes.strip()
        if self.example:
            text += f" A good answer: {self.example.strip()}"
        return text

    def essential(self, category: str | None) -> bool:
        return ALL in self.essential_for or (category or "") in self.essential_for


_ABOUT = ("about", "who-we-are", "overview", "history", "mission", "our-story")
_NEWS = ("news", "press", "announcements", "stories", "media", "updates", "blog")


SPECS: tuple[FieldSpec, ...] = (
    # ------------------------------------------------------------------ common
    FieldSpec(
        "location", "Location",
        "Where the organisation is headquartered (or, for a unit, where it sits), as a page "
        "states it - often in the footer, the contact page or a postal address: give "
        "{\"city\": ..., \"state\": ...} (and \"country\" if outside the US). A street "
        "address or ZIP code on its own pages is a statement of its location.",
        excludes="a country alone, a region, the places it works in or serves, an event "
                 "venue, or a branch office when the headquarters is named elsewhere.",
        example='{"city": "Tucson", "state": "Arizona"} from "1133 E James E. Rogers Way, '
                'Tucson, AZ 85721".',
        essential_for=(ALL,),
        page_hints=("contact", "locations", "offices", "headquarters", "find-us", "visit",
                    "directions", "about"),
        searches=('{name} headquarters OR "located in" OR "based in"',
                  '{name} address'),
        registries=("wikidata", "ror", "propublica", "sec"),
    ),
    FieldSpec(
        "why_matched", "Why It Matched",
        "Why this organisation fits the requested topic, in 1-2 sentences that cite what a "
        "page says it does on that topic. 'strong' only when the topic is its main work; "
        "'moderate' when it is one part of its work.",
        excludes="fame, size, its sector name alone, or what similar organisations do.",
        essential_for=(ALL,),
        sought=False,
    ),
    FieldSpec(
        "recent_activity", "Recent Activity",
        "Each dated, specific thing it did recently (programme launched, facility opened, "
        "project started, partnership signed, report published, award won), with the date "
        "the page gives - up to five, newest first.",
        excludes="undated or generic activity ('we work with partners'), events it will "
                 "attend, or news about other organisations.",
        example='"03/2026 - Opened a 12,000 sq ft water-reuse pilot plant in Phoenix."',
        fresh_days=180,
        page_hints=_NEWS + ("events", "newsroom"),
        searches=('{name} {year} OR {last_year} announces OR launched OR opened OR new',
                  '{name} {year} news'),
        entries=True,
    ),
    # Build the Map's funding rules (4 Nov 2026): the award, its funder, purpose, amount
    # and years, exactly as documented; never an inferred amount or an opportunity.
    # 6 Nov 2026: past funding is reported too - an older grant is documented
    # funding, labelled historical from its dates by the code, never "not found".
    FieldSpec(
        "funding_signal", "Funding Signal",
        "Every documented award, grant, investment or budget THIS organisation received, "
        "current or past (up to five: ongoing and most recent first, those related to the "
        "topic first among them). Give the funder, what it is for (program), the amount "
        "exactly as written with its currency and qualifiers such as 'up to' or "
        "'approximately' - or 'amount not disclosed' when the page gives none - and in date "
        "its timeline as the page states it: the award year and the end year when stated "
        "('2022-2026', 'awarded 2019'), or 'ongoing' when the page says so; leave date "
        "empty when the page gives no date. A total consortium award is labelled as the "
        "consortium's; this organisation's share is unknown unless stated. Never infer, "
        "convert or add up amounts. Give each entry's role; only funding this organisation "
        "RECEIVED counts - the quotes must show it as the recipient. A federal award record "
        "(NSF, USAspending) names the recipient, the agency, the amount and the dates: each "
        "is one entry.",
        excludes="a funding opportunity, a call for proposals, a donation button, "
                 "'supported by partners', grants it gives to others, programmes it "
                 "administers or advocates for, or funding announced for other organisations.",
        example='{"funder": "U.S. Department of Energy", "program": "Water Power '
                'Technologies Office", "amount": "$2.4 million", "date": "2024-2027", '
                '"role": "received"}.',
        fresh_days=180,
        page_hints=("funding", "grants", "awards", "sponsors", "supporters", "annual-report",
                    "funders", "partners", "press", "news"),
        searches=('{name} grant OR award OR funding OR funded OR raised',
                  '{name} awarded million {year} OR {last_year}'),
        registries=("nsf_awards", "usaspending"),
        entries=True,
    ),
    FieldSpec(
        "international_connection", "International / Africa / Morocco Connection",
        "A named partner, office, programme, project or member outside the United States "
        "that a page states this organisation has - Africa and Morocco first. Name the "
        "country, the partner, the relationship type (partnership, office, project, "
        "programme, member, grant made abroad), the programme or project name when there "
        "is one, one sentence on what it does, and its dates when stated.",
        excludes="international students, a global client list without names, a "
                 "translated website, or the word 'global' in its slogan.",
        example='"Partnership with the University of Nairobi on drip irrigation trials (Kenya)."',
        page_hints=("international", "global", "partners", "partnerships", "africa", "worldwide"),
        searches=('{name} Africa OR Morocco OR Kenya OR Nigeria OR "South Africa" partnership',
                  '{name} international partnership'),
    ),
    FieldSpec(
        "um6p_ocp_connection", "UM6P/OCP Connection",
        "Any link a page states with UM6P (Mohammed VI Polytechnic University, or one of "
        "its units: " + um6p_profile.units_line() + "), OCP Group, "
        "OCP Foundation, INNOVX or Morocco: partnership, joint project, member, office, "
        "agreement or event they hold together.",
        excludes="Morocco in a list of countries it sells to, or a link with another "
                 "Moroccan organisation that is not UM6P or OCP.",
        example='"Signed a research agreement with UM6P on phosphate-based fertilizers (2025)."',
        page_hints=("partners", "international", "africa", "morocco", "news"),
        # One search, as before; the two UM6P units US organisations name most were added.
        searches=('{name} UM6P OR "Mohammed VI Polytechnic" OR "OCP Group" OR OCP Morocco '
                  'OR InnovX OR "Green Energy Park"',),
    ),
    # 16 Dec 2026 (GHUS): every approved field of an organization is read, not a short
    # list. Each is asked in the approved definition's words (``approved_criteria``);
    # these are the built-in words used only where the document gives none.
    FieldSpec(
        "current_activities", "Current Activities",
        "What it is actively doing on the topic: each named project, initiative, programme "
        "or service, with its name, kind, a one-sentence description, partners, funder when "
        "stated, and start and end dates (end 'ongoing' when it runs now). Projects "
        "completed in the last three years are kept. It is the one field for projects in "
        "every category.",
        excludes="mission statements, plans not yet started, or unnamed 'projects'.",
        example='"WaterSense Pilot (project): tests soil-moisture irrigation control on 40 '
                'farms; partners: USDA ARS; start 2024; end ongoing."',
        page_hints=("projects", "programs", "programmes", "initiatives", "research",
                    "services", "what-we-do"),
        searches=('{name} {topic} project OR program OR initiative',),
        entries=True,
    ),
    FieldSpec(
        "primary_technical_focus", "Technical Focus",
        "The technical or scientific subjects it works on, in a few precise words, narrower "
        "than its sector. For a research centre, its research focus on the topic.",
        excludes="slogans, the sector name alone, or a list of everything it does.",
        example='"membrane desalination of brackish groundwater"',
        page_hints=_ABOUT + ("research", "focus-areas", "expertise", "what-we-do"),
        # 16 Dec 2026 (Ismail): searched further when its own pages do not say it; about
        # $0.02 per empty field, worth it for a field GHUS matches on. Off-site answers
        # still need a quote on a page that names the organization.
        searches=('{name} research focus OR technology {topic}',),
    ),
    FieldSpec(
        "technical_approach", "Technical Approach",
        "How it does its technical work: the methods, technologies, equipment, facilities "
        "and platforms its pages name, in one or two sentences.",
        excludes="marketing claims ('cutting-edge', 'AI-powered' without saying what it "
                 "does) or goals.",
        page_hints=("technology", "capabilities", "facilities", "methods", "research",
                    "how-it-works"),
        # 16 Dec 2026 (Ismail): searched further when its own pages do not say it; about
        # $0.02 per empty field, worth it for a field GHUS matches on. Off-site answers
        # still need a quote on a page that names the organization.
        searches=('{name} technology OR methods OR facilities',),
    ),
    FieldSpec(
        "alternate_names", "Other Names",
        "Every other name that refers to this organisation and only to it: its acronym, "
        "short names it uses for itself, former names, its legal name when different.",
        excludes="its parent's name, names of its programmes or products, or spelling "
                 "variants of its name.",
        page_hints=_ABOUT,
        # 16 Dec 2026 (Ismail): searched further when its own pages do not say it; about
        # $0.02 per empty field, worth it for a field GHUS matches on. Off-site answers
        # still need a quote on a page that names the organization.
        searches=('"{name}" acronym OR "formerly" OR "also known as"',),
    ),
    FieldSpec(
        "additional_sectors", "Other Sectors",
        "Up to two more sectors it substantially works in (a programme, product line or "
        "department in it), most important first, never its primary sector. GHUS's own sectors "
        "first; a field none of them covers may be suggested as a new sector with a one-line "
        "definition, for GHUS review to add to the list.",
        excludes="a field it mentions once or touches through a single project.",
        page_hints=_ABOUT + ("what-we-do", "programs", "research"),
        # 16 Dec 2026 (Ismail): searched further when its own pages do not say it; about
        # $0.02 per empty field, worth it for a field GHUS matches on. Off-site answers
        # still need a quote on a page that names the organization.
        searches=('{name} divisions OR programs OR business segments',),
    ),
    # 16 Dec 2026 (Nouhaila): the field list comes from the agreed fields file
    # (writer.boxes.agreed_boxes), so every agreed field read from pages has a spec. The
    # file's definition is what the model reads (``approved_criteria``); these words are
    # used only where the file gives none.
    FieldSpec(
        "description", "Description",
        "What the organization is and its overall purpose, in 2 to 3 factual sentences in "
        "the third person, taken from its own account of itself.",
        excludes="slogans, praise, or a description of its parent or a partner.",
        page_hints=_ABOUT,
        sought=False,
    ),
    FieldSpec(
        "parent_name", "Parent Organization",
        "The organization this one formally belongs to: it is a unit, division, department, "
        "centre or subsidiary of it. Its name as that organization writes it.",
        excludes="funders, partners, members, or the organization that only operates it.",
        page_hints=_ABOUT + ("leadership", "governance", "contact"),
        sought=False,
    ),
    FieldSpec(
        "operated_by", "Operated By",
        "The organization that runs this one day to day under a contract or agreement, when "
        "it differs from the owner or sponsor.",
        excludes="its owner or parent, funders or partners.",
        page_hints=_ABOUT + ("governance", "management", "operations"),
        sought=False,
    ),
    FieldSpec(
        "financial_scale", "Financial Scale",
        "Financial figures from a tax filing register (IRS Form 990) or an annual report: "
        "revenue, total assets, annual grantmaking, each with its filing or report year.",
        excludes="estimates, or figures of another organization.",
        page_hints=("annual-report", "financials", "990", "transparency"),
        registries=("propublica",),
    ),
    FieldSpec(
        "tax_exempt_status", "Tax-Exempt Status",
        "Its US tax-exemption type as a register states it, for example 501(c)(3) or "
        "501(c)(6), and its NTEE code when given.",
        excludes="a guess from its category.",
        page_hints=("about", "donate", "financials", "990"),
        registries=("propublica",),
    ),
    # --------------------------------------------------------- university_academic
    FieldSpec(
        "topic_unit_and_work", "Relevant School / Department / Lab on the Topic",
        "The school, department, lab or centre of the university that works on the topic, "
        "by its name, and what it does on it in one or two sentences from its page.",
        excludes="the university as a whole, a course listing, or a unit on another topic.",
        example='"Department of Hydrology and Atmospheric Sciences - groundwater recharge and '
                'arid-land water management research."',
        essential_for=("university_academic",),
        page_hints=("departments", "schools", "colleges", "research", "centers", "institutes",
                    "labs", "academics"),
        searches=('{name} {topic} department OR center OR institute OR lab',),
    ),
    FieldSpec(
        "institution_control", "Public or Private",
        "Whether the university is public (state) or private, as a page or register states it.",
        excludes="its funding sources or tuition levels.",
        example='"Public - a land-grant research university of the State of Arizona."',
        page_hints=_ABOUT + ("facts", "at-a-glance"),
        registries=("wikidata",),
    ),
    FieldSpec(
        "land_grant_designation", "Land-Grant or Other Designation",
        "Whether a page states it is a land-grant institution (1862, 1890 or 1994), a "
        "sea-grant, space-grant or sun-grant institution, an HBCU, HSI or other federal "
        "designation - each as stated.",
        excludes="a designation of another campus of the same system.",
        example='"1862 land-grant university; also a sea-grant and space-grant institution."',
        page_hints=_ABOUT + ("land-grant", "facts", "extension"),
        searches=('{name} "land-grant"',),
    ),
    FieldSpec(
        "rankings", "Rankings",
        "Only QS, THE, U.S. News or ARWU rankings a page states, each with publisher, "
        "ranking name, year, ranked entity and position.",
        excludes="any other ranking, a ranking without year or position, or 'top-ranked'.",
        page_hints=("rankings", "facts", "at-a-glance", "about"),
        sought=False,
    ),
    FieldSpec(
        "relevant_centers_programs", "Main Relevant Centers and Programs",
        "Named centres, institutes, programmes or degree programmes relevant to the topic, "
        "each by its name.",
        excludes="generic units ('engineering') or programmes on another topic.",
        example='"Water Resources Research Center; Arizona Project WET; MS in Hydrology."',
        essential_for=("university_academic",),
        page_hints=("centers", "institutes", "research", "programs", "initiatives"),
        searches=('{name} {topic} center OR institute OR program',),
    ),
    # ------------------------------------------------------------- research_center
    FieldSpec(
        "parent_and_center_type", "Parent and Center Type",
        "The parent institution (university, agency, company) it belongs to, and the kind "
        "of centre it is (e.g. an NSF Engineering Research Center, a USDA lab, an "
        "independent nonprofit institute).",
        excludes="a partner or funder that is not its parent.",
        example='"NSF Engineering Research Center hosted by Texas A&M University."',
        essential_for=("research_center",),
        page_hints=_ABOUT + ("governance", "leadership"),
        searches=('{name} "part of" OR "housed in" OR "hosted by" OR "center at"',),
        registries=("ror", "wikidata"),
    ),
    FieldSpec(
        "topic_research_focus", "Research Focus on the Topic",
        "What it researches on the topic, in its own words: the questions, methods or "
        "technologies it works on.",
        excludes="its general mission without the topic.",
        example='"Membrane and electrochemical processes for brackish-water desalination."',
        essential_for=("research_center",),
        page_hints=("research", "focus-areas", "themes", "projects", "about"),
        searches=('{name} research {topic}',),
    ),
    FieldSpec(
        "active_recent_projects", "Active or Recent Projects",
        "Named current or recent projects (last three years), each with what it does and "
        "its dates or funder when stated.",
        excludes="completed projects older than three years, or unnamed 'projects'.",
        example='"PFAS removal pilot with Tucson Water (2024-2026)."',
        essential_for=("research_center",),
        page_hints=("projects", "research", "initiatives", "programs", "current-projects"),
        searches=('{name} project {year} OR {last_year}',),
        entries=True,
    ),
    FieldSpec(
        "main_funders", "Main Funders",
        "The funders a page or award register names (agencies, foundations, companies), "
        "each by name; from award registers, the agencies that funded it.",
        excludes="partners, collaborators or customers that do not fund it.",
        example='"National Science Foundation; U.S. Department of Energy; Walton Family Foundation."',
        page_hints=("funding", "sponsors", "funders", "supporters", "partners", "about"),
        searches=('{name} funded by OR sponsored by',),
        registries=("nsf_awards", "usaspending"),
    ),
    # ---------------------------------------------------------- national_laboratory
    FieldSpec(
        "sponsoring_agency", "Sponsoring Agency",
        "The federal agency that sponsors or owns it (e.g. DOE, NASA, NIST, USDA, DoD), and "
        "the contractor that operates it when stated.",
        excludes="a one-off grant funder.",
        example='"U.S. Department of Energy; operated by UChicago Argonne LLC."',
        essential_for=("national_laboratory",),
        page_hints=_ABOUT + ("governance", "sponsors", "management"),
        searches=('{name} "Department of Energy" OR operated OR managed OR sponsored',),
        registries=("wikidata", "ror"),
    ),
    FieldSpec(
        "formal_national_designation", "Formal Designation Confirmed",
        "Its formal designation as a page states it (e.g. 'DOE national laboratory', "
        "'Federally Funded Research and Development Center (FFRDC)').",
        excludes="'national' in its name, or being funded by a federal agency.",
        example='"One of 17 DOE national laboratories; an FFRDC."',
        page_hints=_ABOUT + ("history", "ffrdc"),
        searches=('{name} "national laboratory" OR FFRDC',),
        registries=("wikidata",),
    ),
    FieldSpec(
        "topic_program_area", "Relevant Program Area",
        "Its programme area, directorate or division that works on the topic, by name, "
        "and what it does.",
        example='"Water Power Program - marine and hydrokinetic energy testing."',
        essential_for=("national_laboratory",),
        page_hints=("research", "programs", "divisions", "capabilities", "directorates"),
        searches=('{name} {topic} program OR division',),
    ),
    # ------------------------------------------------------------- applied_facility
    FieldSpec(
        "facility_type_operator", "Facility Type and Operator",
        "What kind of facility it is (test bed, pilot plant, demonstration site, user "
        "facility) and who operates it.",
        example='"Pilot-scale desalination test bed operated by the Bureau of Reclamation."',
        essential_for=("applied_facility",),
        page_hints=_ABOUT + ("facility", "capabilities"),
        searches=('{name} facility operated by',),
        registries=("wikidata", "ror"),
    ),
    FieldSpec(
        "testing_demonstration_scope", "What It Tests or Demonstrates",
        "What can be tested or demonstrated there: technologies, scales, conditions, "
        "equipment, as stated.",
        example='"Pilot testing of membrane systems up to 50,000 gallons per day."',
        essential_for=("applied_facility",),
        page_hints=("capabilities", "services", "testing", "equipment", "facilities"),
        searches=('{name} testing capabilities',),
    ),
    FieldSpec(
        "current_project", "A Current Project",
        "A named current project at the facility, with its partner or dates when stated.",
        page_hints=("projects", "news", "case-studies"),
        searches=('{name} project {year}',),
    ),
    # ------------------------------------------------------------ hospital_clinical
    FieldSpec(
        "clinical_research_focus", "Clinical or Research Focus on the Topic",
        "Its clinical or research focus on the topic: specialties, programmes, trials, "
        "institutes, as stated.",
        essential_for=("hospital_clinical",),
        page_hints=("research", "clinical-trials", "institutes", "specialties", "innovation"),
        searches=('{name} {topic} research OR clinical',),
    ),
    FieldSpec(
        "parent_academic_link", "Parent or Academic Link",
        "Its parent health system and its academic affiliation (medical school, university) "
        "as stated.",
        example='"Part of Banner Health; academic medical center of the University of Arizona."',
        page_hints=_ABOUT + ("affiliations", "academics"),
        searches=('{name} affiliated OR "part of" health system university',),
        registries=("wikidata", "ror"),
    ),
    FieldSpec(
        "hospital_type_scale", "Type and Scale",
        "Hospital type (academic medical center, community, children's, VA...) and the scale "
        "a page or register states: beds, sites, annual patients or staff.",
        example='"Academic medical center; 487 licensed beds; 12 clinics."',
        essential_for=("hospital_clinical",),
        page_hints=_ABOUT + ("facts", "at-a-glance", "statistics"),
        searches=('{name} beds',),
        registries=("wikidata",),
    ),
    FieldSpec(
        "current_initiative", "A Current Initiative",
        "A named current initiative, programme or partnership, with dates when stated.",
        page_hints=("initiatives", "news", "programs", "innovation"),
        searches=('{name} initiative {year}',),
    ),
    # --------------------------------------------------------------------- company
    FieldSpec(
        "ownership_and_size", "Public or Private and Size",
        "Ownership (publicly traded with its exchange and ticker, privately held, "
        "employee-owned, subsidiary of a named parent) and the size a page or register "
        "states (employees, revenue, sites) with the year of the figure.",
        excludes="market rankings or 'leading company' claims.",
        example='"Publicly traded (NYSE: MOS); about 13,000 employees (2024)."',
        essential_for=("company",),
        page_hints=_ABOUT + ("company", "investors", "investor-relations", "careers",
                             "leadership", "facts"),
        searches=('{name} employees OR revenue OR "publicly traded" OR "privately held"',
                  '{name} NYSE OR NASDAQ OR subsidiary'),
        registries=("sec", "wikidata"),
    ),
    FieldSpec(
        "topic_business_segment_product", "Relevant Business Segment or Product",
        "Its business segment, product line or named product on the topic, and what it does.",
        excludes="its other businesses.",
        example='"Water Technologies segment - Xylem Vue smart-meter analytics."',
        essential_for=("company",),
        page_hints=("products", "solutions", "segments", "services", "technology", "industries"),
        searches=('{name} {topic} product OR solution',),
    ),
    FieldSpec(
        "mapped_geography_operations", "Where It Operates in the Mapped Geography",
        "Where in the United States it operates (plants, offices, mines, projects, service "
        "areas), each place as stated.",
        example='"Phosphate mines in Florida; potash mines in New Mexico."',
        page_hints=("locations", "operations", "facilities", "offices", "where-we-work"),
        searches=('{name} locations OR facilities OR operations United States',),
        registries=("sec",),
    ),
    # --------------------------------------------------------------------- startup
    FieldSpec(
        "technology_and_problem", "Technology and Problem Addressed",
        "Its technology and the problem it addresses, in its own words.",
        example='"Low-cost soil-moisture sensors that cut farm irrigation water by 30%."',
        essential_for=("startup",),
        page_hints=("technology", "solution", "product", "how-it-works", "about"),
        searches=('{name} startup technology',),
    ),
    FieldSpec(
        "founding_year_location", "Founding Year and Location",
        "The year it was founded and the place, as a page or register states it.",
        example='"Founded in 2021 in Lawrence, Kansas."',
        essential_for=("startup",),
        page_hints=_ABOUT + ("team", "company", "story"),
        searches=('{name} founded',),
        registries=("wikidata", "propublica", "sec"),
    ),
    FieldSpec(
        "published_stage_or_trl", "Stage or TRL",
        "Its development stage or TRL exactly as a page publishes it, with the sentence "
        "that says so.",
        # Architecture V2 5.2 (back on 30 Nov 2026, migration 860): "stage or TRL, only if
        # published". A startup never gets an assumed TRL: no published stage, not found.
        excludes="an estimate or a TRL inferred from what the company does, a funding round "
                 "(that is the funding stage), or a stage of another company's product.",
        example='"TRL 6: our pilot system has been demonstrated at a partner plant (2025)."',
        page_hints=("technology", "how-it-works", "product", "solution", "pilot", "news"),
        searches=('{name} "TRL"', '{name} pilot demonstration stage'),
    ),
    FieldSpec(
        "funding_stage", "Funding Stage",
        "Its funding stage or latest round as stated (pre-seed, seed, Series A...), with the "
        "amount, lead investor and date when stated.",
        excludes="grants (those are a funding signal) or an amount without a round.",
        example='"Seed round of $3.2 million led by Breakthrough Energy Ventures (2025)."',
        fresh_days=365,
        page_hints=("news", "press", "investors", "about"),
        searches=('{name} seed OR "Series A" OR "Series B" OR raised',),
    ),
    FieldSpec(
        "pilot_customer_evidence", "Pilot or Customer Evidence",
        "A named pilot, customer or deployment, with the partner and date when stated.",
        excludes="unnamed 'customers' or logos without a stated relationship.",
        example='"Pilot with the City of Austin Water Utility (2025)."',
        page_hints=("customers", "case-studies", "pilots", "projects", "news"),
        searches=('{name} pilot OR deployment OR customer',),
        entries=True,
    ),
    # ---------------------------------------------------------- innovation_platform
    FieldSpec(
        "platform_type_operator", "Type and Operator",
        "What kind of platform it is (accelerator, incubator, venture studio, consortium, "
        "testbed network...) and who runs it.",
        example='"Water-technology accelerator run by the nonprofit Imagine H2O."',
        essential_for=("innovation_platform",),
        page_hints=_ABOUT + ("program", "how-it-works"),
        searches=('{name} accelerator OR incubator OR program run by',),
        registries=("propublica", "wikidata"),
    ),
    FieldSpec(
        "sector_focus", "Sector Focus",
        "The sectors it focuses on, as stated.",
        page_hints=_ABOUT + ("focus", "sectors"),
    ),
    FieldSpec(
        "platform_offerings", "What It Offers",
        "What it offers participants: funding, mentoring, lab space, pilots, investor "
        "access, as stated, with amounts when given.",
        example='"$50,000 investment, 6-month mentoring, pilot introductions with utilities."',
        essential_for=("innovation_platform",),
        page_hints=("programs", "services", "offerings", "apply", "benefits", "what-we-offer"),
        searches=('{name} program offers mentoring OR funding',),
    ),
    FieldSpec(
        "scale_indicator", "Scale Indicator",
        "A number a page gives for its scale (startups supported, members, capital "
        "deployed, cohorts) with its year.",
        example='"190 startups accelerated since 2009."',
        page_hints=("impact", "about", "portfolio", "results"),
        searches=('{name} startups supported OR cohorts OR portfolio companies',),
    ),
    # --------------------------------------------------------------------- investor
    FieldSpec(
        "investor_type_headquarters", "Type and Headquarters",
        "Investor type (venture capital, corporate VC, family office, impact fund, angel "
        "network, public fund) and its headquarters city.",
        example='"Venture capital firm headquartered in Boston, Massachusetts."',
        essential_for=("investor",),
        page_hints=_ABOUT + ("firm", "team", "contact"),
        searches=('{name} venture capital headquartered',),
        registries=("wikidata", "sec"),
    ),
    FieldSpec(
        "sector_stage_focus", "Sector and Stage Focus",
        "The sectors and stages it invests in, as stated.",
        example='"Climate and water technology; seed to Series B."',
        essential_for=("investor",),
        page_hints=("strategy", "approach", "focus", "thesis", "about"),
        searches=('{name} invests in seed OR "Series A" sectors',),
    ),
    FieldSpec(
        "geographic_focus", "Geographic Focus",
        "Where it works or invests, as stated.",
        page_hints=("strategy", "approach", "about", "where-we-work"),
    ),
    FieldSpec(
        "published_fund_size", "Fund Size",
        "A fund size or assets under management it publishes, with the fund name and year.",
        example='"Fund III, $350 million (2024)."',
        page_hints=("funds", "about", "news", "press"),
        searches=('{name} fund million closed',),
    ),
    FieldSpec(
        "topic_investment_thesis", "Investment Thesis on the Topic",
        "Its investment thesis on the topic, in its own words, with named portfolio "
        "companies on the topic when listed.",
        page_hints=("thesis", "strategy", "portfolio", "focus"),
        searches=('{name} {topic} investment portfolio',),
    ),
    # ------------------------------------------------------------------- government
    FieldSpec(
        "jurisdiction_parent_agency", "Jurisdiction and Parent Agency",
        "Its jurisdiction (federal, state, county, city, tribal; which one) and its parent "
        "agency or department.",
        example='"State of Arizona; a division of the Arizona Department of Water Resources."',
        essential_for=("government",),
        page_hints=_ABOUT + ("organization", "divisions", "leadership", "structure"),
        searches=('{name} division OR agency OR department of',),
        registries=("wikidata", "ror"),
    ),
    FieldSpec(
        "topic_mandate_program", "Relevant Mandate or Program",
        "Its mandate, statute or named programme on the topic and what it does.",
        essential_for=("government",),
        page_hints=("programs", "initiatives", "mission", "about"),
        searches=('{name} {topic} program',),
    ),
    FieldSpec(
        "visible_funding_programs", "Funding Programs",
        "Funding programmes it lists (grants, rebates, loans, cost-share) by name, with "
        "amounts and deadlines when stated.",
        example='"Water Infrastructure Finance Authority loans; up to $5 million per project."',
        page_hints=("grants", "funding", "loans", "incentives", "rebates", "financial-assistance"),
        searches=('{name} grant program OR loan program',),
    ),
    # --------------------------------------------------------- foundation_nonprofit
    FieldSpec(
        "mission_sector_focus", "Mission and Sector Focus",
        "Its mission and sector focus in its own words; from a tax filing register, its "
        "NTEE category and size (revenue, assets) with the filing year.",
        example='"Mission: safe water for rural communities. NTEE C20 (water conservation); '
                'revenue $4.1M (2023 filing)."',
        essential_for=("foundation_nonprofit",),
        page_hints=_ABOUT + ("mission", "what-we-do"),
        searches=('{name} mission nonprofit',),
        registries=("propublica",),
    ),
    FieldSpec(
        "relevant_program", "A Relevant Program",
        "A named programme relevant to the topic and what it does.",
        essential_for=("foundation_nonprofit",),
        page_hints=("programs", "initiatives", "what-we-do", "projects"),
        searches=('{name} {topic} program',),
    ),
    FieldSpec(
        "programs_grant_themes", "Programs and Grant Themes",
        "Its programme or grant themes and named grant programmes, as stated.",
        page_hints=("grants", "programs", "funding", "what-we-fund"),
        searches=('{name} grants themes OR "what we fund"',),
    ),
    # ---------------------------------------------------------- association_network
    FieldSpec(
        "association_type", "Type",
        "What kind of association or network it is (trade association, professional "
        "society, consortium, coalition, cooperative); from a tax filing register, its "
        "exemption type (e.g. 501(c)(6)).",
        example='"Trade association of water utilities; 501(c)(6)."',
        essential_for=("association_network",),
        page_hints=_ABOUT + ("membership",),
        searches=('{name} association OR consortium OR coalition members',),
        registries=("propublica", "wikidata"),
    ),
    FieldSpec(
        "sector_geographic_scope", "Sector Focus and Geographic Scope",
        "The sectors it covers and its geographic scope (national, regional, state).",
        page_hints=_ABOUT + ("membership", "chapters"),
    ),
    FieldSpec(
        "member_types", "Member Types",
        "The kinds of members it has (utilities, companies, universities, individuals...), "
        "with the number of members when stated and the date of that count, as the page "
        "gives it.",
        example='"About 450 members: water utilities, engineering firms and equipment makers."',
        essential_for=("association_network",),
        page_hints=("members", "membership", "join", "member-directory"),
        searches=('{name} members include OR membership',),
    ),
    FieldSpec(
        "current_initiative_working_group", "Current Initiative or Working Group",
        "A named initiative, committee or working group active now: its kind, its name "
        "and what it does, and under it each standard or guideline it produced, by name "
        "with the association's role - Authored, Adopted, Endorsed or Referenced "
        "(Authored only when the page says so).",
        excludes="past initiatives.",
        page_hints=("initiatives", "committees", "working-groups", "programs", "councils"),
        searches=('{name} working group OR committee OR initiative',),
    ),
    FieldSpec(
        "linked_members", "Members",
        "Members a page names, each by name (up to ten).",
        page_hints=("members", "member-directory", "membership", "our-members"),
        searches=('{name} member companies',),
    ),
    FieldSpec(
        "network_scope_locations", "Network Scope and Locations",
        "Its chapters, sections or locations, as stated.",
        page_hints=("chapters", "sections", "locations", "regions"),
    ),
)

FIELDS: dict[str, FieldSpec] = {spec.key: spec for spec in SPECS}


def spec(key: str) -> FieldSpec | None:
    return FIELDS.get(key)


def criteria() -> dict[str, str]:
    """{box: the instruction the model reads}."""
    return {key: s.criteria() for key, s in FIELDS.items()}


def essential(category: str | None) -> tuple[str, ...]:
    """The boxes a record of this category is not useful without, common ones first."""
    return tuple(s.key for s in SPECS if ALL in s.essential_for) + tuple(
        s.key for s in SPECS if category and category in s.essential_for)


def page_hints() -> dict[str, tuple[str, ...]]:
    return {key: s.page_hints for key, s in FIELDS.items() if s.page_hints}


def searches() -> dict[str, tuple[str, ...]]:
    return {key: s.searches for key, s in FIELDS.items() if s.searches and s.sought}


def time_sensitive() -> frozenset[str]:
    return frozenset(key for key, s in FIELDS.items() if s.fresh_days)


def registries_for(keys) -> dict[str, list[str]]:
    """{register: [the wanted boxes it can state]}."""
    out: dict[str, list[str]] = {}
    for key in keys:
        for name in (FIELDS[key].registries if key in FIELDS else ()):
            out.setdefault(name, []).append(key)
    return out


def sought(key: str) -> bool:
    s = FIELDS.get(key)
    return bool(s and s.sought)
