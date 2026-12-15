"""Stage 4 — Deduplicate and merge entities.

Multiple search tasks often find the same entity. This module groups
duplicates and merges each group into a single record keeping the most
complete fields.

Whether two cards are one record is decided by the one duplicate rule
(``src.same_record``, 8 Dec 2026), the rule Monitor and Update, the Data Feed
and the final check before storing all use. The same record is merged; maybe
the same is never merged: both cards stay, marked ``_possible_duplicates`` for
a person to decide. That holds for organizations, events and people alike.

Two editions of one event are one card, never mixed field by field: the card
keeps one edition - the nearest upcoming one, otherwise the latest - and the
other's date becomes its previous edition. The date status is recomputed from
the dates, never merged (27 Oct 2026).

Sectors never decide identity: a merged card keeps every sector either card
named, its own first (8 Dec 2026).

Pure Python — no LLM calls, no cost.
"""

import re
from urllib.parse import urlsplit

from rapidfuzz import utils

from src import same_record
from src.map_agent.actor_profile import NOT_CLASSIFIED, unique_details, unique_relationships
from src.map_agent.event_dates import PAST, date_status, event_span, same_edition

MERGE, FLAG = "merge", "flag"


def _article_key(url: str) -> str:
    """The same article under one address: the page, or one long article slug on
    any subdomain of the same site (yahoo.com, news.yahoo.com, autos.yahoo.com)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url
    host = (parts.hostname or "").removeprefix("www.")
    site = ".".join(host.split(".")[-2:])
    slug = parts.path.rstrip("/").rsplit("/", 1)[-1]
    return f"{site}|{slug}" if len(slug) >= 20 else f"{host}{parts.path.rstrip('/')}"


def unique_sources(sources: list) -> list:
    """One source line per article (29 Nov 2026): FIPR listed its own page twice and
    Mosaic one article three times. What each copy supported is kept, joined."""
    out, seen = [], {}
    for source in sources or []:
        if not isinstance(source, dict) or not source.get("url"):
            continue
        key = _article_key(source["url"])
        if key not in seen:
            seen[key] = dict(source)
            out.append(seen[key])
            continue
        kept, more = seen[key], str(source.get("supports") or "").strip()
        if more and more.casefold() not in str(kept.get("supports") or "").casefold():
            kept["supports"] = "; ".join(x for x in (kept.get("supports"), more) if x)
        if source.get("evidence_type") == "page":   # a page read beats a snippet
            kept["evidence_type"] = "page"
    return out


def _norm(text) -> str:
    return utils.default_process(str(text or ""))


def _split(value) -> list[str]:
    return [p.strip() for p in str(value or "").split(";") if p.strip()]


_KIND = {"actor": "actor", "event": "event", "person": "person"}


def _match(a: dict, b: dict):
    """MERGE, FLAG or None for two cards, by the one duplicate rule. Two editions
    of one event are one card (its editions are kept apart by _merge_event)."""
    kind = a.get("_entity_type")
    if kind != b.get("_entity_type") or kind not in _KIND:
        return None
    outcome = same_record.compare(_KIND[kind], a, b).outcome
    if outcome == same_record.SAME or (kind == "event" and outcome == same_record.OTHER_EDITION):
        return MERGE
    return FLAG if outcome == same_record.POSSIBLE else None


def _core(name) -> str:
    # A leading "The" does not make another organization (29 Nov 2026).
    return re.sub(r"^the\s+", "", _norm(re.sub(r"\([^)]*\)", " ", str(name or ""))))


def _unit_name(name) -> tuple[str, str]:
    """(the unit's own name, what names its parent) for names written "Unit, Parent",
    "Unit - Parent" or "PARENT/ACRONYM Unit" (14 Dec 2026): "Everglades Research and
    Education Center, University of Florida" and "UF/IFAS Everglades Research and
    Education Center" are one center written two ways."""
    text = re.sub(r"\([^)]*\)", " ", str(name or ""))
    unit, parent = text, ""
    for sep in (",", " - ", " – ", " — "):
        if sep in unit:
            unit, parent = unit.split(sep, 1)
            break
    lead = re.match(r"^\s*((?:[A-Z][A-Z&]{1,7}(?:/[A-Z][A-Z&]{1,7})*\s+)+)", unit)
    if lead and len(unit[lead.end():].split()) >= 2:
        parent = (parent + " " + lead.group(1)).strip()
        unit = unit[lead.end():]
    return _core(unit), _norm(parent)


def _same_unit_written_twice(a, b) -> bool:
    """The same unit's name with its parent written differently, or only once. Two
    different parents written out ("..., University of Arizona" and "..., Oregon State
    University") are two places."""
    (unit_a, parent_a), (unit_b, parent_b) = _unit_name(a), _unit_name(b)
    if not unit_a or unit_a != unit_b or len(unit_a.split()) < 3 or (not parent_a and not parent_b):
        return False
    both_spelled = len(parent_a) > 8 and len(parent_b) > 8 and " " in parent_a and " " in parent_b
    return not (both_spelled and parent_a != parent_b)


def _actor_match(a: dict, b: dict):
    """MERGE, FLAG or None for two organization records."""
    verdict = _match({**a, "_entity_type": "actor"}, {**b, "_entity_type": "actor"})
    # One unit with its parent written two ways, or only once (14 Dec 2026): shown on both
    # cards as a possible duplicate, never merged.
    if verdict is None and _same_unit_written_twice(a.get("name"), b.get("name")):
        return FLAG
    return verdict


def _event_match(a: dict, b: dict):
    """MERGE, FLAG or None for two event records."""
    return _match({**a, "_entity_type": "event"}, {**b, "_entity_type": "event"})


def _is_duplicate(a: dict, b: dict) -> bool:
    return _match(a, b) == MERGE


def _sectors(value) -> list[str]:
    return [p.strip() for p in re.split(r"[;,]", str(value or ""))
            if p.strip() and p.strip().casefold() not in ("not found", "n/a")]


def _primary_sectors(card: dict) -> list[str]:
    """A card's primary sectors: its first sector, or each merged copy's."""
    return card.get("_primary_sectors") or _sectors(card.get("sector"))[:1]


def _merge_sectors(merged: dict, existing: dict, new: dict) -> None:
    """The same record found under another sector gains that sector; its own
    sector stays first, and each copy's primary sector stays primary
    (``_primary_sectors``; GHUS, 8 Dec 2026: "it will have both become primary")."""
    every, _ = same_record.add_sectors(_sectors(existing.get("sector")), _sectors(new.get("sector")))
    if every:
        merged["sector"] = "; ".join(every)
    primaries, _ = same_record.add_sectors(_primary_sectors(existing), _primary_sectors(new))
    if len(primaries) > 1:
        merged["_primary_sectors"] = primaries
    else:
        merged.pop("_primary_sectors", None)


def _merge_pair(existing: dict, new: dict) -> dict:
    """Merge two entity dicts, preferring non-empty values.

    If both have a value for a field, keep the longer one (more detail).
    """
    merged = dict(existing)
    for k, v in new.items():
        if not v or k in ("category_type", "other_names"):
            continue
        old = merged.get(k)
        if not old:
            merged[k] = v
        elif k in ("sources", "people", "rankings", "actor_relationships", "category_details") and isinstance(old, list) and isinstance(v, list):
            # Preserve evidence and people found by every search task. A later
            # normalization pass de-duplicates people and records affiliations.
            merged[k] = (unique_sources(old + v) if k == "sources" else
                         unique_relationships(old + v) if k == "actor_relationships" else
                         unique_details(old + v, merged.get("actor_type")) if k == "category_details" else
                         old + v)
        elif isinstance(v, str) and isinstance(old, str) and len(v) > len(old):
            merged[k] = v
    # A category type only means something next to the category it was chosen
    # with, so it follows whichever record's category was kept.
    if merged.get("actor_type") != existing.get("actor_type"):
        if new.get("category_type"):
            merged["category_type"] = new["category_type"]
        else:
            merged.pop("category_type", None)
    elif new.get("actor_type") == existing.get("actor_type") \
            and existing.get("category_type") in (None, "", NOT_CLASSIFIED) \
            and new.get("category_type") not in (None, "", NOT_CLASSIFIED):
        merged["category_type"] = new["category_type"]
    if existing.get("_entity_type") == "actor":
        # Every name either record went by stays findable as an alternate name.
        names = _split(existing.get("other_names")) + _split(new.get("other_names")) \
            + [n for n in (existing.get("name"), new.get("name")) if n]
        seen, alternates = {_norm(merged.get("name"))}, []
        for n in names:
            if _norm(n) and _norm(n) not in seen:
                seen.add(_norm(n))
                alternates.append(n)
        if alternates:
            merged["other_names"] = "; ".join(alternates)
    elif new.get("other_names") and not existing.get("other_names"):
        merged["other_names"] = new["other_names"]
    _merge_sectors(merged, existing, new)
    return merged


# Fields that describe one edition. They travel together: a card never shows the
# date of one edition with the city of another.
EDITION_FIELDS = ("next_date", "end_date", "date_status", "location", "event_format")


def _edition_order(event: dict):
    """Sort key: the nearest upcoming edition first, then the latest past one,
    then one with no readable date."""
    span = event_span(event.get("next_date"), event.get("end_date"))
    status = date_status(event.get("next_date"), event.get("end_date"))
    if span is None:
        return (2, 0)
    if status == PAST:
        return (1, -span[1].toordinal())
    return (0, span[0].toordinal())


def _latest_earlier(dates, before):
    """The latest of `dates` that ends before the edition starting `before`."""
    best = None
    for value in dates:
        span = event_span(value)
        if span and span[1] < before and (best is None or span[1] > event_span(best)[1]):
            best = value
    return best


def _merge_editions(existing: dict, new: dict) -> dict:
    """Two editions of the same event: keep the better one whole, take only
    edition-independent details from the other, and note the earlier date."""
    kept, other = sorted((existing, new), key=_edition_order)
    merged = dict(kept)
    for k, v in other.items():
        if not v or k in EDITION_FIELDS or k in ("name", "previous_edition"):
            continue
        if k == "sources" and isinstance(merged.get(k), list) and isinstance(v, list):
            merged[k] = merged[k] + v
        elif not merged.get(k):
            merged[k] = v
    start = event_span(kept.get("next_date"), kept.get("end_date"))
    if start:
        previous = _latest_earlier([other.get("next_date"), other.get("previous_edition"),
                                    kept.get("previous_edition")], start[0])
        if previous:
            merged["previous_edition"] = previous
    merged["date_status"] = date_status(merged.get("next_date"), merged.get("end_date"))
    _merge_sectors(merged, kept, other)
    return merged


def _merge_event(existing: dict, new: dict) -> dict:
    if not same_edition(existing, new):
        return _merge_editions(existing, new)
    # The same edition. Its dates travel together, from whichever record gives
    # the more precise start (a whole day over a month), the first on a tie.
    merged = _merge_pair({k: v for k, v in existing.items() if k not in ("next_date", "end_date")},
                         {k: v for k, v in new.items() if k not in ("next_date", "end_date", "date_status")})
    precise = lambda e: (event_span(e.get("next_date")) or (None, None, False))[2]
    dated = new if (precise(new) and not precise(existing)) or not existing.get("next_date") else existing
    for k in ("next_date", "end_date"):
        if dated.get(k):
            merged[k] = dated[k]
        else:
            merged.pop(k, None)
    merged["date_status"] = date_status(merged.get("next_date"), merged.get("end_date"))
    return merged


def _label(card: dict) -> str:
    return card.get("full_name") or card.get("name") or ""


def mark_possible_duplicates(groups: list[dict]) -> None:
    """Cards that may be one record, by the one rule: each names the other."""
    for g in groups:
        g.pop("_possible_duplicates", None)
    for kind in _KIND:
        records = [g for g in groups if g.get("_entity_type") == kind]
        for left, right, verdict in same_record.pairs(kind, records):
            if verdict.outcome == same_record.POSSIBLE:
                a, b = records[left], records[right]
                a.setdefault("_possible_duplicates", []).append(_label(b))
                b.setdefault("_possible_duplicates", []).append(_label(a))
    # One unit with its parent written two ways, or only once (14 Dec 2026): flagged too.
    actors = [g for g in groups if g.get("_entity_type") == "actor"]
    for i, a in enumerate(actors):
        for b in actors[i + 1:]:
            if _label(b) not in a.get("_possible_duplicates", []) and \
                    _same_unit_written_twice(a.get("name"), b.get("name")):
                a.setdefault("_possible_duplicates", []).append(_label(b))
                b.setdefault("_possible_duplicates", []).append(_label(a))


def deduplicate(entities: list[dict]) -> list[dict]:
    """Group duplicates, merge each group into one record, and mark the
    organizations that look alike but were not merged."""
    groups: list[dict] = []

    for entity in entities:
        matched = False
        for i, group in enumerate(groups):
            if _is_duplicate(group, entity):
                merge = _merge_event if entity.get("_entity_type") == "event" else _merge_pair
                # Every search that found it, so a follow-up can say "also found".
                seen = sorted(set((group.get("_seen_in") or []) + (entity.get("_seen_in") or [])))
                groups[i] = merge(group, entity)
                if seen:
                    groups[i]["_seen_in"] = seen
                matched = True
                break
        if not matched:
            groups.append(dict(entity))

    mark_possible_duplicates(groups)
    return groups
