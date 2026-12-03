-- New database, migration 001: the records (organizations, events, people).
-- Generated from "Field definitions.docx" (3 Dec 2026): every data field is a column,
-- and its definition is the column's comment. Applied to the local copy first.
-- Rollback: rollback/001_records.sql.

BEGIN;

CREATE SCHEMA IF NOT EXISTS directory;
COMMENT ON SCHEMA directory IS 'COMPASS new database (design: docs/DATABASE_NEW_DESIGN.md).';

-- What every record has, whatever its type. The record tables share its id.
CREATE TABLE directory.record (
    record_id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    record_type text NOT NULL CHECK (record_type IN ('organization', 'event', 'person', 'hub')),
    name text NOT NULL,
    status text NOT NULL DEFAULT 'Pending review' CHECK (status IN ('Imported', 'Pending review', 'Parked', 'Verified', 'Rejected', 'Proposed', 'Approved')),
    origin text NOT NULL CHECK (origin IN ('Explore and Map', 'Data Feed', 'Updating agent', 'Manual', 'Imported')),
    owner_user_id uuid,
    created_at timestamptz NOT NULL DEFAULT now(),
    created_by uuid,
    updated_at timestamptz NOT NULL DEFAULT now(),
    deleted_at timestamptz,
    deleted_by uuid,
    purge_after timestamptz,
    merged_into uuid REFERENCES directory.record (record_id),
    UNIQUE (record_id, record_type),
    CHECK (merged_into IS NULL OR merged_into <> record_id),
    CHECK ((deleted_at IS NULL) = (deleted_by IS NULL))
);

COMMENT ON TABLE directory.record IS 'One row per organization, event, person and hub: what every record shares (status, owner, origin, dates, deletion, merge).';
COMMENT ON COLUMN directory.record.name IS 'The record''s display name (its Name or Full name), for lists and search.';
COMMENT ON COLUMN directory.record.status IS 'Imported, Pending review, Parked, Verified, Rejected; for a hub Proposed, Approved, Rejected. Only a person sets Verified or Rejected (rule added with the safety rules).';
COMMENT ON COLUMN directory.record.origin IS 'Where the record came from.';
COMMENT ON COLUMN directory.record.owner_user_id IS 'The account that brought it in (Monitor and Review show a person''s own). Linked once the accounts table is built.';
COMMENT ON COLUMN directory.record.purge_after IS 'Set by Delete: the purge job empties the record after this date unless it is restored.';
COMMENT ON COLUMN directory.record.merged_into IS 'The record this one was merged into (a duplicate).';

CREATE TABLE directory.organization (
    record_id uuid PRIMARY KEY,
    record_type text NOT NULL DEFAULT 'organization' CHECK (record_type = 'organization'),
    name text NOT NULL,
    other_names text[],
    website text,
    description text,
    category text,
    category_type text,
    classification_note text,
    primary_sector text,
    other_sectors text[],
    topics text[],
    parent_organization text,
    operated_by text,
    city text,
    state char(2),
    region text,
    country text,
    is_multi_location boolean,
    other_locations jsonb,
    source_urls jsonb,
    match_reason text,
    match_strength text CHECK (match_strength IN ('Strong', 'Moderate')),
    current_activities jsonb,
    recent_activity jsonb,
    funding_signal jsonb,
    funding_summary text,
    technical_focus text,
    technical_approach text,
    international_connections jsonb,
    um6p_ocp_connection jsonb,
    ghus_notes text,
    academic_units_programs jsonb,
    institution_control text,
    institutional_designations text[],
    rankings jsonb,
    center_type text,
    main_funders text[],
    sponsoring_agency text,
    national_designation text,
    lab_program_area jsonb,
    facility_type text,
    testing_capabilities jsonb,
    hospital_type text,
    hospital_scale jsonb,
    academic_affiliation text,
    clinical_research_focus jsonb,
    company_public_private text,
    company_size jsonb,
    products_segments jsonb,
    us_operations jsonb,
    technology_use_case text,
    founding_year smallint CHECK (founding_year BETWEEN 1800 AND 2100),
    founding_location text,
    development_stage text,
    trl smallint CHECK (trl BETWEEN 1 AND 9),
    funding_stage text,
    commercial_validation jsonb,
    platform_offerings jsonb,
    platform_scale text,
    investment_sector_focus text[],
    investment_stage_focus text[],
    fund_size text,
    assets_under_management text,
    investment_thesis text,
    geographic_focus text[],
    jurisdiction text,
    mandates_programs jsonb,
    government_funding_programs jsonb,
    foundation_mission text,
    grant_programs jsonb,
    financial_scale jsonb,
    tax_exempt_status text,
    network_scope text,
    member_types jsonb,
    initiatives_working_groups jsonb,
    named_members jsonb,
    website_domain text,
    city_id integer,
    um6p_ocp_status text NOT NULL DEFAULT 'Not yet checked' CHECK (um6p_ocp_status IN ('Found', 'Not found so far', 'Not yet checked')),
    FOREIGN KEY (record_id, record_type) REFERENCES directory.record (record_id, record_type)
);

