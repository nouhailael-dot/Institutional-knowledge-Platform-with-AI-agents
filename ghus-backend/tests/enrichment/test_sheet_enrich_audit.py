"""Regression cases from the quality audit of batches 1-5 (28 Dec 2026).

Each case is a record the audit named, with the value that had been written and what its
page says. No network, no Claude: the checker's answers are given, and the tests show what
the code does with them. ``row`` is the record's db_row in the batches workbook.
"""

from __future__ import annotations

import openpyxl
import pytest

from agents.enrichment.sheet_enrich import claude_calls as cc
from agents.enrichment.sheet_enrich.catalog import (
    CHECK_SCHEMA,
    ESSENTIAL,
    FOLLOW_UP,
    FUNDING_ROLES,
    OPUS_CHECKED,
    STRATEGIC,
    Catalog,
)
from agents.enrichment.sheet_enrich.pages import Page
from agents.enrichment.sheet_enrich.pipeline import (
    OrgState,
    Pipeline,
    Settings,
    Store,
    decide,
    moved,
    sheet_inventory,
)
from agents.enrichment.sheet_enrich.reconcile import (
    DECIDE,
    ELIGIBLE,
    FIX,
    INFO,
    NOT_ELIGIBLE,
    Inventory,
    Record,
    admission,
    funding_wording,
    name_key,
    page_key,
    reconcile,
    verification,
)
from agents.enrichment.sheet_enrich.workbook import read_orgs, write_output


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return Catalog.load()  # the approved definitions and categories


def _state(name: str = "Acme", row: int = 2, **values) -> OrgState:
    values = {"name": name, "website": "https://acme.example",
              "category": "University / Academic Institution", **values}
    return OrgState(key=f"k{row}", name=name, rows=[row], values=values,
                    website=values["website"], category=values["category"])


def _found(value: str, quote: str, verdict: str = "keep", funding: list | None = None,
           source: str = "read") -> dict:
    check = {"verdict": verdict, "corrected_value": "", "reason": "r"}
    if funding is not None:
        check["funding"] = funding
    return {"value": value, "source": source, "note": "", "check": check,
            "evidence": [{"url": "https://acme.example/news", "quote": quote,
                          "verified": True, "how": "quote found on the page"}]}


def _fact(role: str, status: str = "awarded", own: str = "not_stated",
          recipient: str = "somebody else") -> dict:
    return {"entry": "e", "recipient": recipient, "role": role, "own_amount": own,
            "status": status}


def _one(state: OrgState, catalog: Catalog, key: str, inventory=None):
    return next(d for d in decide(state, catalog, inventory) if d.key == key)


# --- funding: whose money, and in what state -----------------------------------------------
FUNDING = [
    # row, name, the value that was written, its quote, what the checker must now answer
    (86, "UCLA", "Grant: five-year National Science Foundation grants of $37.5 million",
     "Backed by five-year, $37.5 million grants from the National Science Foundation",
     _fact("shares_award", recipient="national efforts two UCLA professors co-lead")),
    (98, "Harvard SEAS", "Grant: $12 million from the U.S. National Science Foundation (NSF)",
     "Sustainable computing project awarded $12 million from NSF",
     _fact("shares_award", recipient="a multi-institution research initiative")),
    (119, "Cornell Tech", "Grant: Irwin and Joan Jacobs, $133 million gift",
     "the Jacobs Technion-Cornell Institute was founded based on a $133 million gift",
     _fact("beneficiary", recipient="the Jacobs Technion-Cornell Institute")),
    (125, "UW+Amazon Science Hub", "Gift: Amazon, $150,000 to each of six faculty projects",
     "six projects were selected and will each receive $150,000 in one-year gift funding",
     _fact("administrator", recipient="UW faculty")),
    (159, "Great Lakes Commission", "Budget: $20 million in federal funding",
     "authorizes $20 million in federal funding for Great Lakes Commission",
     _fact("recipient", status="authorized")),
    (175, "Caltech Resnick Sustainability Institute", "Grant (pledge): $750 million",
     "pledged $750 million to support environmental sustainability research at Caltech",
     _fact("beneficiary", status="pledged", recipient="Caltech")),
    (185, "National Laboratory of the Rockies", "Award: ARPA-E, 18 new projects selected",
     "NLR Contributes to 18 Recent ARPA-E Awards", _fact("shares_award")),
    (232, "Penn State College of Earth & Mineral Sciences", "Award: DOE, $5 million",
     "Department of Energy awards Penn State mining program $5 million",
     _fact("beneficiary", recipient="Penn State's mining program")),
]


