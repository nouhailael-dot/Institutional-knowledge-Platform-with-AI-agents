"""One set of record outcomes for New Request, the update agent and Complete and Update.

Agent optimization section 14 (14 Dec 2026): each agent kept its own words for what
happened to a record. These are the shared labels, carried in run reports and
metadata only (no database column). Each agent's own labels keep their meaning;
this only says which shared outcome each one is.
"""

from __future__ import annotations

from collections.abc import Iterable

RECORD_OUTCOMES = {
    "created": "A new record was proposed for the directory (it waits for GHUS review).",
    "updated": "New or newer facts were found for an existing record.",
    "confirmed": "The pages confirm what the record holds; nothing new.",
    "sent_to_review": "Something needs a person: a conflict, a disagreement, a doubt.",
    "held_identity": "The pages were not confirmed to be about this exact record; "
                     "nothing is written.",
    "not_eligible": "The pages show something GHUS does not keep as this kind of record.",
    "nothing_found": "The pages were read and state nothing for the boxes asked.",
    "site_blocked": "No page could be read.",
    "budget_reached": "The spending limit stopped the work before it was done.",
    "failed": "An error stopped the work; nothing is written.",
    "not_reached": "Not started: the run's limit was reached before this record.",
}

# The update agent's field groups (actor_updates.GROUPS) -> what they mean for the record.
_REVIEW_GROUPS = frozenset({"conflicts"})
_UPDATE_GROUPS = frozenset({"new", "changed", "additional"})
_CONFIRM_GROUPS = frozenset({"confirmed"})


def update_outcome(groups: Iterable[str], *, pages_read: int, held: str | None = None,
                   error: str | None = None) -> str:
    """The shared outcome of one update or Complete and Update read.

    ``groups`` are the field groups of its findings; ``held`` is why the record
    was held (``identity`` or ``eligibility``), if it was."""
    if error:
        text = error.casefold()
        return "budget_reached" if "budget" in text or "spending" in text else "failed"
    if not pages_read:
        return "site_blocked"
    if held:
        return "not_eligible" if held == "eligibility" else "held_identity"
    seen = set(groups)
    if seen & _REVIEW_GROUPS:
        return "sent_to_review"
    if seen & _UPDATE_GROUPS:
        return "updated"
    if seen & _CONFIRM_GROUPS:
        return "confirmed"
    return "nothing_found"


# New Request: the candidate's route (phase 2) -> the shared outcome.
DISCOVERY_ROUTES = {
    "create": "created", "accepted": "created", "review": "sent_to_review",
    "absorb": "updated", "duplicate": "sent_to_review", "rejected": "not_eligible",
    "failed": "failed", "budget_reached": "budget_reached",
}


def discovery_outcome(route: str) -> str:
    return DISCOVERY_ROUTES.get(str(route or ""), "sent_to_review")