COMMENT ON TABLE directory.organization IS 'One row per organization: one column per data field of Field definitions.docx, plus the columns the platform needs. Shared columns (status, owner, dates) are in record.';
COMMENT ON COLUMN directory.organization.name IS 'Name: The organization''s own full, official name, written exactly as the organization writes it on its own website, legal line or letterhead, with its own capitals, accents and punctuation. It is the record''s identity: searches, award registers and duplicate checks are all matched against it. For a unit of a larger institution (a lab, centre, department or division) it is the unit''s own name; the institution goes in Parent Organization. The acronym is not added in brackets (it goes in Other Names). Never a page title, tagline, programme, product or event name.';
COMMENT ON COLUMN directory.organization.other_names IS 'Other Names: Every other name that refers to this organization and only to it: its acronym, short names it uses for itself, former names after a rename or merger, and its legal name when it differs from the name it presents. Used to catch duplicates and to find the record whatever name a user types. Format: a list of names. Not: the parent''s name, names of its programmes or products, or spelling variants of the Name. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.website IS 'Website: The homepage of the organization''s own website, on its own domain - or, for a unit of a university, agency or company, the unit''s own home page on the parent''s domain. It is how a person checks the record, how the agents read the organization''s own pages, and how duplicates are found (one website, one organization). Format: a full address starting with https://, seen in a source, never built from the name. Not: a news article, a blog or news sub-site, a directory or database page (LinkedIn, Crunchbase, Wikipedia), a faculty page, the parent''s homepage, another organization''s site, or a foreign site for a US organization. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.description IS 'Description: What the organization is and its overall purpose, in 2 to 3 factual sentences in the third person, taken from its own account of itself. The first sentence states the kind of organization and its main job (the classification check reads it as the evidence for the Category); the next sentences state its main work and whom it serves. It is about this organization only. What it works on technically, how, and what it is doing now belong in Technical Focus, Technical Approach and Current Activities. Not: taglines or praise, a bare category, sentences about the website, phrases such as ''is described as'', or how GHUS could use it. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.category IS 'Category: What the organization IS - its main job - as exactly one of the 12 GHUS categories: University / Academic Institution; Research Center / Institute / Laboratory; National Laboratory; Applied Research Facility / Testbed / Field Site; Hospital / Clinical System / Medical Center; Company / Corporate Organization; Startup / Emerging Technology Company; Innovation & Entrepreneurship (E&I) Platform; Investor / Funding Platform; Government Agency / Public Authority; Foundation / Nonprofit; Association / Consortium / Network. Rules, in order: a hospital or medical center is always Hospital; a formally designated national laboratory (FFRDC list or charter) is always National Laboratory, even when a university operates it; any other formal unit of a university is University; otherwise decide by main job. A startup is judged by development stage, not age. Never decided by sector, funder, parent or fame. It decides which category fields below are researched.';
COMMENT ON COLUMN directory.organization.category_type IS 'Category Type: Which kind of organization it is within its category, chosen only from that category''s own list (for example Department or Main Institution for a university; Accelerator, Incubator or Venture Studio for a platform; Venture Capital Firm or Corporate Venture Arm for an investor; Trade Association or Research Consortium for an association). It replaces the separate platform-type, investor-type and association-type fields. ''Not Applicable'' is a deliberate choice when no type fits and always needs a Classification Note; when the evidence is missing the type is left empty, never guessed.';
COMMENT ON COLUMN directory.organization.classification_note IS 'Classification Note: One sentence for the reviewer, written only when the category or the type was genuinely hard to choose or the type is Not Applicable: it names the alternatives and the evidence for the choice. A record with a note is flagged for a person to check. Not: a description of the organization, or a note when there is no doubt.';
COMMENT ON COLUMN directory.organization.primary_sector IS 'Primary Sector: The one broad field the organization''s own work belongs to most, as a short common name (e.g. Agriculture, Water, Energy, Health, Finance). Reuse a name already on the sector list when it means the same thing ("Healthcare" is Health). Write a new name only when none fits. Decide from what the organization does (its mission, programs, products), not from the search that found it, its partners or its funders. Use a field, not a subject: "Water" is a sector, "desalination" is a Topic. Exactly one value.';
COMMENT ON COLUMN directory.organization.other_sectors IS 'Other Sectors: Up to two more broad fields the organization substantially works in, following the same rules as Primary Sector. A field counts only if the organization has a program, product line or department in it, not a single mention or project. Most important first, never repeating the Primary Sector. Empty if there are none.';
COMMENT ON COLUMN directory.organization.topics IS 'Topic: What the organization specifically works on within its sector, as short phrases separated by ";", such as "membrane desalination; brackish groundwater". It is always narrower than the sector and never repeats it alone ("Water" is a sector, not a topic). Take it from the organization''s own programs, research areas or products, not from the search that found it or a single news item.';
COMMENT ON COLUMN directory.organization.parent_organization IS 'Parent Organization: The organization this one formally belongs to - it is a unit, division, department, centre or subsidiary of it (for example a lab of a university, an agency division under its department, a subsidiary under its parent company, a hospital under its health system). Recorded as a link to the parent''s own record, with the source that shows it. It builds the organization tree, so a unit and its parent are never merged. Not: a funder, partner, member network or academic affiliate (see Academic Affiliation) - those are other links. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.operated_by IS 'Operated By: The organization that runs this one day to day under a contract or agreement, when it differs from the owner or sponsor: the contractor that operates a national laboratory (UChicago Argonne LLC for Argonne), the organization that operates a facility or test bed, or the organization that runs an E&I platform. Recorded as a link to the operator''s record, with its source. Not: the funder or sponsoring agency (see Sponsoring Agency), or the parent it belongs to. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.city IS 'City: The city of the organization''s headquarters - or, for a unit, the city where the unit itself sits (a campus city, a laboratory''s site, a field station''s town) - taken from a postal address, the footer or contact page of its own site, or an official register. It places the organization on the map and drives the City filter and regional requests. Format: the city name only. Not: a place it only works in, serves or has projects in, an event venue, or a branch office when the headquarters is named elsewhere. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.state IS 'State: The US state of the same address as the City, as its two-letter postal code (AZ, CA, DC). It drives the State filter and sets the Region. Empty for an organization outside the United States. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.region IS 'Region: One of the 7 GHUS regions - Northeast; Mid-Atlantic; Southeast; Midwest / Great Lakes; South Central / Texas Gulf; Mountain West / Rocky Mountain; West Coast / Pacific - set automatically from the State. ''Not Applicable (Non-US)'' outside the United States. Never entered by hand or by the AI.';
COMMENT ON COLUMN directory.organization.country IS 'Country: The country of the same address. ''United States'' for every US organization, spelled exactly so (never US, USA or United States of America), and other countries by their English name. Never assumed: an English website or a US partner does not make a foreign organization American. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.is_multi_location IS 'Multi-Location: Yes when the organization itself has more than one physical site (several campuses, offices, plants, mines, field stations or chapters), so its City is only its headquarters; No otherwise. Set from Other Locations. Not: places it serves or sells to, or partners'' sites.';
COMMENT ON COLUMN directory.organization.other_locations IS 'Other Locations: The organization''s own physical sites other than its headquarters - campuses, offices, plants, mines, laboratories, field stations, and for an association its chapters or sections - each with its city, state and country and what is there. It is the one place for physical presence for every category. Not: the headquarters (City, State, Country), territories it serves (Geographic Focus, Network Scope, US Operations), or partners'' locations. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.source_urls IS 'Source URLs: The pages the record''s information was taken from, each about this organization, so a person can check every fact. Not: search result pages, pages about another organization, or the same article twice.';
COMMENT ON COLUMN directory.organization.match_reason IS 'Match Reason: Why this organization fits the request it was found for, in 1-2 sentences citing what its own pages say it does on the requested topic. It is how a GHUS reader judges the result. Not: fame, size or rankings, its sector name alone, what similar organizations do, or how GHUS could work with it. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.match_strength IS 'Match Strength: How central the requested topic is to the organization: Strong when the topic is its main work, Moderate when it is one part of its work. A whole university or a large company is usually Moderate unless the record is the unit that does the work.';
COMMENT ON COLUMN directory.organization.current_activities IS 'Current Activities: What the organization is actively doing on the topic: its named projects, initiatives, programmes and services, as structured entries - each with its name, kind (project, initiative, programme, service), a one-sentence description, partners, funder when stated, and start and end dates. Projects completed in the last three years are kept and marked completed, so history is not lost. It is the one field for projects in every category - research centre projects, a facility''s current project and a hospital''s current initiative are entries here. Not: general mission statements, plans not yet started, or unnamed ''projects''. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.recent_activity IS 'Recent Activity: Specific, dated milestones the organization itself reached recently - a programme launched, a facility opened, a partnership signed, a report published, an award won, a round raised - up to five, newest first, each with the date of the milestone as the page gives it and one sentence. It shows the organization is active now and gives GHUS a concrete opening. Not: ongoing work without a date (that is Current Activities), events it will attend, news about other organizations, or the page''s publication date used as the milestone date. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.funding_signal IS 'Funding Signal: Every documented grant, award, contract, investment or budget that THIS organization received, current or past, as structured entries: funder, purpose, amount exactly as written with currency and qualifiers (''up to'', ''approximately'') or ''amount not disclosed'', and the timeline as stated (''2022-2026'', ''awarded 2019'', ''ongoing''). Up to five entries, ongoing and topic-related first. A quote must show the organization as the recipient; a consortium award is labelled as the consortium''s, with this organization''s share only when stated. It is the single source for Funding Summary, Main Funders and a startup''s Funding Stage. Not: money it gives or distributes to others (see Grant Programs and Priorities, Government Funding Programs), programmes it administers, open calls, donation buttons, or inferred, converted or added-up amounts. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.funding_summary IS 'Funding Summary: A one- or two-sentence summary of the organization''s funding, generated from the Funding Signal entries only - never researched separately. It names the main funders and the period, and a total only when a source itself states one. Not: any funder or amount absent from Funding Signal. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.technical_focus IS 'Technical Focus: The technical or scientific subjects the organization works on, in a few precise words, narrower than its sector (for example ''membrane desalination of brackish groundwater'', ''phosphogypsum reuse''). For a research centre it is its research focus on the topic. Used to match it with UM6P and OCP needs. Not: slogans, the sector name alone, or a list of everything it does. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.technical_approach IS 'Technical Approach: How the organization does its technical work: the methods, technologies, equipment, facilities and platforms its pages name, in 1-2 sentences. It tells GHUS what the organization could bring to a joint project. Not: marketing claims (''cutting-edge'', ''AI-powered'' without saying what it does) or goals. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.international_connections IS 'International Connections: Named partners, offices, programmes, projects or members the organization has outside the United States, as structured entries: partner, country and relationship type (partnership, office, project, programme, member). Morocco and Africa are listed first. Not: a link with UM6P, OCP or INNOVX (that is UM6P/OCP Connection), international students, unnamed global clients, a translated website, or ''global'' in a slogan. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.um6p_ocp_connection IS 'UM6P/OCP Connection: A specific, evidenced relationship between the organization and UM6P (Mohammed VI Polytechnic University and its units, including UM6P United States), OCP Group (and its units, including OCP Nutricrops and the OCP Foundation) or INNOVX (and its funds and ventures): a partnership, joint project, agreement, membership, office, funding or a jointly held event - with the entity, the kind of link, the year and the source. It is the strongest signal for GHUS. Not: both names merely mentioned on the same page, a link with Morocco or another Moroccan organization, or ''UM6'' without the P. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.ghus_notes IS 'GHUS Notes: GHUS''s own notes on the organization: meetings, contacts, who attended, decisions and links to reports. Written by people only; never filled by the AI.';
COMMENT ON COLUMN directory.organization.academic_units_programs IS 'University: Relevant Academic Units and Programs: The units and programmes of the university that work on the requested topic, as structured entries: kind (school, department, lab, centre, institute, or degree / research programme), exact name, and one sentence on its work on the topic - most specific and most active first. It is the door into a university that is too large to approach as a whole. A unit with its own site, staff and work should also become its own record, linked to the university through Parent Organization. Not: the university as a whole, course listings, generic units (''engineering''), or units of another university. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.institution_control IS 'University: Public or Private: Whether the university is Public (owned or chartered by a state) or Private (nonprofit or for-profit), as the university or an official register (IPEDS) states it. Public and private universities partner and contract under different rules. Not: inferred from the name (''State'' in a name), tuition or funding sources. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.institutional_designations IS 'University: Institutional Designations: The formal federal designations the university holds, as one list, each as stated: land-grant (1862, 1890 or 1994), sea-grant, space-grant, sun-grant, HBCU, HSI or another federal designation. Land-grant universities run agricultural research stations and Cooperative Extension in every county, which matters for OCP''s agriculture work. Source: the university''s About page or the USDA NIFA list. Not: a designation held by another campus of the same system. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.rankings IS 'University: Rankings: The university''s positions in the four recognised rankings only - QS, Times Higher Education, U.S. News and ARWU - overall or by subject, each with publisher, ranking name, edition year, ranked entity and the exact position as published (a number, a tie such as ''=25'', or a band such as ''201-250''). Used to compare academic partners. Not: any other ranking, ''top-ranked'' claims, a ranking without year or position, or the university''s rank given to one of its labs or departments. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.center_type IS 'Research Center: Center Type: The program or model the center belongs to, as stated, for example an NSF Engineering Research Center, a DOE Energy Frontier Research Center, a USDA ARS laboratory, an extension research center, or a multi-institution research consortium. It tells GHUS which program the center sits in and how it is organized. Never who operates it: independent, nonprofit, corporate or government is the Category Type. The institution it belongs to is the Parent Organization. Not: a funder''s name on its own.';
COMMENT ON COLUMN directory.organization.main_funders IS 'Research Center: Main Funders: The organizations that fund the centre, each by name: federal and state agencies, foundations, companies. Built first from the Funding Signal entries; funders the centre''s own pages or annual report name without an award amount are kept too, each with its source. It shows how the centre is sustained and which funders GHUS could approach. Not: partners, collaborators or customers that do not fund it. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.sponsoring_agency IS 'National Lab: Sponsoring Agency: The federal agency that sponsors or owns the laboratory - the Department of Energy, NASA, NIST, USDA, the Department of Defense... Engagement with a national laboratory follows its sponsoring agency''s rules. The contractor that manages it goes in Operated By. Not: an agency that only funds one project there. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.national_designation IS 'National Lab: National Designation: The formal designation that makes it a national laboratory, as stated: one of the DOE national laboratories, a Federally Funded Research and Development Center (FFRDC) on the NSF master list, or a similar charter. It confirms the category; without it the organization is a Research Center. Not: ''National'' in its name, federal funding, or being housed in an agency. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.lab_program_area IS 'National Lab: Program Area: The programme area, directorate or division of the laboratory that works on the requested topic, by name, with one sentence on what it does - the part of a very large laboratory GHUS should contact. Not: the laboratory as a whole. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.facility_type IS 'Facility: Facility Type: What the facility is used for, as stated: test bed, pilot plant, demonstration site, user facility, field station or proving ground. Never who operates it: independent, government, corporate or nonprofit is the Category Type, and the operator''s name goes in Operated By.';
COMMENT ON COLUMN directory.organization.testing_capabilities IS 'Facility: Testing and Demonstration Capabilities: What can be tested or demonstrated at the facility, as structured detail: the technologies, the scale (bench, pilot, field, commercial), the conditions (climate, water types, soils) and the equipment, with capacities and units when stated (for example ''membrane systems up to 50,000 gallons per day''). It tells GHUS whether a UM6P or OCP technology could be trialled there. Not: research topics with no testing service. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.hospital_type IS 'Hospital: Hospital Type: The hospital''s clinical role, as stated: general acute-care, community, children''s, specialty (with the specialty, e.g. cancer, cardiac, rehabilitation) or critical-access hospital. Never its ownership or status: standalone, nonprofit system, for-profit system, public/government or academic medical center is the Category Type. Its health system is the Parent Organization, and its university link is Academic Affiliation.';
COMMENT ON COLUMN directory.organization.hospital_scale IS 'Hospital: Hospital Scale: The hospital''s size as a page or register states it - licensed beds, number of sites, annual patients or staff - each figure with its own year, since they change independently. Not: rankings or ''leading'' claims, or estimates. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.academic_affiliation IS 'Hospital: Academic Affiliation: The medical school or university the hospital is academically affiliated with (teaching, residency, research), as stated, recorded as a link to that organization''s record. It is distinct from the Parent Organization (the health system that owns it). Not: research partners without a formal affiliation. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.clinical_research_focus IS 'Hospital: Clinical and Research Focus: What the hospital does on the requested topic, as typed entries: clinical specialties, research programmes, institutes, clinical trials or innovation centres, each by name. Health is a GHUS sector; this shows where the hospital''s work meets it. General technical subjects stay in Technical Focus. Not: general patient services unrelated to the topic. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.company_public_private IS 'Company: Public or Private: Whether the company is publicly traded (with its exchange and ticker, for example NYSE: MOS) or privately held (including family- or employee-owned), as its pages or filings state. A subsidiary''s parent company goes in Parent Organization. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.company_size IS 'Company: Company Size: The company''s size as stated - employees, revenue, number of sites or customers - each figure with its own year, since size changes independently of ownership. Not: market rankings, ''leading company'' claims or estimates. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.products_segments IS 'Company: Relevant Products and Business Segments: The parts of the company that work on the requested topic, as typed entries: a business segment or division, a product line, or a named product - each with one sentence on what it does (for example ''Water Technologies segment'', ''Xylem Vue smart-meter analytics''). Not: its other businesses. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.us_operations IS 'Company: US Operations: Where in the United States the company operates - its service areas, markets and project regions - each place as stated, with what it does there. Its own physical sites (plants, mines, offices) are listed in Other Locations. Not: countries it exports to. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.technology_use_case IS 'Startup: Technology and Use Case: What the startup builds and what it is used for: first the technology (product or method), then the problem or use case it addresses and any effect it publishes (water saved, yield gained, cost cut), each part supported by its own source. This is the core of a startup record for matching with OCP, UM6P and INNOVX. Not: slogans or the sector alone. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.founding_year IS 'Startup: Founding Year: The year the startup was founded, as its own page or a business register states it. Not: a year guessed from its domain or first news. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.founding_location IS 'Startup: Founding Location: The city and state where the startup was founded, only when a source states it. This field is optional: it is not researched on its own and it does not count toward completeness. If no source states it, leave it empty, not not_found. Not: its current headquarters (that is City, State, Country).';
COMMENT ON COLUMN directory.organization.development_stage IS 'Startup: Development Stage: How far the startup''s product or business has advanced, exactly as the startup publishes it - for example research, prototype, pilot deployments, first sales, commercial scale - with the sentence that says so. Never estimated from its age, funding or website. Not: a funding round (that is Funding Stage). When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.trl IS 'Startup: TRL: The Technology Readiness Level (1-9) only when the startup or a grant document explicitly publishes it, with the sentence that says so. Optional: most startups do not publish one. Never inferred from the company''s maturity, its development stage or an SBIR phase. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.funding_stage IS 'Startup: Funding Stage: The startup''s financing stage or latest round as stated - pre-seed, seed, Series A, B... - linked to the matching Funding Signal entry, which holds the validated amount, investors and date. Not: grants (they are Funding Signal entries without a round), or an amount without a round. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.commercial_validation IS 'Startup: Commercial Validation: Evidence that the technology is used outside the lab, as typed entries: pilot, customer or deployment - each with the partner''s name, what was done and the date when stated. Not: unnamed ''customers'', or logos and ''trusted by'' walls without a stated relationship. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.platform_offerings IS 'Platform: What It Offers: What the platform gives its participants - investment (with the amount), mentoring, lab or office space, pilot introductions, investor access, training - as stated, with amounts and durations when given. Its kind (accelerator, incubator, venture studio) is the Category Type; who runs it is Operated By; its sectors are the common sectors. Not: offers of another programme. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.platform_scale IS 'Platform: Scale: One figure the platform publishes for its reach - startups supported, cohorts run, members, capital deployed or raised by its startups - with the year or period of the figure. Not: estimates. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.investment_sector_focus IS 'Investor: Investment Sector Focus: The sectors the investor invests in, as its investment mandate states them (for example climate, water technology, agtech). This is its investment mandate, which differs from the investor''s own sector. Its kind (VC firm, corporate venture arm, family office) is the Category Type; its headquarters is City, State, Country. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.investment_stage_focus IS 'Investor: Investment Stage Focus: The stages the investor invests at - pre-seed, seed, Series A, Series B, growth - as stated. Kept apart from the sectors because the two dimensions are filtered separately. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.fund_size IS 'Investor: Fund Size: The size of one named fund the investor has raised, as the investor or the fund''s closing announcement states it, with the fund name, currency and year (e.g. "Fund III, $250M, 2024"). If several funds are listed, use the most recent one. Not: assets under management, several funds added together, or an estimate.';
COMMENT ON COLUMN directory.organization.assets_under_management IS 'Investor: Assets Under Management: The total capital the investor manages across all its funds, as the investor states it, with currency and year (e.g. "$1.2B AUM, 2025"). Not: the size of a single fund (that is Fund Size), or an estimate.';
COMMENT ON COLUMN directory.organization.investment_thesis IS 'Investor: Investment Thesis: The investor''s strategic reasoning on the requested topic, in its own words - what problems it wants to back and why - followed by named portfolio companies on the topic when listed. Not: a repeated list of sectors or stages, or generic statements (''we back great founders''). When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.geographic_focus IS 'Investor or Foundation: Geographic Focus: Where the investor invests or the foundation makes grants - countries, regions or US states - as stated, with the overall scope (global, national, regional, state). It shows whether it covers Africa, Morocco or a US region of interest. Not: its own headquarters or the location of single investments. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.jurisdiction IS 'Government: Jurisdiction: The territory the government body has authority over - which state, county, city or tribal nation, or federal - as stated (for example ''State of Arizona''). Its level is the Category Type; the agency or department it belongs to is the Parent Organization. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.mandates_programs IS 'Government: Relevant Mandates and Programs: What the government body is responsible for on the requested topic, as structured entries that tell apart a legal mandate or statute from a programme - each with its name and one sentence on what it does. Not: its whole mandate unrelated to the topic. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.government_funding_programs IS 'Government: Funding Programs: The funding programmes the government body offers - grants, loans, rebates, cost-share, tax credits - by name, with amounts and deadlines when stated. This is money it gives, kept apart from Funding Signal (money it receives). Not: another agency''s programmes. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.foundation_mission IS 'Foundation: Mission: The foundation''s or nonprofit''s mission in its own words, in one or two sentences. Its sectors are the common sectors; its financial figures go in Financial Scale. Not: slogans. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.grant_programs IS 'Foundation: Grant Programs and Priorities: The grants and programmes the foundation offers, as structured entries: named grant programmes and named programmes relevant to the topic (each with what it does), and the funding priorities or themes it states. This is money and support it gives, kept apart from Funding Signal (money it receives). Not: single grants it received, or programmes on unrelated topics. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.financial_scale IS 'Foundation or Association: Financial Scale: Optional financial figures from a tax filing register (IRS Form 990 data) or an annual report - revenue, total assets, annual grantmaking - each with its filing or report year. Not: estimates, or figures of another organization. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.tax_exempt_status IS 'Foundation or Association: Tax-Exempt Status: The organization''s US tax-exemption type as a register states it - for example 501(c)(3) for a charitable organization or 501(c)(6) for a trade association - and its NTEE code when given. An optional legal fact, kept apart from the Category Type. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.network_scope IS 'Association: Network Scope: The territory the association covers and serves - international, national, regional or a state - as stated. Its sector coverage is the common sectors; its physical chapters and sections are Other Locations. Not: office addresses or members'' locations. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.member_types IS 'Association: Member Types: The kinds of members the association has - utilities, companies, universities, agencies, individuals - with the number of members when stated, the count carrying its own date. It shows who GHUS can reach through the network. Not: named members (see Members). When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.initiatives_working_groups IS 'Association: Active Initiatives and Working Groups: The association''s initiatives, committees and working groups that are active now, as typed entries with name and what each does - concrete ways for GHUS or UM6P to take part. Not: past initiatives. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.named_members IS 'Association: Members: Member organizations the association names, each by exact name and linked to its record when it exists - up to ten, those on the requested topic first. Not: sponsors or partners that are not members. When no source states it, nothing is entered and the platform shows Not Found; it is never guessed.';
COMMENT ON COLUMN directory.organization.website_domain IS 'Platform: the website''s domain (e.g. arizona.edu), for the duplicate check.';
COMMENT ON COLUMN directory.organization.city_id IS 'Platform: the city''s row in the US city list when the city is found there (one spelling for the city filter, coordinates for hub distances). Empty outside the US, or when the city is not on the list or is ambiguous. Linked once the city list is built.';
COMMENT ON COLUMN directory.organization.um6p_ocp_status IS 'Platform: the three states of the UM6P/OCP check (Architecture V2 5.5). The details of a connection found are in um6p_ocp_connection.';