@pytest.mark.parametrize(("row", "name", "value", "quote", "fact"), FUNDING,
                         ids=[str(c[0]) for c in FUNDING])
def test_money_of_others_is_not_written_even_when_the_checker_keeps_it(catalog, row, name,
                                                                       value, quote, fact):
    state = _state(name, row)
    state.findings = {"funding_signal": _found(value, quote, funding=[fact]),
                      "funding_summary": _found("Its funding: " + value, quote)}
    d = {x.key: x for x in decide(state, catalog)}
    assert d["funding_signal"].status in ("review", "not_written")
    assert d["funding_summary"].status == "not_written"       # never without its signal


@pytest.mark.parametrize(("value", "why"), [
    # Harris County Flood Control (153): bonds the voters approved
    ("Debt: $2.5 billion in bonds approved by Harris County voters on August 25, 2018",
     "authorized"),
    # Saying "authorization" or "pledged" does not make it money received.
    ("Debt (authorization): $2.5 billion in bonds voters approved in 2018", "authorized"),
    ("Gift (pledged 2019): Stewart and Lynda Resnick, $750 million to Caltech", "pledge"),
    # UCLA (86): two professors help lead the funded national efforts
    ("Grant: NSF, $37.5 million, for national efforts UCLA scientists help lead", "activity"),
    # Software Engineering Institute (110), MIT CSAIL (93): sponsors, and no money stated
    (("Sponsorship: sponsored by the Department of War as a federally funded research and "
     "development center"), "sponsorship"),
    # Anthropic (75): the offering's total is not what the company received
    ("Equity round (initial public offering): 1,127,000,000 shares at $83.00", "offering"),
    # University of Arizona WRRC (146)
    ("Grant: USDA-NIFA, 5-year grant shared among four universities", "own share"),
    # USC (83)
    ("Funding: $3 million to a USC-led team for geothermal research", "own share"),
])
def test_the_wording_alone_sends_a_funding_value_to_review(catalog, value, why):
    assert any(why in w for w in funding_wording(value))
    state = _state()
    state.findings = {"funding_signal": _found(value, value[:60], funding=[
        _fact("recipient", own="stated")])}
    d = _one(state, catalog, "funding_signal")
    assert d.status == "review" and why in d.why


@pytest.mark.parametrize("value", [
    "Grant: U.S. Department of Energy, $1.5 million to study critical minerals (2021)",
    "Funding: $3 million to a USC-led team for geothermal research; USC's own share not stated",
    "Gift (announced September 30, 2026; payment not stated): Ken Griffin, $3 billion",
    "Research funding: sponsors gave $70 million in 2025",
    "Budget: approximately $3.5 billion a year (year not stated)",
])
def test_funding_that_says_whose_and_in_what_state_is_written(catalog, value):
    state = _state()
    state.findings = {"funding_signal": _found(value, value[:60], funding=[
        _fact("recipient", own="stated")])}
    assert _one(state, catalog, "funding_signal").status == "written"


@pytest.mark.parametrize(("fact", "why"), [
    (_fact("participant"), "only takes part"),                      # NLR (185), ISEN partners
    (_fact("beneficiary", recipient="the Jacobs Institute"), "received by the Jacobs Institute"),
    (_fact("recipient", status="pledged", own="stated"), "a pledge"),
    (_fact("recipient", status="authorized", own="stated"), "authorized only"),
])
def test_money_that_was_not_received_is_never_funding(catalog, fact, why):
    state = _state()
    state.findings = {"funding_signal": _found("Grant: DOE, $5 million", "$5 million",
                                               funding=[fact])}
    d = _one(state, catalog, "funding_signal")
    assert d.status == "not_written" and why in d.why


def test_money_an_operator_received_for_the_facility_counts(catalog):
    fact = _fact("beneficiary", own="stated", recipient="the operator")
    state = _state()
    state.findings = {"funding_signal": _found("Grant: DOE, $5 million for the test bed",
                                               "$5 million", funding=[fact])}
    assert _one(state, catalog, "funding_signal").status == "written"


