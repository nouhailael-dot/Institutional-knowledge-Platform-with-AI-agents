"""What an entity IS, and whether COMPASS keeps it - one list for every agent.

Complete and Update decided this first (8 Dec 2026, GHUS V3): the model says what
kind of entity the pages show, and the code decides whether the directory keeps
it. New Request and the update agent use the same list and the same rule
(14 Dec 2026), so the three agents cannot disagree about what an organisation is.
"""

from __future__ import annotations

# What the pages show the subject is. The model chooses one; ``uncertain`` is an
# answer when the evidence does not settle it.
ENTITY_KINDS = (
    "organization", "unit", "facility", "program", "event", "person", "group",
    "place", "other",
)
ENTITY_KIND_MEANINGS = (
    "organization (a standalone organisation, or a named partnership, consortium, alliance or "
    "network that acts under its own name), unit (a department, school, centre, "
    "institute, lab, research group or programme office inside a larger organisation, run as "
    "its own unit), facility (a site, station, testbed or plant run by an organisation), program "
    "(a programme, initiative, project or fund that is not an organisation), event (a "
    "conference, summit, workshop, call or programme intake bounded in time), person (a "
    "named human being), group (a list, a sector, or several organisations with "
    "no common name or programme of their own), place, or other"
)
# An entity of these kinds is a record of the directory (Architecture V2): an
# organisation, a unit of one, or a facility.
ELIGIBLE_KINDS = frozenset({"organization", "unit", "facility"})
# What an entity IS (its kind) is not whether COMPASS keeps it (its eligibility). A
# programme is kept when GHUS records it as a category type that is itself a
# programme - a university accelerator or extension programme, an incubator, an
# accelerator, a venture studio, a government fund.
PROGRAM_TYPES = frozenset({
    ("university_academic", "accelerator_incubator"),
    ("university_academic", "extension_outreach_program"),
    ("university_academic", "professional_executive_education"),
    ("innovation_platform", "accelerator"), ("innovation_platform", "incubator"),
    ("innovation_platform", "venture_studio"), ("investor", "public_investment_fund")})


def compass_eligibility(kind: str, categories) -> tuple[bool, str]:
    """Whether COMPASS keeps an entity of this kind, given its (category, type) pairs -
    the recorded one, and the one proposed instead. Decided by code, not the model."""
    if kind in ELIGIBLE_KINDS:
        return True, f"a {kind}: kept as an organization"
    if kind == "program" and any(pair in PROGRAM_TYPES for pair in categories):
        return True, "a programme of a category type GHUS keeps as an organization"
    return False, (f"the pages show a {kind}, which GHUS does not keep as an organization"
                   + (" of this category and type" if kind == "program" else ""))