CREATE TABLE directory.event (
    record_id uuid PRIMARY KEY,
    record_type text NOT NULL DEFAULT 'event' CHECK (record_type = 'event'),
    name text NOT NULL,
    event_type text CHECK (event_type IN ('Conference', 'Summit', 'Workshop', 'Forum', 'Symposium', 'Expo', 'Webinar', 'Hackathon', 'Training')),
    description text,
    sectors text[],
    topics text[],
    start_date date,
    end_date date,
    event_status text CHECK (event_status IN ('Scheduled', 'Postponed', 'Cancelled', 'Unannounced', 'Completed')),
    frequency text CHECK (frequency IN ('One-time', 'Annual', 'Every two years', 'Twice a year', 'Quarterly', 'Monthly', 'Irregular')),
    event_format text CHECK (event_format IN ('In person', 'Online', 'Hybrid')),
    venue text,
    city text,
    state char(2),
    country text,
    website text,
    registration_url text,
    registration_deadline date,
    access_type text[] CHECK (access_type <@ ARRAY['Open registration', 'Members only', 'Invitation only', 'Paid', 'Free']),
    attendance jsonb,
    audience text,
    organizers text[],
    um6p_ocp_connection jsonb,
    other_editions jsonb,
    sponsors text[],
    participating_organizations text[],
    speakers jsonb,
    agenda jsonb,
    start_date_precision text NOT NULL DEFAULT 'day' CHECK (start_date_precision IN ('day', 'month', 'year')),
    registration_deadline_precision text NOT NULL DEFAULT 'day' CHECK (registration_deadline_precision IN ('day', 'month', 'year')),
    city_id integer,
    um6p_ocp_status text NOT NULL DEFAULT 'Not yet checked' CHECK (um6p_ocp_status IN ('Found', 'Not found so far', 'Not yet checked')),
    ghus_attended boolean,
    ghus_attendees text,
    ghus_presented boolean,
    ghus_recommend text,
    FOREIGN KEY (record_id, record_type) REFERENCES directory.record (record_id, record_type)
);