def test_unverified_historical_funding_is_kept_and_says_so(catalog):
    # Texas Cattle Feeders (44), Danforth (58), Boston Dynamics (102): no source was found.
    def found(signal, summary):
        record = Record(44, "TCFA", {"funding_signal": signal, "funding_summary": summary})
        return [(i.level, i.detail) for i in reconcile(Inventory([record]), catalog)
                if i.check == "funding"]

    debt = "Unverified (from the original sheet): Debt: SBA loan, $150,000-350,000"
    assert [lv for lv, _ in found(debt, "Unverified: an SBA loan of $150,000-350,000")] == [INFO]
    assert FIX in [lv for lv, _ in found(debt, "It received a loan of $150,000-350,000")]


def test_the_checker_must_say_who_received_the_money(catalog):
    assert "funding" in CHECK_SCHEMA["required"]
    fields = CHECK_SCHEMA["properties"]["funding"]["items"]["required"]
    assert set(fields) == {"entry", "recipient", "role", "own_amount", "status"}
    assert "participant" in FUNDING_ROLES and "participant when it only takes" in cc.CHECK_RULES
    for rule in ("who gave the money, who received it", "approved by voters is not received",
                 "the nearest unit it belongs to", "Not a planned, online or partner site"):
        assert rule in cc.CHECK_RULES
    for rule in ("Funding needs its recipient", "own share not stated",
                 "does not make that organization its parent"):
        assert rule in cc.RULES
    assert "main_funders" in OPUS_CHECKED


# --- relationships --------------------------------------------------------------------------
PENN = [
    Record(231, "Penn State University", {"name": "Penn State University"}),
    Record(232, "Penn State College of Earth & Mineral Sciences",
           {"parent_organization": "Penn State University"}),
    Record(233, "Penn State Energy Institute",
           {"parent_organization": "Penn State University"}),
]


def test_an_existing_parent_is_found_however_it_is_written():
    inv = Inventory([*PENN, Record(2, "University of California, Davis (UC Davis)",
                                   {"other_names": "UC Davis"}),
                     Record(3, "College of Agricultural & Environmental Sciences (CAES)",
                            {"website": "https://caes.ucdavis.edu/"})])
    # Row 233: "the college has no record of its own" was wrong, row 232 is that college.
    assert inv.find("College of Earth and Mineral Sciences, Penn State").ref == 232
    assert inv.find("University of California, Davis").ref == 2
    assert inv.find("UC Davis").ref == 2
    # Row 8: the college is row 3; a college of that name elsewhere is not.
    assert inv.find("College of Agricultural and Environmental Sciences, UC Davis").ref == 3
    assert inv.find("College of Agricultural and Environmental Sciences, Purdue") is None


def test_an_organization_mapped_twice_still_answers_for_its_name():
    twice = Inventory([*PENN, Record(448, "Penn State University", {})])
    assert twice.find("Penn State University").ref == 231
    # Two different departments of one name are not guessed between.
    two = Inventory([Record(1, "Department of Chemistry", {"parent_organization": "UC Davis"}),
                     Record(2, "Department of Chemistry", {"parent_organization": "UCLA"})])
    assert two.find("Department of Chemistry") is None


def test_part_of_a_name_in_brackets_is_not_a_short_name():
    assert name_key("Massachusetts Institute of Technology (MIT)") == name_key(
        "Massachusetts Institute of Technology")
    assert name_key("Rio Tinto (U.S. operations)") != name_key("Rio Tinto")
    assert name_key("Dow Texas Operations (Freeport)") != name_key("Dow Texas Operations")
    inv = Inventory([Record(213, "Rio Tinto (U.S. operations)", {})])
    assert inv.find("Rio Tinto") is None                       # the company, not its U.S. part


def test_the_nearest_parent_is_proposed_when_it_has_its_own_record(catalog):
    state = _state("Penn State Energy Institute", 233,
                   parent_organization="Penn State University")
    state.findings = {"parent_organization": _found(
        "College of Earth and Mineral Sciences, Penn State",
        "The Institute is located within the College of Earth and Mineral Sciences")}
    d = _one(state, catalog, "parent_organization", Inventory(PENN))
    assert d.status == "proposed" and "nearest parent" in d.why and "232" in d.why
    assert d.value == "Penn State College of Earth & Mineral Sciences"  # the record's name


def test_an_organization_is_never_its_own_parent(catalog):
    state = _state("National Laboratory of the Rockies (NLR)", 185)
    state.findings = {"parent_organization": _found("National Laboratory of the Rockies",
                                                    "National Laboratory of the Rockies")}
    assert _one(state, catalog, "parent_organization").status == "not_written"


