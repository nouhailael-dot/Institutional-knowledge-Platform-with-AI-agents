"""Routing bridge between staged agent records and canonical entities.

Every identity decision here applies the one duplicate rule
(``agents.common.same_record``, 8 Dec 2026), the same rule Explore and Map,
Monitor and Update and the Data Feed use. The frozen name model stays the last
layer for organizations: it can send a record to Review, never merge it.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path

from sqlalchemy import text

from agents.common import same_record
from agents.common.same_record import acronym_of, is_acronym_pair  # noqa: F401 - re-exported

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Thresholds:
    high: float
    low: float


@dataclass(frozen=True)
class RouteDecision:
    zone: str
    score: float
    target_entity_id: str | None = None
    candidate_ids: list[str] = field(default_factory=list)
    metadata: dict[str, object] = field(default_factory=dict)


def load_actor_thresholds(project_root: Path | None = None) -> Thresholds:
    """Load deployed ER thresholds from the existing production config."""
    root = project_root or Path(__file__).resolve().parents[2]
    cfg = json.loads((root / "config" / "er_production.json").read_text(encoding="utf-8"))
    return Thresholds(high=float(cfg["high_threshold"]), low=float(cfg["low_threshold"]))


def load_actor_resolver_class():
    """Return the existing actor resolver class without reimplementing actor ER."""
    from src.ML.entity_resolution.resolve_or_create import EntityResolver

    return EntityResolver


def zone_for_score(score: float, thresholds: Thresholds) -> str:
    if score >= thresholds.high:
        return "absorb"
    if score >= thresholds.low:
        return "review"
    return "create"


def route_actor(
    record: dict[str, object],
    resolver,
    mapped_candidates: Iterable[dict[str, object]] | None = None,
) -> RouteDecision:
    """Apply the one duplicate rule, mapped-first (``agents.common.same_record``).

    One record in the Directory that is the same (same front page, same name or
    other name, the same words reordered): this record is appended to it. Several,
    or one that may be the same: a person decides. The frozen name model is the
    last layer: it finds close candidates but can never authorize a merge.
    """
    name = str(record.get("name") or "").strip()
    if not name:
        raise ValueError("actor record has no name")

    mapped_candidates = list(mapped_candidates or [])
    # The one duplicate rule (agents.common.same_record, 8 Dec 2026): the same rule
    # Explore and Map, Monitor and Update and the Data Feed use.
    match = same_record.best_match("actor", record, mapped_candidates)
    if match.outcome == same_record.SAME:
        actor_id = _actor_candidate_id(match.target)
        return RouteDecision(
            zone="absorb",
            score=1.0,
            target_entity_id=actor_id,
            candidate_ids=[actor_id],
            metadata={
                "match_rule": _legacy_rule(match.verdict),
                "same_record_rule": match.verdict.rule,
                "match_reason": match.verdict.reason,
                "matched_name": str(match.target.get("name") or ""),
                "matched_record_status": match.target.get("record_status"),
                "route_policy": "v2_exact_only",
            },
        )
    if match.outcome == same_record.POSSIBLE:
        # Another unit on the same site, an acronym, a similar name, the same name in
        # another state, or several records at once: never merged by guess.
        several = match.verdict.rule == "several_same"
        candidate_ids = sorted({_actor_candidate_id(c) for c in (match.target, *match.others)})
        return RouteDecision(
            zone="review",
            score=1.0 if several else 0.9,
            target_entity_id=_actor_candidate_id(match.target),
            candidate_ids=candidate_ids,
            metadata={
                "review_kind": "possible_duplicate",
                "match_rule": "conflicting_exact_identity" if several else match.verdict.rule,
                "match_reason": match.verdict.reason,
                "matched_name": str(match.target.get("name") or ""),
                "route_policy": "v2_exact_only",
            },
        )

    candidates = resolver._candidates(name)
    thresholds = Thresholds(high=float(resolver.HIGH), low=float(resolver.LOW))
    if candidates.empty:
        return RouteDecision(
            zone="create",
            score=0.0,
            candidate_ids=[],
            metadata={"model": getattr(resolver, "model_name", "combiner")},
        )

    scored = resolver._score(record, candidates)
    best = scored.iloc[0]
    score = float(best["score"])
    # V2 prohibits score-authorized merging. Every non-exact plausible match
    # is a possible-duplicate review item, including scores above the old HIGH.
    zone = "review" if score >= thresholds.low else "create"
    candidate_ids = [str(value) for value in scored["actor_id"].tolist()]
    target_entity_id = str(best["actor_id"]) if zone in {"absorb", "review"} else None
    return RouteDecision(
        zone=zone,
        score=score,
        target_entity_id=target_entity_id,
        candidate_ids=candidate_ids,
        metadata={
            "matched_name": str(best.get("name") or ""),
            "model": getattr(resolver, "model_name", "combiner"),
            "review_kind": "possible_duplicate" if zone == "review" else None,
            "route_policy": "v2_exact_only",
        },
    )


def load_actor_candidates(session) -> list[dict[str, object]]:
    """Load mapped identities without depending on the pending column rename.

    ``to_jsonb`` lets this query run on both the current schema and the isolated
    V2 schema. Aggregate records remain excluded throughout the transition.
    """
    has_legacy_verification = bool(session.execute(text(
        "SELECT to_regclass('public.record_verification') IS NOT NULL"
    )).scalar_one())
    legacy_decision = (
        "LEFT JOIN LATERAL ("
        " SELECT decision FROM record_verification "
        " WHERE entity_type='actor' AND entity_id=a.actor_id "
        " ORDER BY decided_at DESC, verification_id DESC LIMIT 1"
        ") rv ON true "
        if has_legacy_verification else "LEFT JOIN (SELECT NULL::text AS decision) rv ON true "
    )
    rows = (
        session.execute(
            text(
                "SELECT a.actor_id::text AS actor_id, a.name, a.website, "
                "COALESCE(to_jsonb(a)->'alt_names',to_jsonb(a)->'alternate_names',"
                "'[]'::jsonb) AS alternate_names, "
                "COALESCE(to_jsonb(a)->>'website_domain','') AS website_domain, "
                "COALESCE(to_jsonb(a)->>'state_code','') AS state_code, "
                "COALESCE(to_jsonb(a)->>'country','') AS country, "
                "COALESCE(to_jsonb(a)->>'status', rv.decision, to_jsonb(a)->>'record_status', "
                "to_jsonb(a)->>'verification_status') AS record_status "
                "FROM actor a " + legacy_decision +
                "WHERE a.merged_into_actor_id IS NULL "
                "AND COALESCE(to_jsonb(a)->>'actor_category', "
                "to_jsonb(a)->>'actor_type','') <> 'aggregate' ORDER BY a.name"
            )
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def _legacy_rule(verdict) -> str:
    """The match_rule names the absorb guards and Review already use."""
    return "website_domain" if verdict.rule == "same_website" else "name_or_alternate_name"


def _exact_actor_matches(
    record: dict[str, object], candidates: Iterable[dict[str, object]]
) -> list[dict[str, object]]:
    """The held records the one duplicate rule calls the same as ``record``."""
    matches: list[dict[str, object]] = []
    for candidate in candidates:
        verdict = same_record.organization(record, candidate, held=True)
        if verdict.outcome == same_record.SAME:
            matches.append({**candidate, "_match_rule": _legacy_rule(verdict)})
    return matches


def _actor_candidate_id(candidate: dict[str, object]) -> str:
    actor_id = str(candidate.get("actor_id") or "").strip()
    if not actor_id:
        raise ValueError("mapped actor candidate has no actor_id")
    return actor_id


def load_event_candidates(session) -> list[dict[str, object]]:
    rows = (
        session.execute(text(
            "SELECT e.event_id::text AS event_id, e.name, e.next_date, "
            "to_jsonb(e)->>'start_date' AS start_date, to_jsonb(e)->>'end_date' AS end_date, "
            "to_jsonb(e)->>'website' AS website FROM event e"))
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def load_person_candidates(session) -> list[dict[str, object]]:
    rows = (
        session.execute(
            text(
                "SELECT p.person_id::text AS person_id, p.full_name, p.title, p.linkedin_url, "
                "a.actor_id::text AS actor_id, a.name AS affiliation, ap.role "
                "FROM person p "
                "LEFT JOIN actor_person ap ON ap.person_id = p.person_id "
                "AND ap.is_current IS NOT FALSE "
                "LEFT JOIN actor a ON a.actor_id = ap.actor_id "
                "ORDER BY p.full_name, a.name"
            )
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def load_person_affiliation_candidates(session) -> list[dict[str, object]]:
    rows = (
        session.execute(
            text(
                "SELECT actor_id::text AS actor_id, name AS affiliation "
                "FROM actor WHERE merged_into_actor_id IS NULL "
                "AND lower(COALESCE(to_jsonb(actor)->>'actor_category', "
                "to_jsonb(actor)->>'actor_type','')) <> 'aggregate' "
                "AND COALESCE(to_jsonb(actor)->>'status','') <> 'rejected' "
                "ORDER BY name"
            )
        )
        .mappings()
        .all()
    )
    return [dict(row) for row in rows]


def route_person(
    record: dict[str, object],
    candidates: Iterable[dict[str, object]],
    *,
    preview_create: bool = False,
    allow_create: bool = False,
    affiliation_candidates: Iterable[dict[str, object]] | None = None,
    actor_resolver=None,
) -> RouteDecision:
    """Resolve name plus affiliation deterministically.

    Creation is available only to a caller that has already established an
    ``auto_high`` relevance band. Promotion independently verifies that
    authorization metadata before any canonical write.
    """
    name = str(record.get("name") or "").strip()
    if not name:
        raise ValueError("person record has no name")
    if len(name) > 255:
        return RouteDecision(
            zone="review",
            score=0.0,
            metadata={
                "identity_outcome": "invalid_name_length",
                "clean_identity_key": False,
                "identity_reason": "name exceeds the canonical 255-character limit",
            },
        )

    # The one duplicate rule's keys (agents.common.same_record, 8 Dec 2026): a name
    # without titles, a middle initial aside; an organization without "The", "Inc"
    # or a bracket.
    name_key = same_record.person_key(name)
    name_matches = [
        candidate
        for candidate in candidates
        if same_record.same_person_name(
            same_record.person_key(str(candidate.get("full_name") or "")), name_key)
    ]
    affiliation_key = same_record.org_key(str(record.get("affiliation") or ""))
    if not affiliation_key:
        candidate_ids = sorted({_person_candidate_id(candidate) for candidate in name_matches})
        return RouteDecision(
            zone="review",
            score=1.0 if name_matches else 0.0,
            target_entity_id=candidate_ids[0] if len(candidate_ids) == 1 else None,
            candidate_ids=candidate_ids,
            metadata={
                "candidate_name": (
                    str(name_matches[0].get("full_name") or "")
                    if len(candidate_ids) == 1 else None
                ),
                "identity_outcome": "missing_affiliation",
                "clean_identity_key": False,
                "identity_reason": (
                    "name matches a held person but affiliation is missing"
                    if name_matches
                    else "affiliation is required for deterministic identity"
                ),
            },
        )
    key_matches = [
        candidate
        for candidate in name_matches
        if same_record.org_key(str(candidate.get("affiliation") or "")) == affiliation_key
    ]
    if key_matches:
        matched_person_ids = {
            _person_candidate_id(candidate) for candidate in key_matches
        }
        if len(matched_person_ids) != 1:
            return RouteDecision(
                zone="review",
                score=1.0,
                candidate_ids=sorted(matched_person_ids),
                metadata={
                    "identity_outcome": "ambiguous_identity",
                    "clean_identity_key": False,
                    "identity_reason": (
                        "normalized name and affiliation match multiple held people"
                    ),
                },
            )
        candidate = key_matches[0]
        conflicts = _person_detail_conflicts(record, candidate)
        if not conflicts:
            return RouteDecision(
                zone="skip",
                score=1.0,
                target_entity_id=_person_candidate_id(candidate),
                candidate_ids=[_person_candidate_id(match) for match in key_matches],
                metadata={
                    "candidate_name": str(candidate.get("full_name") or ""),
                    "identity_outcome": "already_held",
                    "clean_identity_key": True,
                    "identity_reason": "already held with matching name and affiliation",
                },
            )
        return RouteDecision(
            zone="review",
            score=1.0,
            target_entity_id=_person_candidate_id(candidate),
            candidate_ids=[_person_candidate_id(match) for match in key_matches],
            metadata={
                "candidate_name": str(candidate.get("full_name") or ""),
                "identity_outcome": "conflicting_details",
                "clean_identity_key": False,
                "identity_reason": "matching name and affiliation has conflicting details",
                "conflicting_fields": conflicts,
            },
        )

    if name_matches:
        candidate = name_matches[0]
        return RouteDecision(
            zone="review",
            score=1.0,
            target_entity_id=_person_candidate_id(candidate),
            candidate_ids=[_person_candidate_id(match) for match in name_matches],
            metadata={
                "candidate_name": str(candidate.get("full_name") or ""),
                "identity_outcome": "different_affiliation",
                "clean_identity_key": False,
                "identity_reason": "same normalized name with a different affiliation",
                "candidate_affiliations": sorted(
                    {
                        str(match.get("affiliation") or "").strip()
                        for match in name_matches
                        if str(match.get("affiliation") or "").strip()
                    }
                ),
            },
        )

    create_authorized = allow_create or preview_create
    if not create_authorized:
        return RouteDecision(
            zone="review",
            score=0.0,
            metadata={
                "identity_outcome": "create_not_authorized",
                "clean_identity_key": False,
                "identity_reason": "person creation requires an auto_high relevance band",
            },
        )

    from agents.discovery.normalize import is_institution_affiliation

    affiliation = str(record.get("affiliation") or "").strip()
    if not is_institution_affiliation(affiliation):
        return RouteDecision(
            zone="review",
            score=0.0,
            metadata={
                "identity_outcome": "invalid_affiliation",
                "clean_identity_key": False,
                "identity_reason": (
                    "affiliation did not normalize to an institution; departments and role text "
                    "cannot become actors"
                ),
            },
        )

    if actor_resolver is not None:
        actor_route = route_actor({"name": affiliation}, actor_resolver)
        if actor_route.zone == "review":
            return RouteDecision(
                zone="review",
                score=actor_route.score,
                target_entity_id=actor_route.target_entity_id,
                candidate_ids=actor_route.candidate_ids,
                metadata={
                    **dict(actor_route.metadata or {}),
                    "identity_outcome": "ambiguous_affiliation",
                    "clean_identity_key": False,
                    "identity_reason": (
                        "normalized institution is inside the frozen actor resolver review band"
                    ),
                },
            )
        if actor_route.zone == "absorb":
            actor_ids = {str(actor_route.target_entity_id or "").strip()}
            actor_ids.discard("")
        else:
            actor_ids = set()
    else:
        actor_pool = list(
            affiliation_candidates if affiliation_candidates is not None else candidates
        )
        actor_matches = [
            candidate
            for candidate in actor_pool
            if same_record.org_key(
                str(candidate.get("affiliation") or candidate.get("name") or "")
            )
            == affiliation_key
            and str(candidate.get("actor_id") or "").strip()
        ]
        actor_ids = {
            str(candidate.get("actor_id") or "").strip() for candidate in actor_matches
        }
    if len(actor_ids) > 1:
        return RouteDecision(
            zone="review",
            score=0.0,
            candidate_ids=sorted(actor_ids),
            metadata={
                "identity_outcome": "ambiguous_affiliation",
                "clean_identity_key": False,
                "identity_reason": "affiliation matches more than one held actor",
            },
        )
    role = str(record.get("role") or "").strip()
    if not role:
        return RouteDecision(
            zone="review",
            score=0.0,
            metadata={
                "identity_outcome": "missing_role",
                "clean_identity_key": False,
                "identity_reason": "role is required to create the actor-person affiliation",
            },
        )
    if len(role) > 120:
        return RouteDecision(
            zone="review",
            score=0.0,
            metadata={
                "identity_outcome": "invalid_role_length",
                "clean_identity_key": False,
                "identity_reason": (
                    "role exceeds the actor_person 120-character limit"
                ),
            },
        )
    if not actor_ids:
        return RouteDecision(
            zone="create",
            score=0.0,
            metadata={
                "identity_outcome": "create",
                "clean_identity_key": True,
                "create_affiliation_stub": True,
                "affiliation_stub_name": affiliation,
                "identity_reason": (
                    "frozen actor resolution found no match; create a needs-review actor stub"
                ),
            },
        )

    actor_id = next(iter(actor_ids))
    return RouteDecision(
        zone="create",
        score=0.0,
        metadata={
            "identity_outcome": "create",
            "clean_identity_key": True,
            "affiliation_actor_id": actor_id,
            "identity_reason": "normalized name and affiliation are not held",
        },
    )


def _person_detail_conflicts(
    record: dict[str, object],
    candidate: dict[str, object],
) -> list[str]:
    conflicts: list[str] = []
    field_pairs = (
        ("role", candidate.get("role") or candidate.get("title")),
        ("public_profile_url", candidate.get("linkedin_url")),
    )
    for record_field, candidate_value in field_pairs:
        incoming = " ".join(str(record.get(record_field) or "").split()).casefold()
        existing = " ".join(str(candidate_value or "").split()).casefold()
        if not incoming or not existing:
            continue
        if incoming != existing and record_field not in conflicts:
            conflicts.append(record_field)
    return conflicts


def route_event(
    record: dict[str, object],
    candidates: Iterable[dict[str, object]],
    *,
    thresholds: Thresholds | None = None,
) -> RouteDecision:
    thresholds = thresholds or load_actor_thresholds()
    blocked = normalized_token_block(record, candidates)
    candidate_ids = [_candidate_id(candidate) for candidate in blocked]
    record_title = str(record.get("name") or record.get("title") or "")
    record_date = _date_part(record.get("start_date") or record.get("next_date"))

    # The one duplicate rule (agents.common.same_record, 8 Dec 2026): the same series
    # and the same dates is this event; dates a few days apart, or a similar name,
    # wait for a person; another year is another edition, created on its own.
    match = same_record.best_match("event", record, blocked)
    if match.outcome == same_record.SAME:
        score = 1.0
        return RouteDecision(
            zone=zone_for_score(score, thresholds),
            score=score,
            target_entity_id=_candidate_id(match.target),
            candidate_ids=candidate_ids,
            metadata={"match_rule": match.verdict.rule, "match_reason": match.verdict.reason},
        )
    if match.outcome == same_record.POSSIBLE:
        candidate_title = str(match.target.get("name") or match.target.get("title") or "")
        score = _title_similarity(record_title, candidate_title)
        logger.info(
            "event review match staged_title=%r candidate_title=%r rule=%s",
            record_title, candidate_title, match.verdict.rule,
        )
        return RouteDecision(
            zone="review",
            score=score,
            target_entity_id=_candidate_id(match.target),
            candidate_ids=candidate_ids,
            metadata={
                "staged_title": record_title,
                "candidate_title": candidate_title,
                "shared_start_date": record_date or _date_part(
                    match.target.get("start_date") or match.target.get("next_date")),
                "match_rule": match.verdict.rule,
                "match_reason": match.verdict.reason,
            },
        )

    score = 0.0
    return RouteDecision(
        zone=zone_for_score(score, thresholds),
        score=score,
        target_entity_id=None,
        candidate_ids=candidate_ids,
    )


def normalized_token_block(
    record: dict[str, object],
    candidates: Iterable[dict[str, object]],
) -> list[dict[str, object]]:
    """Cheap event blocking before deterministic natural-key scoring."""
    record_tokens = _tokens(record.get("name") or record.get("title") or record.get("natural_key"))
    record_date = _date_part(record.get("start_date") or record.get("next_date"))
    blocked: list[dict[str, object]] = []
    for candidate in candidates:
        candidate_date = _date_part(candidate.get("start_date") or candidate.get("next_date"))
        if record_date and candidate_date and record_date == candidate_date:
            blocked.append(candidate)
            continue
        if record_tokens and record_tokens.intersection(
            _tokens(candidate.get("name") or candidate.get("title"))
        ):
            blocked.append(candidate)
    return blocked


def _candidate_id(candidate: dict[str, object]) -> str:
    value = candidate.get("event_id") or candidate.get("entity_id") or candidate.get("id")
    return "" if value is None else str(value)


def _person_candidate_id(candidate: dict[str, object]) -> str:
    value = candidate.get("person_id") or candidate.get("entity_id") or candidate.get("id")
    return "" if value is None else str(value)


def _candidate_natural_key(candidate: dict[str, object]) -> str:
    if candidate.get("natural_key"):
        return str(candidate["natural_key"])
    from agents.discovery.normalize import event_natural_key

    title = candidate.get("name") or candidate.get("title") or ""
    start_date = candidate.get("start_date") or candidate.get("next_date") or ""
    return event_natural_key(str(title), str(start_date))


def _date_part(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip().split("T", 1)[0]


def _tokens(value: object) -> set[str]:
    if value is None:
        return set()
    return {token for token in re.findall(r"[a-z0-9]+", str(value).lower()) if len(token) > 2}


def _title_similarity(left: str, right: str) -> float:
    return SequenceMatcher(None, _normalized_title(left), _normalized_title(right)).ratio()


def _normalized_title(value: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", value.lower()))