COMMENT ON TABLE directory.event IS 'One row per event: one column per data field of Field definitions.docx, plus the columns the platform needs. Shared columns (status, owner, dates) are in record.';
COMMENT ON COLUMN directory.event.name IS 'Name: The event''s official name as its organizer writes it, including the edition when it''s part of the name (e.g. "42nd Annual WateReuse Symposium"). Don''t add a year or place the organizer doesn''t use.';
COMMENT ON COLUMN directory.event.event_type IS 'Event type: What kind of event it is. Choose one: Conference, Summit, Workshop, Forum, Symposium, Expo, Webinar, Hackathon, Training. Choose the type the organizer uses. If the organizer''s word isn''t on the list, choose the closest: a congress or annual meeting is a Conference, a trade show or fair is an Expo, a field day or course is Training.';
COMMENT ON COLUMN directory.event.description IS 'Description: A factual summary of what the event is and covers, in four to six sentences: its purpose, who organizes it, its main topics, the kind of program (talks, exhibition, workshops, field visits), who it is for, and anything notable about this edition. Use only what the sources state. No praise or opinions of your own. A claim the organizer or press makes about the event''s size, reputation or standing is included only in quotation marks, with who made it and the link to the page that says it, e.g. described by its organizer as "the largest water reuse conference in North America".';
COMMENT ON COLUMN directory.event.sectors IS 'Sector: The broad field the event belongs to, in one or two common words, e.g. "Agriculture", "Water", "Energy", "Healthcare", "Finance" or "Education". Use a general, widely understood name, not the event''s own wording and never a specific subject: the specific subject goes in Topic. If the event clearly spans two fields, give both, the main one first.';
COMMENT ON COLUMN directory.event.topics IS 'Topic: The specific subject the event covers, within its sector, as short phrases separated by ";", e.g. "AI in water management; leak detection". Be more specific than the sector, and never repeat it alone ("Water" is a sector, not a topic). Take it from the agenda or program when one is published.';
COMMENT ON COLUMN directory.event.start_date IS 'Start date: The first day of the edition you found, as MM/DD/YYYY (e.g. 03/09/2027 for March 9, 2027). If the source gives only the month and year, write MM/YYYY; if only the year, write YYYY. Always describe a single edition, the one that falls within the time window. The time window is the period the request names (e.g. "in 2027", "this spring"); when the request names no period, it is the next 12 months, from {today} to {one year from today}. If several editions fall within the window, describe the earliest one. If no edition within the window is announced yet, but the event recurs and was last held within the past 12 months, keep it: write "Not found" for the start date and give the last edition''s dates in Other editions. Never work out the next date from the pattern ("held every March"). An event whose only editions fall outside the window is left out, unless the request asks about past events.';
COMMENT ON COLUMN directory.event.end_date IS 'End date: The last day of the same edition, as MM/DD/YYYY. For a one-day event, write the start date again.';
COMMENT ON COLUMN directory.event.event_status IS 'Event status: Whether the edition is Scheduled, Postponed, Cancelled, Unannounced or Completed. Write Scheduled when a source announces an upcoming edition, even if it gives only the month or year. Write Unannounced when the event recurs but no upcoming edition has been announced yet. Write Postponed or Cancelled only when the organizer says so. Write Completed when the edition has already taken place.';
COMMENT ON COLUMN directory.event.frequency IS 'Frequency: How often the event takes place. Choose one: One-time, Annual, Every two years, Twice a year, Quarterly, Monthly, Irregular. Base it on the organizer''s statement or on past editions you can see.';
COMMENT ON COLUMN directory.event.event_format IS 'Format: How people attend. Choose one: In person, Online, Hybrid. Hybrid only when the source says the event can be attended both in person and online.';
COMMENT ON COLUMN directory.event.venue IS 'Venue: The name of the building or site where it takes place, e.g. "Caesars Palace". Leave empty for an online event.';
COMMENT ON COLUMN directory.event.city IS 'City: The city where it takes place. Leave empty for an online event.';
COMMENT ON COLUMN directory.event.state IS 'State: The US state where it takes place, as its two-letter code (e.g. NV). Leave empty outside the US.';
COMMENT ON COLUMN directory.event.country IS 'Country: The country where it takes place. Write the country''s full name in English, e.g. "United States", "Morocco", "United Kingdom". Never an abbreviation such as "USA", "US" or "UK".';
COMMENT ON COLUMN directory.event.website IS 'Website: The event''s own web page, preferably the page for this edition. Not a listing site or news article.';
COMMENT ON COLUMN directory.event.registration_url IS 'Registration link: The page where people register, as the official site gives it. Leave empty if registration isn''t open yet.';
COMMENT ON COLUMN directory.event.registration_deadline IS 'Registration deadline: The last day to register, as MM/DD/YYYY, if the organizer states one. Not an early-bird price deadline unless it''s the only deadline.';
COMMENT ON COLUMN directory.event.access_type IS 'Access: Who can attend and on what terms. Choose one or more: Open registration, Members only, Invitation only, Paid, Free. Use only what the registration information states.';
COMMENT ON COLUMN directory.event.attendance IS 'Attendance: How many people attend. Give each figure as Expected (announced for the edition described) or Actual (reported for a past edition), with the edition and who said it, e.g. "Expected: about 1,500 at the 2027 edition (per organizer); Actual: 1,400 at the 2026 edition (per organizer)".';
COMMENT ON COLUMN directory.event.audience IS 'Audience: Who attends, as the sources describe them, e.g. "researchers, startups, investors, utilities, government".';
COMMENT ON COLUMN directory.event.organizers IS 'Organizer: The organization that runs or hosts the event, by its full official name. If several organize it together, list them separated by ";". A sponsor or partner isn''t an organizer.';
COMMENT ON COLUMN directory.event.um6p_ocp_connection IS 'UM6P/OCP connection: Whether a source shows that one of these entities is involved in the event, and how: as a sponsor, speaker, partner, organizer or attendee. The entities are UM6P, which is Mohammed VI Polytechnic University in Benguerir, Morocco, also written Université Mohammed VI Polytechnique or Mohammed 6 Polytechnic University, and its units; OCP Group, the Moroccan phosphate and fertilizer company, also called OCP S.A. or Office Chérifien des Phosphates, and its units, including OCP Nutricrops and the OCP Foundation; and INNOVX, with its funds and ventures. A name containing only "UM6", without the "P", doesn''t count.';
COMMENT ON COLUMN directory.event.other_editions IS 'Other editions: Other editions of the same event besides the one described. Start each with Past or Upcoming, then its year, dates, place and the link to its page, e.g. "Past – 2025 edition: 03/03/2025–03/06/2025, Las Vegas, NV". Upcoming editions first, then past ones, the most recent first. Up to five. Only editions a source shows: never assume an annual event will take place again.';
COMMENT ON COLUMN directory.event.sponsors IS 'Sponsors: The organizations named as sponsors, separated by ";". Copy the names exactly as written.';
COMMENT ON COLUMN directory.event.participating_organizations IS 'Participating organizations: Other organizations the event names as partners, exhibitors or participants, separated by ";". Up to 12, the most prominent first. Not the organizer or the sponsors.';
COMMENT ON COLUMN directory.event.speakers IS 'Speakers: Confirmed speakers named by the event, each as "Name, role, organization" as written. Up to 12. Professional details only.';
COMMENT ON COLUMN directory.event.agenda IS 'Agenda: The event''s program: the link to the published agenda, and the sessions, tracks or keynotes relevant to the request, each as "Session title – speaker" when the speaker is named. Up to 10, in program order. Only from a published program.';
COMMENT ON COLUMN directory.event.start_date_precision IS 'Platform: how much of start_date the source gave, so 06/2027 or 2027 is stored without inventing a day (start_date then holds the first day of that month or year).';
COMMENT ON COLUMN directory.event.registration_deadline_precision IS 'Platform: the same for the registration deadline.';
COMMENT ON COLUMN directory.event.city_id IS 'Platform: the city''s row in the US city list when the city is found there (one spelling for the city filter, coordinates for hub distances). Empty outside the US, or when the city is not on the list or is ambiguous. Linked once the city list is built.';
COMMENT ON COLUMN directory.event.um6p_ocp_status IS 'Platform: the three states of the UM6P/OCP check (Architecture V2 5.5). The details of a connection found are in um6p_ocp_connection.';
COMMENT ON COLUMN directory.event.ghus_attended IS 'GHUS event notes (Architecture V2 5.4), written by people only: did anyone from GHUS attend?';
COMMENT ON COLUMN directory.event.ghus_attendees IS 'GHUS event notes: who attended.';
COMMENT ON COLUMN directory.event.ghus_presented IS 'GHUS event notes: did GHUS speak or present at it?';
COMMENT ON COLUMN directory.event.ghus_recommend IS 'GHUS event notes: do we recommend attending again?';