# --- what an entry is, and whether it may go in the Directory ---------------------------------
@pytest.mark.parametrize(("kind", "eligibility"), [
    ("organization", ELIGIBLE),
    ("commercial_site", ELIGIBLE),              # Morenci Mine (217), BASF Freeport (248)
    ("company_location", NOT_ELIGIBLE),         # an address of a company, nothing of its own
    ("regional_presence", NOT_ELIGIBLE),        # Google AI (Pittsburgh Presence) (115)
    ("group_of_units", NOT_ELIGIBLE),           # UC ANR Research & Extension Centers (5)
    ("program_or_initiative", NOT_ELIGIBLE),    # NYCEDC - AI in NYC (122)
    ("not_found", DECIDE),                      # Missouri Plant Science Consortium (62)
])
def test_the_screening_decides_whether_an_entry_may_have_a_record(kind, eligibility):
    assert kind in cc.SCREEN_KINDS
    found = admission(kind, "active", [], {"category": "c", "description": "d"})
    assert found.eligibility == eligibility
    assert bool(found.reasons) == (kind != "organization")


def test_a_site_needs_no_legal_entity_to_be_eligible_and_is_enriched():
    # Platform owner, 28 Dec 2026. Its type still needs the entity to be named (217, 249).
    assert "needs no legal entity" in cc.SCREEN_RULES
    assert "without a separate legal entity" in cc.SITES_ARE_NOT_SUBSIDIARIES
    state = _state("Morenci Mine", 217)
    for kind, excluded in (("commercial_site", False), ("company_location", True)):
        state.screen = {"kind": kind, "status": "active"}
        assert bool(state.excluded) == excluded
    assert "no separate legal entity" in admission("commercial_site", "active", [], {}).reasons[0]


def test_eligible_does_not_mean_complete_or_verified(catalog):
    values = {"name": "Shell Chemical Deer Park", "country": "United States",
              "primary_sector": "Specialty Chemicals", "other_locations": "Norco, LA"}
    issues = reconcile(Inventory([Record(247, values["name"], values)]), catalog)
    found = admission("commercial_site", "active", issues, values)
    assert found.eligibility == ELIGIBLE
    assert found.missing == ["category", "description", "website"]
    assert any("Multi-Location" in x for x in found.to_correct)     # a value, not who it is
    assert verification(0, 4) == "none of 4 values verified on a source"
    assert verification(3, 1) == "3 of 4 values verified on a source"
    assert verification(4, 0).startswith("all 4")


def test_an_acquired_company_keeps_its_record_and_waits_for_a_decision():
    # Genomatica (281): its address opens Again's site, which acquired it on 12 Aug 2026.
    assert "acquired" in cc.SCREEN_STATUS and "successor" in cc.SCREEN_SCHEMA["required"]
    state = _state("Genomatica", 281)
    state.screen = {"kind": "organization", "status": "acquired", "successor": "Again"}
    assert state.excluded == ""                                # still read, never dropped
    found = admission("organization", "acquired", [], {"category": "c", "description": "d"},
                      "Again")
    assert found.eligibility == DECIDE and found.reasons[0].startswith("acquired by Again")


def test_an_address_that_opens_another_site_starts_the_search_with_that_question(catalog,
                                                                                 tmp_path):
    page = Page("https://again.bio/", "Again - Advancing a new industrial era",
                "Again acquires. Bio-intelligence for the physical world. " * 5)
    assert "it now opens again.bio" in moved("https://www.genomatica.com", page)
    assert moved("https://again.bio", page) == ""

    class Fetch:
        def get(self, url):
            return page, ""

    sent = {}

    class Caller:
        def run(self, requests):
            sent.update(requests)
            return {k: cc.CallResult(text='{"website": "not_found", "status": "acquired", '
                                          '"kind": "organization", "successor": "Again", '
                                          '"note": "Acquired by Again."}') for k in requests}

    state = _state("Genomatica", 281, website="https://www.genomatica.com",
                   category="Company / Corporate Organization")
    pipe = Pipeline(catalog, Store(tmp_path), Fetch(), live_caller=Caller(),
                    settings=Settings(live=True), log=lambda m: None)
    pipe.identity([state])
    request = next(iter(sent.values()))
    text = request["messages"][0]["content"]
    assert "it now opens again.bio" in text and "acquired, merged, renamed or closed" in text
    assert request["tools"][0]["max_uses"] == 2                # the same two searches
    assert state.screen["status"] == "acquired" and state.screen["successor"] == "Again"
    assert state.name == "Genomatica"                          # never replaced by the buyer