CREATE TABLE directory.person (
    record_id uuid PRIMARY KEY,
    record_type text NOT NULL DEFAULT 'person' CHECK (record_type = 'person'),
    full_name text NOT NULL,
    title text,
    organization text,
    city text,
    state char(2),
    country text,
    last_confirmed_year smallint CHECK (last_confirmed_year BETWEEN 1900 AND 2100),
    sectors text[],
    topics text[],
    bio text,
    relevant_work jsonb,
    public_profile_url text,
    linkedin_url text,
    um6p_ocp_connection jsonb,
    applied_experience jsonb,
    international_activity jsonb,
    email text,
    phone text,
    city_id integer,
    um6p_ocp_status text NOT NULL DEFAULT 'Not yet checked' CHECK (um6p_ocp_status IN ('Found', 'Not found so far', 'Not yet checked')),
    FOREIGN KEY (record_id, record_type) REFERENCES directory.record (record_id, record_type)
);

COMMENT ON TABLE directory.person IS 'One row per person: one column per data field of Field definitions.docx, plus the columns the platform needs. Shared columns (status, owner, dates) are in record.';
COMMENT ON COLUMN directory.person.full_name IS 'Full name: The person''s first and last name, written as their official profile writes them. Skip the person if the sources don''t give both names.';
COMMENT ON COLUMN directory.person.title IS 'Title: Their current professional title, as their official profile states it, including their unit when given, e.g. "Associate Professor, Department of Soil Science". Leave the unit out when the profile doesn''t name one.';
COMMENT ON COLUMN directory.person.organization IS 'Organization: The organization they currently work for, by its full official name. It can be any kind: a company, startup, university, research institute, government agency, nonprofit, investor or association, e.g. "Bayer Crop Science" or "University of Arizona". Name the organization itself, not a team, department or role. If sources disagree, use the most recent one.';
COMMENT ON COLUMN directory.person.city IS 'City: The city of their office or campus, as their official page shows it. Never a home address.';
COMMENT ON COLUMN directory.person.state IS 'State: The US state of their workplace, as its two-letter code. Leave empty outside the US.';
COMMENT ON COLUMN directory.person.country IS 'Country: The country of their workplace. Write the country''s full name in English, e.g. "United States", "Morocco", "United Kingdom". Never an abbreviation such as "USA", "US" or "UK".';
COMMENT ON COLUMN directory.person.last_confirmed_year IS 'Last confirmed at organization: The year (YYYY) of the most recent source that shows them working at this organization. Use the current year when the source is the organization''s own current staff or profile page. Leave empty if the source is undated. This is not the year they joined.';
COMMENT ON COLUMN directory.person.sectors IS 'Sector: The broad field their work belongs to, in one or two common words, e.g. "Agriculture", "Water", "Energy", "Healthcare", "Finance" or "Education". Use a general, widely understood name, never a specific subject: the specific subject goes in Topic. If their work clearly spans two fields, give both, the main one first.';
COMMENT ON COLUMN directory.person.topics IS 'Topic: What they specifically work on, within their sector, as short phrases separated by ";", e.g. "soil microbiology; phosphate fertilizers". Be more specific than the sector. Take it from their official profile and work, not from a single paper.';
COMMENT ON COLUMN directory.person.bio IS 'Bio: A professional summary of up to three sentences: their role, background and focus. Summarize their official biography if they have one. Otherwise write it only from what the sources state. Never family, age, personal life or contact details.';
COMMENT ON COLUMN directory.person.relevant_work IS 'Relevant work: Evidence of their work on the topic: named projects, programs, grants or publications, each as a short title with its year when stated, separated by ";". Up to five, the most recent and most relevant to the topic first.';
COMMENT ON COLUMN directory.person.public_profile_url IS 'Public profile: Their profile page on their organization''s own site (staff, faculty or researcher page). A publication or news story isn''t a profile.';
COMMENT ON COLUMN directory.person.linkedin_url IS 'LinkedIn: Their public LinkedIn profile link, only when you can be sure it''s the same person (same name and organization).';
COMMENT ON COLUMN directory.person.um6p_ocp_connection IS 'UM6P/OCP connection: Whether a source shows a connection between this person and one of these entities, and what it is: for example they work or worked there, collaborate on a project with it, co-wrote a publication with its researchers, advise it, or receive funding from it. The entities are UM6P, which is Mohammed VI Polytechnic University in Benguerir, Morocco, also written Université Mohammed VI Polytechnique or Mohammed 6 Polytechnic University, and its units; OCP Group, the Moroccan phosphate and fertilizer company, also called OCP S.A. or Office Chérifien des Phosphates, and its units, including OCP Nutricrops and the OCP Foundation; and INNOVX, with its funds and ventures. A name containing only "UM6", without the "P", doesn''t count.';
COMMENT ON COLUMN directory.person.applied_experience IS 'Teaching or applied experience: Practical work on the topic beyond research: courses they teach, training or extension programs they run, field trials, demonstration sites, industry consulting or technical advisory roles. Up to three, each as a short title with the organization and the years when stated, e.g. "Teaches Soil Fertility Management (SWES 440), University of Arizona".';
COMMENT ON COLUMN directory.person.international_activity IS 'International / Africa activity: Work this person has done outside the United States, as shown by a source. Look especially for work in Africa, and in Morocco above all: it shows they could work with partners there. Count real work only: a research or development project, a field site, a partnership with a local organization, a teaching or visiting position, an advisory role for a foreign government or organization, or a grant for work in that country. Don''t count attending or speaking at a conference, a single visit, having studied or been born in that country, or co-writing a paper with foreign authors without working there. Up to three, each with the country, what they did and the years when stated, Africa and Morocco first.';
COMMENT ON COLUMN directory.person.email IS 'Email: Their official work email, only if it''s publicly listed on an official page and the request asks for contact details. Never a personal address.';
COMMENT ON COLUMN directory.person.phone IS 'Phone: Their official work phone number, only if it''s publicly listed on an official page and the request asks for contact details. Never a mobile or personal number.';
COMMENT ON COLUMN directory.person.city_id IS 'Platform: the city''s row in the US city list when the city is found there (one spelling for the city filter, coordinates for hub distances). Empty outside the US, or when the city is not on the list or is ambiguous. Linked once the city list is built.';
COMMENT ON COLUMN directory.person.um6p_ocp_status IS 'Platform: the three states of the UM6P/OCP check (Architecture V2 5.5). The details of a connection found are in um6p_ocp_connection.';

-- The checks the data fields set on their values.
ALTER TABLE directory.event ADD CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date);
ALTER TABLE directory.organization ADD CHECK (state IS NULL OR state ~ '^[A-Z]{2}$');
ALTER TABLE directory.event ADD CHECK (state IS NULL OR state ~ '^[A-Z]{2}$');
ALTER TABLE directory.person ADD CHECK (state IS NULL OR state ~ '^[A-Z]{2}$');
ALTER TABLE directory.organization ADD CHECK (country IS NULL OR country NOT IN ('USA', 'US', 'U.S.', 'UK', 'United States of America'));
ALTER TABLE directory.event ADD CHECK (country IS NULL OR country NOT IN ('USA', 'US', 'U.S.', 'UK', 'United States of America'));
ALTER TABLE directory.person ADD CHECK (country IS NULL OR country NOT IN ('USA', 'US', 'U.S.', 'UK', 'United States of America'));

-- Indexes for the Directory's lists, filters and the duplicate check.
CREATE INDEX record_type_status_idx ON directory.record (record_type, status) WHERE deleted_at IS NULL;
CREATE INDEX record_owner_idx ON directory.record (owner_user_id);
CREATE INDEX record_name_idx ON directory.record (lower(name));
CREATE INDEX organization_domain_idx ON directory.organization (website_domain);
CREATE INDEX organization_category_idx ON directory.organization (category, category_type);
CREATE INDEX organization_place_idx ON directory.organization (state, city);
CREATE INDEX organization_sector_idx ON directory.organization (primary_sector);
CREATE INDEX organization_other_sectors_idx ON directory.organization USING gin (other_sectors);
CREATE INDEX organization_topics_idx ON directory.organization USING gin (topics);
CREATE INDEX event_dates_idx ON directory.event (start_date);
CREATE INDEX event_place_idx ON directory.event (state, city);
CREATE INDEX event_sectors_idx ON directory.event USING gin (sectors);
CREATE INDEX event_topics_idx ON directory.event USING gin (topics);
CREATE INDEX person_place_idx ON directory.person (state, city);
CREATE INDEX person_sectors_idx ON directory.person USING gin (sectors);
CREATE INDEX person_topics_idx ON directory.person USING gin (topics);
CREATE INDEX person_organization_idx ON directory.person (lower(organization));

COMMIT;