def test_too_little_is_known_is_not_the_same_as_a_decision_to_take(catalog):
    values = {"name": "3M Research Laboratories"}
    issues = reconcile(Inventory([Record(270, values["name"], values)]), catalog)
    found = admission("organization", "active", issues, values)
    assert found.eligibility == ELIGIBLE and not found.reasons
    assert {"category", "description"} <= set(found.missing)


def test_a_plant_on_its_companys_page_is_the_plants_question(catalog):
    site = "https://corporate.exxonmobil.com"
    inv = Inventory([
        Record(167, "ExxonMobil", {"website": site}),
        Record(241, "ExxonMobil Baytown Complex", {"website": site,
                                                   "parent_organization": "ExxonMobil"})])
    assert [i.ref for i in reconcile(inv, catalog) if i.check == "website"] == [241]
    # Listed twice, once per mapping: said once, by the name check.
    twice = Inventory([Record(168, "Chevron", {"website": "https://www.chevron.com"}),
                       Record(491, "Chevron", {"website": "https://www.chevron.com/"})])
    assert {i.check for i in reconcile(twice, catalog)} == {"name", "category"}


# --- category, type and place ----------------------------------------------------------------
def test_a_production_site_is_not_typed_as_a_subsidiary(catalog):
    state = _state("Morenci Mine", 217, category="Company / Corporate Organization",
                   operated_by="Freeport-McMoRan")
    state.screen = {"kind": "commercial_site", "status": "active"}
    state.findings = {"category_type": _found("Subsidiary / Business Unit", "Morenci mine",
                                              verdict="reject")}
    assert _one(state, catalog, "category_type").status == "not_written"
    issues = reconcile(Inventory([Record(217, "Morenci Mine", {
        **state.values, "category_type": "Subsidiary / Business Unit"})]), catalog,
        {217: "commercial_site"})
    assert any("production site is typed as a business unit" in i.detail for i in issues)
    # Formosa Plastics Point Comfort (249): its legal entity is named.
    named = Record(249, "Formosa Plastics Point Comfort", {
        "category": "Company / Corporate Organization",
        "category_type": "Subsidiary / Business Unit",
        "classification_note": "Its legal entity is Formosa Plastics Corporation, Texas."})
    assert not [i for i in reconcile(Inventory([named]), catalog, {249: "commercial_site"})
                if i.check == "category"]
    assert "never an Applied Research Facility" in cc.SITES_ARE_NOT_SUBSIDIARIES


def test_the_approved_company_label_is_written_and_both_are_read(catalog):
    new = catalog.category_by_label("Company / Corporate Organization")
    assert new is not None and new is catalog.category_by_label("Company / Corporate Actor")
    assert new.label == "Company / Corporate Organization"
    assert "products_segments" in catalog.read_keys(new.code)


def test_only_its_own_existing_sites_are_written(catalog):
    state = _state("Carnegie Mellon University", 105)
    state.findings = {"other_locations": _found(
        "CMU Miami (Miami, FL): a new campus planned in Wynwood; Qatar: campus; World Campus "
        "(online)", "campuses in Pittsburgh, Miami, Silicon Valley, Qatar and Africa")}
    assert _one(state, catalog, "other_locations").value == "Qatar: campus"


def test_multi_location_agrees_with_the_locations_listed(catalog):
    inv = Inventory([
        Record(245, "Channelview Complex", {"is_multi_location": "Yes"}),
        Record(216, "ASARCO", {"other_locations": "Ray Mine (Kearny, Arizona)"}),
        Record(72, "Google DeepMind", {"country": "United Kingdom", "city": "London",
                                       "region": "Not Applicable (Non-US)"})])
    found = {i.ref: i for i in reconcile(inv, catalog) if i.check == "place"}
    assert found[245].level == FIX and found[216].level == FIX
    assert 72 not in found                      # the approved region outside the United States


def test_sustainability_is_never_assigned_as_a_sector(catalog):
    state = _state()
    state.findings = {"primary_sector": _found("Sustainability", "sustainability research"),
                      "other_sectors": _found("Sustainability; Energy", "energy research")}
    d = {x.key: x for x in decide(state, catalog)}
    assert d["primary_sector"].status == "not_written"
    assert d["other_sectors"].value == "Energy"


# --- the whole inventory, and where each value comes from ---------------------------------------
def test_the_whole_inventory_is_checked_together(catalog):
    inv = Inventory([
        *PENN,
        Record(8, "Plant Sciences", {"parent_organization": "Penn State university, The"}),
        Record(9, "Penn State University", {}),
        Record(10, "Alone", {"parent_organization": "Nowhere Institute"}),
        Record(11, "Loop A", {"parent_organization": "Loop B"}),
        Record(12, "Loop B", {"parent_organization": "Loop A"}),
        Record(13, "Money", {"funding_signal": "Grant: $5 million",
                             "funding_summary": "It received $7 million."})])
    by = {(i.ref, i.check): i for i in reconcile(inv, catalog)}
    assert "same name as Penn State University" in by[(9, "name")].detail   # never merged
    assert by[(10, "parent")].level == INFO
    assert "each other's parent" in by[(11, "parent")].detail
    assert "an amount the signal does not" in by[(13, "funding")].detail


def test_the_same_page_is_one_source(catalog):
    assert page_key("https://www.wrrc.arizona.edu/") == page_key("http://wrrc.arizona.edu")
    assert page_key("https://a.example/?p=1") != page_key("https://a.example/?p=2")
    assert page_key("https://www.ucla.edu:443/research") == page_key("https://ucla.edu/research/")
    state = _state(source_urls="https://www.acme.example/news/")
    state.findings = {"city": _found("Tucson", "in Tucson, Arizona")}
    assert not [d for d in decide(state, catalog) if d.key == "source_urls"]


def test_the_technical_fields_are_searched_right_after_the_essential_ones(catalog, tmp_path):
    pipe = Pipeline(catalog, Store(tmp_path), None)
    keys = pipe.follow_up_keys(_state())
    assert set(STRATEGIC) <= set(FOLLOW_UP)
    last_essential = max(keys.index(k) for k in keys if k in ESSENTIAL)
    assert keys[last_essential + 1:last_essential + 4] == list(STRATEGIC)
    request = cc.follow_up_request(catalog, "Acme", "", {}, keys)
    assert request["tools"][0]["max_uses"] == 2                # no more searches than before


def test_the_output_says_where_each_value_comes_from_and_what_may_be_added(catalog, tmp_path):
    src, out = tmp_path / "in.xlsx", tmp_path / "out.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Organizations"
    ws.append(["name", "website", "category", "city", "state", "country", "region",
               "description", "topics", "parent_organization"])
    ws.append(["Acme Lab", "https://acme.example", "University / Academic Institution",
               "Tucson", None, None, None, None, None, "Acme University"])
    ws.append(["Google AI (Pittsburgh Presence)", None, None, None, None, None, None, None,
               None, None])
    wb.save(src)
    states = read_orgs(src)
    states[0].read_on = "2026-12-28"
    states[0].findings = {"description": _found("Acme Lab studies pumps.", "studies pumps"),
                          "topics": {**_found("pumps", "studies pumps"), "check": None}}
    states[1].screen = {"kind": "regional_presence", "status": "active"}
    results = [(s, decide(s, catalog, sheet_inventory(states))) for s in states]
    issues = reconcile(sheet_inventory(states, results), catalog)
    write_output(src, out, "Organizations", catalog, results, issues)
    book = openpyxl.load_workbook(out)
    rows = {r[2]: r for r in book["AI provenance"].iter_rows(min_row=2, values_only=True)
            if r[1] == "Acme Lab"}
    assert rows["city"][4] == "sheet value, not verified by this run"
    assert rows["description"][4] == "found by the agent" and "keep" in rows["description"][8]
    assert rows["description"][7] == "2026-12-28"
    assert "not sent to Opus" in rows["topics"][8]             # said, no longer left blank
    may = {r[1]: r[2:6] for r in book["AI admission"].iter_rows(min_row=2, values_only=True)}
    assert may["Google AI (Pittsburgh Presence)"][0] == NOT_ELIGIBLE
    # Eligible, while the values the sheet already had are not called verified.
    assert may["Acme Lab"][0] == ELIGIBLE
    assert may["Acme Lab"][2] == "2 of 6 values verified on a source"
    assert may["Acme Lab"][3] == "country; primary_sector"
    assert any("Acme University has no record" in r[3]
               for r in book["AI reconciliation"].iter_rows(min_row=2, values_only=True))
