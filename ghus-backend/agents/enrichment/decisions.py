"""Apply/proposal decisions for field-level enrichment."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import text

from agents.common.facts import ActorFactWrite, validate_actor_fact
from agents.common.provenance import insert_field_proposal, insert_source
from agents.common.relationships import (
    EntityEdgeRequest,
    network_location_requests,
    validate_entity_edge,
)
from agents.enrichment.fields import FieldPolicy
from agents.enrichment.gaps import is_gap, is_present, sql_gap_condition
from agents.enrichment.specs import EntitySpec

logger = logging.getLogger(__name__)

AI_CONFIDENCE = 0.70
_IDENTIFIER_RE = re.compile(r"^[a-z_][a-z0-9_]*$")


@dataclass(frozen=True)
class FieldOutcome:
    action: str
    reason: str
    proposal_id: str | None = None
    source_id: str | None = None


def persist_canonical_record(session, record):
    """The sole ORM gateway for legacy importers until they stage V2 records."""
    session.add(record)
    return record


def execute_canonical_write(session, statement, params=None):
    """The sole statement gateway for approved manual canonical decisions."""
    return session.execute(statement, params or {})


def append_entity_edge(
    session,
    request: EntityEdgeRequest,
    *,
    live: bool = False,
) -> str:
    """Append one sourced V2 edge through the approved manual writer boundary."""
    edge = validate_entity_edge(request)
    if not live:
        return "would_append"
    inserted = execute_canonical_write(
        session,
        text(
            "INSERT INTO entity_edge (subject_type,subject_id,relationship_type,"
            "object_type,object_id,topic_id,source_id,confidence) VALUES ("
            ":subject_type,CAST(:subject_id AS uuid),:relationship_type,:object_type,"
            "CAST(:object_id AS uuid),CAST(:topic_id AS uuid),CAST(:source_id AS uuid),"
            ":confidence) ON CONFLICT DO NOTHING RETURNING entity_edge_id::text"
        ),
        edge.__dict__,
    ).scalar_one_or_none()
    if inserted:
        return str(inserted)
    existing = session.execute(
        text(
            "SELECT entity_edge_id::text FROM entity_edge WHERE "
            "subject_type=:subject_type AND subject_id=CAST(:subject_id AS uuid) "
            "AND relationship_type=:relationship_type AND object_type=:object_type "
            "AND object_id=CAST(:object_id AS uuid) "
            "AND topic_id IS NOT DISTINCT FROM CAST(:topic_id AS uuid) "
            "AND source_id=CAST(:source_id AS uuid)"
        ),
        edge.__dict__,
    ).scalar_one()
    return str(existing)


def append_network_locations(
    session,
    *,
    parent_actor_id: str,
    location_actor_ids: list[str],
    source_id: str,
    topic_id: str | None = None,
    live: bool = False,
) -> list[str]:
    """Append location->network ``unit_of`` edges; never copy network reach to sites."""
    requests = network_location_requests(
        parent_actor_id=parent_actor_id,
        location_actor_ids=location_actor_ids,
        source_id=source_id,
        topic_id=topic_id,
    )
    return [append_entity_edge(session, request, live=live) for request in requests]


ENTITY_FACT_TABLES = {"event": ("event_fact", "event_id", "event_fact_id"),
                      "person": ("person_fact", "person_id", "person_fact_id")}


def append_entity_fact(
    session,
    *,
    entity_type: str,
    entity_id: str,
    fact_key: str,
    value,
    source_url: str,
    date_read: datetime,
    confidence: str = "medium",
    source_origin: str = "newly_found",
    created_by: str,
    live: bool = False,
    human_decision: bool = False,
) -> dict[str, object]:
    """One sourced fact about an event or a person (migration 600).

    Like append_actor_fact: immutable rows, each with its source, origin,
    confidence and date read. The same value read again adds nothing; a
    different one supersedes the current row (the old one stays). A value a
    GHUS person set is never superseded by an agent.
    """
    if entity_type not in ENTITY_FACT_TABLES:
        raise ValueError("entity_type must be event or person")
    table, id_column, key_column = ENTITY_FACT_TABLES[entity_type]
    key = str(fact_key or "").strip()
    if not key or value in (None, "", [], {}):
        raise ValueError("a fact needs a key and a value")
    if confidence not in ("high", "medium", "low"):
        raise ValueError("invalid confidence")
    url = str(source_url or "").strip()
    if not url.startswith(("http://", "https://")):
        raise ValueError("source_url must be an absolute HTTP(S) URL")
    current = session.execute(text(
        f"SELECT {key_column}::text AS fact_id, fact_value, generated_by FROM {table}_current "
        f"WHERE {id_column}=CAST(:entity AS uuid) AND fact_key=:key"),
        {"entity": entity_id, "key": key}).mappings().first()
    if current is not None and current["fact_value"] == value:
        return {"action": "same_value", "fact_id": current["fact_id"]}
    if (current is not None and str(current["generated_by"] or "").startswith("ghus")
            and not human_decision):
        # An agent never replaces a GHUS value; a GHUS person deciding in Review may.
        return {"action": "ghus_value_kept", "fact_id": current["fact_id"]}
    if not live:
        return {"action": "would_append"}
    source_id = insert_source(session, source_url=url, fetched_at=date_read,
                              description=f"Architecture V2 {entity_type} fact {key}",
                              source_type="agent_collection", trust_tier="candidate")
    fact_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        f"INSERT INTO {table} ({key_column},{id_column},fact_key,fact_value,collection_state,"
        "source_id,source_origin,confidence,retrieved_at,generated_by,supersedes_fact_id) VALUES "
        "(CAST(:id AS uuid),CAST(:entity AS uuid),:key,CAST(:value AS jsonb),'found',"
        "CAST(:source AS uuid),:origin,:confidence,:read,:by,CAST(:supersedes AS uuid))"
    ), {"id": fact_id, "entity": entity_id, "key": key,
        "value": json.dumps(value, sort_keys=True, default=str), "source": source_id,
        "origin": source_origin, "confidence": confidence, "read": date_read,
        "by": created_by, "supersedes": current["fact_id"] if current else None})
    return {"action": "appended" if current is None else "superseded", "fact_id": fact_id}




def append_actor_fact(
    session,
    write: ActorFactWrite,
    *,
    live: bool = False,
    ask_before_replacing: bool = False,
    disagreement: list | None = None,
) -> str:
    """Resolve one immutable topic fact; dry-run is the default.

    Historical fact values are never updated. A mutable pointer identifies the
    single current value; corroboration, supersession, conflict and pending
    human update are recorded as new rows.

    An empty box - no current value, or only "not found" - takes the value at once.
    With ``ask_before_replacing`` (organization updates, GHUS 29 Nov 2026) a box that
    holds a value is never changed by the writer: a different value, or more
    details, is recorded as a pending update and raised in Review, and the current
    value stays until a person accepts it.

    With ``disagreement`` (Complete and Update V3, GHUS 8 Dec 2026: the pages give other
    values, each with its page and quote, and none is clearly more authoritative) the
    value never becomes current on its own, even in an empty box: it is a pending update
    raised in Review with every value, and a person chooses.
    """
    fact = validate_actor_fact(write)
    if not live:
        return "would_append"
    source_id = insert_source(
        session,
        source_url=fact.source_url,
        fetched_at=fact.date_read,
        description=f"Architecture V2 layer {fact.layer} {fact.fact_type}.{fact.field_key}",
        source_type="agent_collection",
        trust_tier="candidate",
    )
    semantic_hash = _fact_semantic_hash(fact)
    current = session.execute(
        text(
            "SELECT f.actor_fact_id::text AS actor_fact_id,f.semantic_hash,f.confidence,"
            "f.retrieved_at,f.creator_class,f.collection_state,f.fact_value FROM actor_fact_current_pointer p "
            "JOIN actor_fact f ON f.actor_fact_id=p.actor_fact_id "
            "WHERE p.actor_id=CAST(:actor_id AS uuid) AND p.topic_id=CAST(:topic_id AS uuid) "
            "AND p.fact_key=:fact_key FOR UPDATE OF p"
        ),
        {"actor_id": fact.actor_id, "topic_id": fact.topic_id, "fact_key": fact.field_key},
    ).mappings().first()
    current_hash = (
        current["semantic_hash"] if current and current["semantic_hash"]
        else _stored_fact_semantic_hash(current) if current else None
    )
    if current and current_hash == semantic_hash:
        corroboration_id = str(uuid.uuid4())
        execute_canonical_write(session, text(
            "INSERT INTO fact_corroboration (fact_corroboration_id,actor_fact_id,source_id,"
            "request_id,confidence,retrieved_at,generated_by) VALUES (CAST(:id AS uuid),"
            "CAST(:fact_id AS uuid),CAST(:source_id AS uuid),CAST(:request_id AS uuid),"
            ":confidence,:retrieved_at,:generated_by) ON CONFLICT DO NOTHING"
        ), {"id": corroboration_id, "fact_id": current["actor_fact_id"], "source_id": source_id,
            "request_id": fact.request_id, "confidence": fact.confidence,
            "retrieved_at": fact.date_read, "generated_by": fact.created_by})
        return str(current["actor_fact_id"])

    creator_class = _fact_creator_class(fact)
    disputed = [dict(d) for d in disagreement or () if isinstance(d, dict)]
    if disputed and fact.collection_state == "found":
        state, supersedes = "pending_update", None
    elif current is None:
        state, supersedes = "accepted", None
    elif current["collection_state"] != "found" and fact.collection_state == "found":
        # The box was empty ("not found" earlier): the value goes in directly.
        state, supersedes = "accepted", str(current["actor_fact_id"])
    elif current["creator_class"] == "ghus_human":
        state, supersedes = "pending_update", None
    elif ask_before_replacing and current["collection_state"] == "found":
        # A value is recorded: changing it, or adding to it, is a person's decision.
        state, supersedes = "pending_update", None
    elif _adds_entries(fact, current):
        # An entry box (4 Nov 2026): the new value keeps every recorded entry and
        # adds others, so it contradicts nothing - it becomes current whatever
        # its confidence; the earlier value stays in the history.
        state, supersedes = "accepted", str(current["actor_fact_id"])
    elif (_confidence_rank(fact.confidence) >= _confidence_rank(current["confidence"])
          and fact.date_read > current["retrieved_at"]):
        state, supersedes = "accepted", str(current["actor_fact_id"])
    else:
        state, supersedes = "conflict_flagged", None

    fact_id = _insert_resolved_fact(
        session, fact=fact, source_id=source_id, semantic_hash=semantic_hash,
        creator_class=creator_class, lifecycle_state=state, supersedes_fact_id=supersedes,
    )
    if state == "accepted":
        if supersedes:
            _append_fact_resolution(session, supersedes, "superseded", fact_id,
                                    fact.created_by, "newer equal-or-higher confidence evidence")
        _append_fact_resolution(session, fact_id, "accepted", supersedes,
                                fact.created_by, "current immutable fact")
        execute_canonical_write(session, text(
            "INSERT INTO actor_fact_current_pointer(actor_id,topic_id,fact_key,actor_fact_id) "
            "VALUES(CAST(:actor AS uuid),CAST(:topic AS uuid),:key,CAST(:fact AS uuid)) "
            "ON CONFLICT(actor_id,topic_id,fact_key) DO UPDATE SET "
            "actor_fact_id=EXCLUDED.actor_fact_id,changed_at=now()"
        ), {"actor": fact.actor_id, "topic": fact.topic_id, "key": fact.field_key,
            "fact": fact_id})
    else:
        current_id = str(current["actor_fact_id"]) if current else None
        resolution = "pending_human_update" if state == "pending_update" else "conflict"
        _append_fact_resolution(session, fact_id, resolution, current_id,
                                fact.created_by, "pages disagree" if disputed else state)
        _insert_fact_review(session, fact, fact_id, current_id, state,
                            disagreement=disputed if fact.collection_state == "found" else None)
    return fact_id


def _adds_entries(fact, current) -> bool:
    """A found entry-box value holding every current entry and at least one more."""
    from agents.common.fact_parts import ENTRY_BOXES, entries_of, same_entry

    if (fact.field_key not in ENTRY_BOXES or fact.collection_state != "found"
            or current.get("collection_state") != "found"):
        return False
    old, new = entries_of(current.get("fact_value")), entries_of(fact.value)
    return (len(new) > len(old)
            and all(any(same_entry(o, n) for n in new) for o in old))


def _insert_resolved_fact(session, *, fact, source_id, semantic_hash, creator_class,
                          lifecycle_state, supersedes_fact_id):
    fact_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        "INSERT INTO actor_fact (actor_fact_id,actor_id,topic_id,fact_type,fact_key,fact_value,"
        "collection_state,layer,source_id,source_origin,confidence,retrieved_at,generated_by,"
        "request_id,semantic_hash,creator_class,lifecycle_state,supersedes_fact_id) VALUES ("
        "CAST(:fact_id AS uuid),CAST(:actor_id AS uuid),CAST(:topic_id AS uuid),:fact_type,"
        ":fact_key,CAST(:fact_value AS jsonb),:collection_state,:layer,CAST(:source_id AS uuid),"
        ":source_origin,:confidence,:date_read,:created_by,CAST(:request_id AS uuid),:semantic_hash,"
        ":creator_class,:lifecycle_state,CAST(:supersedes AS uuid))"
    ), {"fact_id": fact_id, "actor_id": fact.actor_id, "topic_id": fact.topic_id,
        "fact_type": fact.fact_type, "fact_key": fact.field_key,
        "fact_value": json.dumps(fact.value, sort_keys=True, default=str)
        if fact.collection_state == "found" else None,
        "collection_state": fact.collection_state, "layer": fact.layer,
        "source_id": source_id, "source_origin": fact.source_origin,
        "confidence": fact.confidence, "date_read": fact.date_read,
        "created_by": fact.created_by, "request_id": fact.request_id,
        "semantic_hash": semantic_hash, "creator_class": creator_class,
        "lifecycle_state": lifecycle_state, "supersedes": supersedes_fact_id})
    return fact_id


def _append_fact_resolution(session, fact_id, resolution, related_id, decided_by, reason):
    execute_canonical_write(session, text(
        "INSERT INTO fact_resolution(actor_fact_id,resolution,related_actor_fact_id,decided_by,reason) "
        "VALUES(CAST(:fact AS uuid),:resolution,CAST(:related AS uuid),:by,:reason)"
    ), {"fact": fact_id, "resolution": resolution, "related": related_id,
        "by": decided_by, "reason": reason})


def _insert_fact_review(session, fact, fact_id, current_id, state, *, disagreement=None):
    review_kind = "pending_update" if state == "pending_update" else "fact_conflict"
    extra = {"disagreement": disagreement} if disagreement else {}
    execute_canonical_write(session, text(
        "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,topic_id,"
        "priority,payload,status) VALUES(CAST(:id AS uuid),:kind,'actor',CAST(:actor AS uuid),"
        "CAST(:topic AS uuid),'high',CAST(:payload AS jsonb),'pending')"
    ), {"id": str(uuid.uuid4()), "kind": review_kind, "actor": fact.actor_id,
        "topic": fact.topic_id, "payload": json.dumps({"field_key": fact.field_key,
        "new_fact_id": fact_id, "current_fact_id": current_id, "state": state, **extra},
        sort_keys=True, default=str)})


def _fact_semantic_hash(fact):
    payload = {"collection_state": fact.collection_state,
               "value": fact.value if fact.collection_state == "found" else None}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


def _stored_fact_semantic_hash(fact):
    payload = {"collection_state": fact["collection_state"],
               "value": fact["fact_value"] if fact["collection_state"] == "found" else None}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":"),
                                     default=str).encode("utf-8")).hexdigest()


def _fact_creator_class(fact):
    creator = fact.created_by.casefold()
    return "ghus_human" if (fact.source_origin == "ghus_manual" or
                            creator.startswith(("ghus", "human", "reviewer"))) else "agent"


def _confidence_rank(value):
    return {"low": 1, "medium": 2, "high": 3}[value]


def record_verification_decision(
    session,
    *,
    entity_type: str,
    entity_ids: list[str],
    decision: str,
    decided_by: str,
    notes: str | None = None,
    rejection_reason: str | None = None,
    topic_id: str | None = None,
) -> int:
    """Append GHUS verification history; never overwrite a status column."""
    if decision == "rejected" and not str(rejection_reason or "").strip():
        raise ValueError("rejected decisions require rejection_reason")
    if not str(decided_by or "").strip():
        raise ValueError("decided_by is required")
    use_v2_actor_events = entity_type == "actor" and bool(
        session.execute(
            text("SELECT to_regclass('public.actor_verification_event') IS NOT NULL")
        ).scalar_one()
    )
    count = 0
    for entity_id in dict.fromkeys(str(value) for value in entity_ids):
        if use_v2_actor_events:
            execute_canonical_write(
                session,
                text(
                    "INSERT INTO actor_verification_event (actor_id,topic_id,decision,"
                    "decided_by,decided_at,reason,rejection_reason,decision_origin) VALUES ("
                    "CAST(:entity_id AS uuid),CAST(:topic_id AS uuid),:decision,:decided_by,"
                    "now(),:notes,:rejection_reason,'ghus_review')"
                ),
                {
                    "entity_id": entity_id,
                    "decision": decision,
                    "decided_by": decided_by,
                    "notes": notes,
                    "rejection_reason": rejection_reason,
                    "topic_id": topic_id,
                },
            )
            count += 1
            continue
        execute_canonical_write(
            session,
            text(
                "INSERT INTO record_verification (entity_type,entity_id,decision,"
                "decided_by,notes,rejection_reason,topic_id) VALUES (:entity_type,"
                "CAST(:entity_id AS uuid),:decision,:decided_by,:notes,:rejection_reason,"
                "CAST(:topic_id AS uuid))"
            ),
            {
                "entity_type": entity_type,
                "entity_id": entity_id,
                "decision": decision,
                "decided_by": decided_by,
                "notes": notes,
                "rejection_reason": rejection_reason,
                "topic_id": topic_id,
            },
        )
        count += 1
    return count


# --- Re-review (GHUS, 25 Nov 2026) -------------------------------------------------
# Every verified organization, event and person is parked so the team goes through
# each one again in the Ecosystem Directory and verifies or rejects it there.
# Organizations keep their status on the actor row (projected from their verification
# history); events and people keep it in record_status, with each decision appended
# to record_verification.
REVIEW_TABLES = {"actor": ("actor", "actor_id", "name", "status"),
                 "event": ("event", "event_id", "name", "record_status"),
                 "person": ("person", "person_id", "full_name", "record_status")}


def park_for_rereview(session, *, decided_by: str, reason: str,
                      entity_types=("actor", "event", "person"), live: bool = False) -> dict:
    """Park every VERIFIED record of these types; rejected and parked ones are left alone.

    Dry run by default: it says how many would be parked and lists them. Records
    pending deletion and merged duplicates are skipped. The previous status of
    each record is returned (the caller keeps it as the backup).
    """
    reviewer = str(decided_by or "").strip()
    note = " ".join(str(reason or "").split())[:500]
    if not reviewer or not note:
        raise ValueError("decided_by and a reason are required")
    out: dict[str, object] = {"live": live, "parked": {}, "records": []}
    for entity_type in entity_types:
        table, key, name, status = REVIEW_TABLES[entity_type]
        merged = " AND t.merged_into_actor_id IS NULL" if entity_type == "actor" else ""
        deleted = ("" if not session.execute(text(
            "SELECT to_regclass('compass.deleted_record') IS NOT NULL")).scalar() else
            " AND NOT EXISTS (SELECT 1 FROM compass.deleted_record d WHERE d.entity_type = :type "
            "AND d.entity_id = t.{key} AND d.restored_at IS NULL AND d.purged_at IS NULL)".format(key=key))
        rows = session.execute(text(
            f"SELECT t.{key}::text AS id, t.{name} AS name FROM {table} t "
            f"WHERE t.{status} = 'verified'{merged}{deleted} FOR UPDATE"), {"type": entity_type}
        ).mappings().all()
        ids = [r["id"] for r in rows]
        out["parked"][entity_type] = len(ids)
        out["records"] += [{"entity_type": entity_type, "entity_id": r["id"], "name": r["name"],
                            "previous_status": "verified"} for r in rows]
        if not live or not ids:
            continue
        execute_canonical_write(session, text(
            f"UPDATE {table} SET {status} = 'parked'"
            + (", updated_at = now()" if entity_type == "actor" else "")
            + f" WHERE {key} = ANY(CAST(:ids AS uuid[])) AND {status} = 'verified'"), {"ids": ids})
        if entity_type != "actor":
            # Events and people: the decision joins their verification history.
            execute_canonical_write(session, text(
                "INSERT INTO record_verification (entity_type, entity_id, decision, decided_by, notes) "
                "SELECT :type, id, 'parked', :by, :note FROM unnest(CAST(:ids AS uuid[])) AS id"),
                {"type": entity_type, "by": reviewer, "note": note, "ids": ids})
    return out


def restore_after_rereview(session, *, records: list[dict], decided_by: str,
                           live: bool = False) -> dict:
    """Undo ``park_for_rereview`` for the records of its backup that nobody decided since.

    A record goes back to verified only if it is still parked and no one verified
    or rejected it after it was parked: an organization whose latest verification
    event is still "verified", an event or person whose latest record_verification
    row is still the "parked" one.
    """
    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    restored: dict[str, int] = {}
    for entity_type in REVIEW_TABLES:
        table, key, _name, status = REVIEW_TABLES[entity_type]
        ids = [str(uuid.UUID(r["entity_id"])) for r in records
               if r.get("entity_type") == entity_type and r.get("previous_status") == "verified"]
        if not ids:
            continue
        if entity_type == "actor":
            due = session.execute(text(
                "SELECT a.actor_id::text FROM actor a WHERE a.actor_id = ANY(CAST(:ids AS uuid[])) "
                "AND a.status = 'parked' AND (SELECT v.decision FROM actor_verification_event v "
                " WHERE v.actor_id = a.actor_id ORDER BY v.recorded_at DESC NULLS LAST, "
                " v.decided_at DESC NULLS LAST LIMIT 1) = 'verified'"), {"ids": ids}).scalars().all()
        else:
            due = session.execute(text(
                f"SELECT t.{key}::text FROM {table} t WHERE t.{key} = ANY(CAST(:ids AS uuid[])) "
                f"AND t.{status} = 'parked' AND (SELECT rv.decision FROM record_verification rv "
                " WHERE rv.entity_type = :type AND rv.entity_id = t." + key +
                " ORDER BY rv.decided_at DESC LIMIT 1) = 'parked'"),
                {"ids": ids, "type": entity_type}).scalars().all()
        restored[entity_type] = len(due)
        if not live or not due:
            continue
        if entity_type == "actor":
            # The status is what the latest verification event (still "verified") says.
            session.execute(text("SELECT set_config('ghus.verification_projection', 'on', true)"))
            execute_canonical_write(session, text(
                "UPDATE actor SET status = 'verified', updated_at = now() "
                "WHERE actor_id = ANY(CAST(:ids AS uuid[])) AND status = 'parked'"), {"ids": list(due)})
            session.execute(text("SELECT set_config('ghus.verification_projection', 'off', true)"))
        else:
            execute_canonical_write(session, text(
                f"UPDATE {table} SET {status} = 'verified' "
                f"WHERE {key} = ANY(CAST(:ids AS uuid[])) AND {status} = 'parked'"), {"ids": list(due)})
            execute_canonical_write(session, text(
                "INSERT INTO record_verification (entity_type, entity_id, decision, decided_by, notes) "
                "SELECT :type, id, 'verified', :by, 'Re-review undone: back to verified.' "
                "FROM unnest(CAST(:ids AS uuid[])) AS id"),
                {"type": entity_type, "by": reviewer, "ids": list(due)})
    return {"live": live, "restored": restored}


def record_directory_verification(
    session,
    *,
    entity_type: str,
    entity_id: str,
    verified: bool,
    decided_by: str,
    rejection_reason: str | None = None,
    notes: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """A GHUS person verifies or rejects one record from the Ecosystem Directory.

    Organizations: a verification event is appended and the database projects it
    onto the actor's status. Events and people: a record_verification row is
    appended and their record_status follows. A rejection needs a reason. A
    record pending deletion, or merged into another, is refused.
    """
    if entity_type not in REVIEW_TABLES:
        raise ValueError("only organizations, events and people are verified here")
    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    reason = " ".join(str(rejection_reason or "").split())[:500] or None
    if not verified and not reason:
        raise ValueError("give a reason to reject: it is kept with the record")
    table, key, name, status = REVIEW_TABLES[entity_type]
    entity_id = str(uuid.UUID(str(entity_id)))
    extra = ", merged_into_actor_id" if entity_type == "actor" else ""
    row = session.execute(text(
        f"SELECT {name} AS name, {status} AS status{extra} FROM {table} "
        f"WHERE {key} = CAST(:id AS uuid) FOR UPDATE"), {"id": entity_id}).mappings().first()
    if row is None:
        raise ValueError(f"that {entity_type} is not in the database")
    if row.get("merged_into_actor_id"):
        raise ValueError("that record was merged into another organization; decide that one instead")
    if pending_deletion(session, entity_type, entity_id):
        raise ValueError("that record is waiting for deletion; restore it first")
    decision = "verified" if verified else "rejected"
    shown = {"name": row["name"] if entity_type != "person" else None, "entity_type": entity_type,
             "entity_id": entity_id, "previous_status": row["status"]}
    if row["status"] == decision:
        return {**shown, "status": "unchanged", "current_status": decision}
    if not live:
        return {**shown, "status": "would_apply", "current_status": decision}
    note = " ".join(str(notes or "").split())[:500] or (
        "Verified in the Ecosystem Directory." if verified else "Rejected in the Ecosystem Directory.")
    record_verification_decision(session, entity_type=entity_type, entity_ids=[entity_id],
                                 decision=decision, decided_by=reviewer, notes=note,
                                 rejection_reason=reason)
    if entity_type != "actor":
        execute_canonical_write(session, text(
            f"UPDATE {table} SET {status} = :d WHERE {key} = CAST(:id AS uuid)"),
            {"d": decision, "id": entity_id})
    return {**shown, "status": "applied", "current_status": decision}


# GHUS notes: "free text, written only by GHUS" (Architecture V2 5.1). Only
# actors and events have the column; people have none yet.
GHUS_NOTES_KEYS = {"actor": "actor_id", "event": "event_id", "person": "person_id"}
GHUS_NOTES_MAX_LENGTH = 5000


def record_ghus_notes(
    session,
    *,
    entity_type: str,
    entity_id: str,
    notes: str | None,
    decided_by: str,
    live: bool = False,
) -> bool:
    """Set an organization's, event's or person's GHUS notes, written by the GHUS person deciding it.

    Migration 530 refuses any change to ``ghus_notes`` from a session that has
    not declared itself human; this declares it for the current transaction
    only, and only here. Empty notes leave what is recorded. Returns whether
    the notes were written.
    """
    key = GHUS_NOTES_KEYS.get(entity_type)
    if key is None:
        raise ValueError("GHUS notes exist only for organizations, events and people")
    value = str(notes or "").strip()
    if not value:
        return False
    if len(value) > GHUS_NOTES_MAX_LENGTH:
        raise ValueError(f"GHUS notes are at most {GHUS_NOTES_MAX_LENGTH} characters")
    if not str(decided_by or "").strip():
        raise ValueError("GHUS notes require the GHUS person writing them")
    entity_id = str(uuid.UUID(str(entity_id)))
    if not live:
        return False
    session.execute(text("SET LOCAL ghus.actor_is_human = 'on'"))
    updated = session.execute(
        text(f"UPDATE {entity_type} SET ghus_notes = :notes WHERE {key} = CAST(:id AS uuid)"),
        {"notes": value, "id": entity_id},
    ).rowcount
    if updated != 1:
        raise ValueError(f"{entity_type} {entity_id} was not found for its GHUS notes")
    return True


# --- Directory Edit (10 Nov 2026) ---------------------------------------------
# A GHUS person corrects a record from the Ecosystem Directory. Form field ->
# column, per record type; nothing outside these lists is ever written.
DIRECTORY_EDIT_TABLES = {"actor": ("actor", "actor_id"), "event": ("event", "event_id"),
                         "person": ("person", "person_id"), "hub": ("hub", "hub_id")}
DIRECTORY_EDIT_COLUMNS = {
    "actor": {"name": "name", "alt_names": "alternate_names", "actor_type": "actor_category",
              "category_type": "category_type", "website": "website", "city": "location_city",
              "state": "state_code", "country_raw": "country", "region": "region_code",
              "description": "description"},
    "event": {k: k for k in ("name", "event_type", "website", "start_date", "end_date",
                             "recurring_pattern", "location", "access_type", "description",
                             "thematic_focus", "expected_attendance", "sponsoring_orgs")},
    "person": {"name": "full_name", "title": "title"},   # ORCID removed (migration 840)
    "hub": {k: k for k in ("name", "official_websites", "primary_city", "state", "country",
                           "description", "strategic_value_summary", "core_topic_strengths",
                           "programs_and_labs_narrative", "talent_narrative",
                           "research_infrastructure_narrative", "industry_integration_narrative",
                           "international_engagement_narrative", "funding_summary",
                           "constraints_summary")},
}
# An organization's descriptive fields live in actor_fact (Architecture V2), not
# in columns: an edit appends a GHUS fact, which the Directory reads first.
DIRECTORY_EDIT_ACTOR_FACTS = ("primary_technical_focus", "technical_approach",
                              "current_activities", "technology_ip_notes", "key_constraints",
                              "funding_summary", "primary_lifecycle_role")
DIRECTORY_EDIT_FACT_TYPE = "ghus_edit"
_DIRECTORY_SHORT = {"name", "full_name", "title", "website", "location_city", "country",
                    "category_type", "event_type", "recurring_pattern", "location",
                    "access_type", "expected_attendance", "primary_city", "state",
                    "primary_lifecycle_role"}
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _directory_columns(session, table: str) -> set[str]:
    return {row[0] for row in session.execute(text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema='public' AND table_name=:t"), {"t": table}).all()}


def _website_domain(url: str | None) -> str | None:
    from urllib.parse import urlparse

    if not url:
        return None
    host = urlparse(url if "//" in url else f"https://{url}").hostname or ""
    host = host.lower().removeprefix("www.")
    return host or None


def _directory_value(session, entity_type: str, column: str, raw) -> object:
    """The value to store for one edited field; ValueError explains a refusal."""
    value = raw if isinstance(raw, list) else " ".join(str(raw or "").split()) \
        if column in _DIRECTORY_SHORT else str(raw or "").strip()
    if column in ("name", "full_name") and not value:
        raise ValueError("the name cannot be empty")
    if column == "alternate_names":
        items = raw if isinstance(raw, list) else str(raw or "").split(",")
        names = [" ".join(str(n).split()) for n in items]
        return [n[:300] for n in dict.fromkeys(n for n in names if n)] or None
    if not value:
        return None
    limit = 300 if column in _DIRECTORY_SHORT else 5000
    if len(value) > limit:
        raise ValueError(f"{column} is at most {limit} characters")
    if column in ("start_date", "end_date", "next_date"):
        if not _ISO_DATE.match(value):
            raise ValueError(f"{column} must be a date (YYYY-MM-DD)")
        datetime.strptime(value, "%Y-%m-%d")
    if entity_type == "actor" and column == "actor_category":
        code = session.execute(text(
            "SELECT category_code FROM actor_category_definition WHERE category_code=:v "
            "OR display_name=:v OR replace(display_name,'Corporate Actor',"
            "'Corporate Organization')=:v"), {"v": value}).scalar()
        if code is None:
            raise ValueError(f"unknown organization category: {value}")
        return code
    if entity_type == "actor" and column == "state_code":
        code = session.execute(text(
            "SELECT state_code FROM region_state WHERE state_code=:v OR state_name=:v"),
            {"v": value}).scalar()
        if code is None:
            raise ValueError(f"unknown US state: {value}")
        return code
    if entity_type == "actor" and column == "region_code":
        code = session.execute(text(
            "SELECT region_code FROM region_definition WHERE region_code=:v OR display_name=:v"),
            {"v": value}).scalar()
        if code is None:
            raise ValueError(f"unknown region: {value}")
        return code
    return value


def _same(a, b) -> bool:
    norm = lambda v: None if v in (None, "", []) else (
        [str(x) for x in v] if isinstance(v, (list, tuple)) else str(v))
    return norm(a) == norm(b)


def record_directory_edit(
    session,
    *,
    entity_type: str,
    entity_id: str,
    changes: dict,
    decided_by: str,
    ghus_notes: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Apply a GHUS person's corrections to one Directory record (10 Nov 2026).

    Only the fields in DIRECTORY_EDIT_COLUMNS / DIRECTORY_EDIT_ACTOR_FACTS can
    change, and only to a valid value (a known category, state or region; a real
    date; a non-empty name). Unchanged fields are skipped. For an organization
    every changed field is also appended to actor_fact as a GHUS fact
    (fact_type 'ghus_edit', creator_class 'ghus_human'), so the history keeps
    who changed what, when and to which value; the descriptive fields live only
    there. Agents never overwrite a GHUS value (gap-fill only, and
    append_actor_fact turns their newer value into a pending update).
    The caller owns the transaction. Returns the changed fields.
    """
    if entity_type not in DIRECTORY_EDIT_TABLES:
        raise ValueError("unsupported record type")
    if not str(decided_by or "").strip():
        raise ValueError("decided_by is required")
    table, key = DIRECTORY_EDIT_TABLES[entity_type]
    entity_id = str(uuid.UUID(str(entity_id)))
    allowed = DIRECTORY_EDIT_COLUMNS[entity_type]
    facts = DIRECTORY_EDIT_ACTOR_FACTS if entity_type == "actor" else ()
    unknown = sorted(set(changes or {}) - set(allowed) - set(facts))
    if unknown:
        raise ValueError(f"these fields cannot be edited here: {', '.join(unknown)}")
    present = _directory_columns(session, table)
    current = session.execute(
        text(f"SELECT * FROM {table} WHERE {key}=CAST(:id AS uuid) FOR UPDATE"),
        {"id": entity_id}).mappings().first()
    if current is None:
        raise ValueError(f"that {entity_type} is not in the database")
    if current.get("merged_into_actor_id"):
        raise ValueError("that record was merged into another organization; edit that one instead")

    columns: dict[str, object] = {}
    for field, raw in (changes or {}).items():
        if field in facts:
            continue
        column = allowed[field]
        if column == "start_date" and column not in present and "next_date" in present:
            column = "next_date"
        if column not in present:
            continue      # a column this database does not have yet: nothing to write
        value = _directory_value(session, entity_type, column, raw)
        if not _same(value, current.get(column)):
            columns[column] = value
    if "website" in columns and "website_domain" in present:
        columns["website_domain"] = _website_domain(columns["website"])

    fact_values: dict[str, object] = {}
    if facts:
        shown = session.execute(text(
            "SELECT DISTINCT ON (fact_key) fact_key, fact_value #>> '{}' AS v FROM actor_fact "
            "WHERE actor_id=CAST(:id AS uuid) AND topic_id IS NULL AND fact_key = ANY(:keys) "
            "AND fact_type IN ('legacy_baseline', :edit) "
            "ORDER BY fact_key, (fact_type = :edit) DESC, created_at DESC"),
            {"id": entity_id, "keys": list(facts), "edit": DIRECTORY_EDIT_FACT_TYPE},
        ).mappings().all()
        before = {r["fact_key"]: r["v"] for r in shown}
        for field in facts:
            if field in (changes or {}):
                value = _directory_value(session, entity_type, field, changes[field])
                if not _same(value, before.get(field)):
                    fact_values[field] = value

    notes_changed, notes_value = False, None
    if ghus_notes is not None and "ghus_notes" in present:
        notes_value = str(ghus_notes).strip() or None
        if notes_value and len(notes_value) > GHUS_NOTES_MAX_LENGTH:
            raise ValueError(f"GHUS notes are at most {GHUS_NOTES_MAX_LENGTH} characters")
        notes_changed = not _same(notes_value, current.get("ghus_notes"))

    changed = (sorted(set(columns) - {"website_domain"}) + sorted(fact_values)
               + (["ghus_notes"] if notes_changed else []))
    if not changed or not live:
        return {"changed": changed, "written": False}

    if columns:
        sets = [f"{c} = :c_{c}" for c in columns]
        if "updated_at" in present:
            sets.append("updated_at = now()")
        params = {f"c_{c}": v for c, v in columns.items()}
        params["id"] = entity_id
        execute_canonical_write(session, text(
            f"UPDATE {table} SET {', '.join(sets)} WHERE {key}=CAST(:id AS uuid)"), params)
    if notes_changed:
        # Migration 530: only a session that declares itself human may change notes.
        session.execute(text("SET LOCAL ghus.actor_is_human = 'on'"))
        execute_canonical_write(session, text(
            f"UPDATE {table} SET ghus_notes = :n WHERE {key}=CAST(:id AS uuid)"),
            {"n": notes_value, "id": entity_id})
    if entity_type == "actor":
        history = {**{c: v for c, v in columns.items() if c != "website_domain"}, **fact_values}
        if history:
            source_id = insert_source(
                session, source_url=None, fetched_at=datetime.now(UTC),
                description=f"Ecosystem Directory edit by {decided_by}",
                source_type="ghus_manual", trust_tier="ghus")
            # creator_class / lifecycle_state arrived with the V2 fact ledger;
            # an older database records the edit without them.
            ledger = {"creator_class", "lifecycle_state"} <= _directory_columns(session, "actor_fact")
            extra_cols = ",creator_class,lifecycle_state" if ledger else ""
            extra_vals = ",'ghus_human','accepted'" if ledger else ""
            for fact_key, value in history.items():
                execute_canonical_write(session, text(
                    "INSERT INTO actor_fact (actor_fact_id,actor_id,topic_id,fact_type,fact_key,"
                    "fact_value,collection_state,layer,source_id,source_origin,confidence,"
                    f"retrieved_at,generated_by{extra_cols}) VALUES ("
                    "CAST(:id AS uuid),CAST(:actor AS uuid),NULL,:type,:key,CAST(:value AS jsonb),"
                    ":state,2,CAST(:source AS uuid),'ghus_manual','high',now(),:by"
                    f"{extra_vals})"),
                    {"id": str(uuid.uuid4()), "actor": entity_id, "type": DIRECTORY_EDIT_FACT_TYPE,
                     "key": fact_key,
                     "value": None if value is None else json.dumps(value, default=str),
                     "state": "not_found" if value is None else "found",
                     "source": source_id, "by": decided_by})
    return {"changed": changed, "written": True}


# --- Record deletion with 30-day retention (GHUS policy, 17 Nov 2026; migration 710) ---------
# Delete: the record is hidden at once (a pending compass.deleted_record row) and kept,
# restorable, for 30 days. Purge, after that: its canonical data and dependents are
# removed under the explicit policy below, inside the one transaction the database
# guards let through (compass.purge_door_open()).
RETENTION_DAYS = 30
DELETABLE = {"actor": ("actor", "actor_id", "name"), "person": ("person", "person_id", "full_name"),
             "event": ("event", "event_id", "name"), "hub": ("hub", "hub_id", "name")}

# What purging does to each table that points at the record: "delete" the record's
# own rows, "detach" (empty the link, keep the row: ledgers, other records, review
# history), or "block" (the purge stops and says why). A link not listed here also
# blocks: a new table is never handled by guesswork.
PURGE_POLICY = {
    "actor": [
        ("actor", "merged_into_actor_id", "block"),             # duplicates merged into it
        ("actor_fact_current_pointer", "actor_id", "delete"),
        ("actor_fact", "actor_id", "delete"),
        ("actor_details", "actor_id", "delete"),                 # 620/621 (merged into the row itself by 790)
        ("actor_capability_fact", "actor_id", "delete"),
        ("actor_category_migration_audit", "actor_id", "delete"),
        ("actor_evaluation", "actor_id", "delete"),
        ("actor_location", "actor_id", "delete"),
        ("review_queue", "actor_id_a", "delete"),
        ("review_queue", "actor_id_b", "delete"),
        ("actor_merge_log", "loser_actor_id", "delete"),
        ("actor_merge_log", "winner_actor_id", "delete"),
        ("actor_person", "actor_id", "delete"),
        ("actor_profile", "actor_id", "delete"),
        ("actor_ranking", "actor_id", "delete"),
        ("actor_ranking", "context_actor_id", "delete"),
        ("actor_relevance", "actor_id", "delete"),
        ("actor_sector", "actor_id", "delete"),
        ("actor_strategic_connection_check", "actor_id", "delete"),
        ("actor_topic", "actor_id", "delete"),
        ("actor_verification_event", "actor_id", "delete"),
        ("hub_actor", "actor_id", "delete"),
        ("hub_assignment_evidence", "actor_id", "delete"),
        ("legacy_migration_record", "actor_id", "delete"),
        ("organization_hierarchy", "parent_actor_id", "delete"),
        ("organization_hierarchy", "child_actor_id", "delete"),
        ("partnership_profile", "actor_id", "delete"),
        ("person_discovery_profile", "actor_id", "delete"),
        ("proposed_hub_member", "family_root_actor_id", "delete"),
        ("proposed_hub_member", "actor_id", "delete"),
        ("collection_request", "actor_id", "detach"),            # runs and their costs stay
        ("event", "host_actor_id", "detach"),                    # the event stays, without host
    ],
    "event": [
        ("event_fact", "event_id", "delete"), ("event_details", "event_id", "delete"),   # 600, 630
        ("event_claim", "event_id", "delete"), ("event_scoring", "event_id", "delete"),
        ("event_sector", "event_id", "delete"), ("event_topic", "event_id", "delete"),
        ("event_review_queue", "candidate_event_id", "detach"),
    ],
    "hub": [
        ("hub_actor", "hub_id", "delete"), ("hub_assignment_evidence", "hub_id", "delete"),
        ("hub_center_review", "hub_id", "delete"), ("hub_funding", "hub_id", "delete"),
        ("hub_sector", "hub_id", "delete"), ("hub_sector_strength", "hub_id", "delete"),
        ("proposed_hub", "final_hub_id", "detach"),
    ],
    "person": [
        ("person_fact", "person_id", "delete"), ("person_details", "person_id", "delete"),  # 600, 630
        ("actor_person", "person_id", "delete"), ("contact_collection_authorization", "person_id", "delete"),
        ("person_change_log", "person_id", "delete"), ("person_discovery_profile", "person_id", "delete"),
        ("person_topic", "person_id", "delete"), ("person_verification_event", "person_id", "delete"),
        ("person_review_queue", "candidate_person_id", "detach"),
    ],
}
# Links that are the same rows as a listed one (a composite key over the same column).
PURGE_SAME_ROWS = {("hub_actor", "hub_id,topic_id")}
# Rows that point at rows being deleted: (parent table, its key) -> [(table, column, action)].
PURGE_CHILDREN = {
    ("actor_fact", "actor_fact_id"): [
        ("actor_fact_current_pointer", "actor_fact_id", "delete"),
        ("canonical_write_audit", "actor_fact_id", "delete"),
        ("fact_corroboration", "actor_fact_id", "delete"),
        ("fact_resolution", "actor_fact_id", "delete"),
        ("fact_resolution", "related_actor_fact_id", "delete"),
    ],
    ("actor_merge_log", "merge_id"): [("review_queue", "merge_id", "detach")],
}


class DeletionError(ValueError):
    """A deletion, restore or purge that cannot be done; the message is safe to show."""


def _exists(session, table: str) -> bool:
    return bool(session.execute(text("SELECT to_regclass(:t) IS NOT NULL"), {"t": f"public.{table}"}).scalar())


def _pending(session, entity_type: str, entity_id: str):
    return session.execute(text(
        "SELECT deletion_id::text, deleted_at, purge_after FROM compass.deleted_record "
        "WHERE entity_type = :t AND entity_id = CAST(:id AS uuid) AND restored_at IS NULL AND purged_at IS NULL"
    ), {"t": entity_type, "id": entity_id}).mappings().first()


def pending_deletion(session, entity_type: str, entity_id: str) -> dict | None:
    """The pending deletion of a record (None when it is not deleted), for the
    writers that must not revive or recreate it."""
    if not bool(session.execute(text("SELECT to_regclass('compass.deleted_record') IS NOT NULL")).scalar()):
        return None
    row = _pending(session, entity_type, entity_id)
    return dict(row) if row else None


def delete_record(session, *, entity_type: str, entity_id: str, deleted_by: str, reason: str | None = None,
                  live: bool = False) -> dict:
    """Hide a record at once and keep it, restorable, for RETENTION_DAYS. Nothing is
    physically deleted and no verification decision changes. The caller owns the
    transaction."""
    if entity_type not in DELETABLE:
        raise DeletionError("Only organizations, people, events and hubs can be deleted.")
    table, key, name_column = DELETABLE[entity_type]
    entity_id = str(uuid.UUID(str(entity_id)))
    clean_reason = " ".join(str(reason or "").split())[:500] or None
    row = session.execute(text(
        f"SELECT to_jsonb(t) AS snapshot, t.{name_column} AS name FROM {table} t "
        f"WHERE t.{key} = CAST(:id AS uuid) FOR UPDATE"), {"id": entity_id}).mappings().first()
    if row is None:
        raise DeletionError(f"That {entity_type} is not in the database.")
    if entity_type == "actor" and (row["snapshot"] or {}).get("merged_into_actor_id"):
        raise DeletionError("That record was merged into another organization; delete that one instead.")
    pending = _pending(session, entity_type, entity_id)
    if pending:
        raise DeletionError(f"Already deleted on {pending['deleted_at']:%b %d, %Y}; it can be restored "
                            "from Pending Deletion (on the Dashboard).")
    links = {}
    for link_table, column, _ in PURGE_POLICY[entity_type]:
        if _exists(session, link_table):
            count = session.execute(text(
                f"SELECT count(*) FROM {link_table} WHERE {column} = CAST(:id AS uuid)"), {"id": entity_id}).scalar()
            if count:
                links[f"{link_table}.{column}"] = int(count)
    if not live:
        return {"written": False, "name": row["name"], "links": links}
    created = session.execute(text("""
        INSERT INTO compass.deleted_record (entity_type, entity_id, name, snapshot, reason, deleted_by, purge_after)
        VALUES (:t, CAST(:id AS uuid), :name, CAST(:snap AS jsonb), :reason, CAST(:by AS uuid),
                now() + make_interval(days => :days))
        RETURNING deletion_id::text, deleted_at, purge_after
    """), {"t": entity_type, "id": entity_id, "name": row["name"] or "(no name)",
           "snap": json.dumps({"row": row["snapshot"], "links": links}, default=str), "reason": clean_reason,
           "by": deleted_by, "days": RETENTION_DAYS}).mappings().first()
    return {"written": True, "deletion_id": created["deletion_id"], "name": row["name"],
            "deleted_at": created["deleted_at"], "purge_after": created["purge_after"], "links": links}


def restore_record(session, *, deletion_id: str, restored_by: str, live: bool = False) -> dict:
    """Bring a deleted record back before its deadline: it reappears with the status,
    ownership, links and history it had (none of them were changed)."""
    deletion_id = str(uuid.UUID(str(deletion_id)))
    row = session.execute(text(
        "SELECT deletion_id::text, entity_type, entity_id::text, name, purge_after, restored_at, purged_at, "
        "purge_after <= now() AS expired FROM compass.deleted_record WHERE deletion_id = CAST(:id AS uuid) "
        "FOR UPDATE"), {"id": deletion_id}).mappings().first()
    if row is None:
        raise DeletionError("Unknown deletion.")
    if row["purged_at"] is not None:
        raise DeletionError("That record was permanently deleted; it can no longer be restored.")
    if row["restored_at"] is not None:
        raise DeletionError("That record was already restored.")
    if row["expired"]:
        raise DeletionError(f"The 30 days ended on {row['purge_after']:%b %d, %Y}; it can no longer be restored.")
    if not live:
        return {"written": False, **{k: row[k] for k in ("entity_type", "entity_id", "name")}}
    session.execute(text(
        "UPDATE compass.deleted_record SET restored_at = now(), restored_by = CAST(:by AS uuid) "
        "WHERE deletion_id = CAST(:id AS uuid)"), {"id": deletion_id, "by": restored_by})
    return {"written": True, "deletion_id": deletion_id,
            **{k: row[k] for k in ("entity_type", "entity_id", "name")}}


def _base_of(session, name: str) -> str:
    """The table a name stands for. Since migration 720 most actor_* names are stand-in
    views over one organization_* table, and foreign keys live on that table; a real
    table (or a name that is not there) stands for itself."""
    base = session.execute(text("""
        SELECT CASE WHEN c.relkind = 'v' THEN (
                   SELECT min(b.relname) FROM pg_rewrite r
                     JOIN pg_depend d ON d.objid = r.oid AND d.classid = 'pg_rewrite'::regclass
                     JOIN pg_class b ON b.oid = d.refobjid AND b.relkind IN ('r', 'p')
                    WHERE r.ev_class = c.oid
                   HAVING count(DISTINCT b.oid) = 1)
               ELSE c.relname END
          FROM pg_class c WHERE c.oid = to_regclass(:t)"""), {"t": f"public.{name}"}).scalar()
    return base or name


def _policy_link(session, table: str, columns: str) -> tuple[str, str]:
    """A foreign key's table and columns in the names this policy uses: an
    organization_* table is read as its actor_* stand-in, and its columns likewise,
    when that stand-in exists. Anything else keeps its own name (and, when the
    policy does not list it, blocks the purge)."""
    stand_in = table.replace("organization", "actor")
    if stand_in == table or _base_of(session, stand_in) != table:
        return table, columns
    names = {r[0] for r in session.execute(text(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = :t"),
        {"t": stand_in}).all()}
    renamed = [c.replace("organization", "actor") for c in columns.split(",")]
    return stand_in, ",".join(r if r in names else c for r, c in zip(renamed, columns.split(",")))


def _unplanned_links(session, entity_type: str) -> list[str]:
    """Foreign keys into the record or its deleted rows that the policy does not cover."""
    table = DELETABLE[entity_type][0]
    covered = {(t, c) for t, c, _ in PURGE_POLICY[entity_type]} | PURGE_SAME_ROWS
    children = {(parent, (t, c)) for (parent, _), rows in PURGE_CHILDREN.items() for t, c, _ in rows}
    deleted_tables = {t for t, _, a in PURGE_POLICY[entity_type] if a == "delete"}
    # Keys live on the real tables; read them back in the policy's own names.
    policy_name = {_base_of(session, t): t for t in [*deleted_tables, table]}
    found = session.execute(text("""
        SELECT ref.relname, src.relname,
               (SELECT string_agg(a.attname, ',' ORDER BY k.ord) FROM unnest(c.conkey) WITH ORDINALITY k(n, ord)
                  JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = k.n)
          FROM pg_constraint c JOIN pg_class src ON src.oid = c.conrelid JOIN pg_class ref ON ref.oid = c.confrelid
          JOIN pg_namespace n ON n.oid = ref.relnamespace
         WHERE c.contype = 'f' AND n.nspname = 'public' AND ref.relname = ANY(:tables)
    """), {"tables": list(policy_name)}).all()
    found = [(policy_name[ref], *_policy_link(session, src, cols)) for ref, src, cols in found]
    missing = []
    for ref, src, cols in found:
        if ref == table and (src, cols) not in covered:
            missing.append(f"{src}.{cols}")
        elif ref != table and src != ref and (ref, (src, cols)) not in children and (src, cols) not in covered:
            missing.append(f"{src}.{cols} → {ref}")
    return sorted(set(missing))


def _purge_rows(session, deletion_id: str, entity_type: str, entity_id: str) -> dict[str, int]:
    """Remove the record and its own rows under PURGE_POLICY; rows changed per table."""
    table, key, _ = DELETABLE[entity_type]
    session.execute(text("SELECT set_config('ghus.permanent_delete', :id, true)"), {"id": deletion_id})
    report: dict[str, int] = {}

    def run(statement: str, label: str) -> None:
        done = session.execute(text(statement), {"id": entity_id}).rowcount
        if done:
            report[label] = report.get(label, 0) + int(done)

    for link_table, column, action in PURGE_POLICY[entity_type]:
        if action == "block" or not _exists(session, link_table):
            continue
        where = f"{column} = CAST(:id AS uuid)"
        if action == "detach":
            run(f"UPDATE {link_table} SET {column} = NULL WHERE {where}", f"{link_table}.{column} (detached)")
            continue
        for (parent, parent_key), rows in PURGE_CHILDREN.items():
            if parent != link_table:
                continue
            for child, child_column, child_action in rows:
                if not _exists(session, child):
                    continue
                child_where = f"{child_column} IN (SELECT {parent_key} FROM {link_table} WHERE {where})"
                if child_action == "detach":
                    run(f"UPDATE {child} SET {child_column} = NULL WHERE {child_where}",
                        f"{child}.{child_column} (detached)")
                else:
                    run(f"DELETE FROM {child} WHERE {child_where}", f"{child}.{child_column}")
        run(f"DELETE FROM {link_table} WHERE {where}", f"{link_table}.{column}")
    run(f"DELETE FROM {table} WHERE {key} = CAST(:id AS uuid)", table)
    session.execute(text("SELECT set_config('ghus.permanent_delete', '', true)"))   # door closed again
    return report


def purge_record(session, *, deletion_id: str, live: bool = False) -> dict:
    """Permanently remove a deleted record whose 30 days are over. Idempotent: an already
    purged, restored or not-yet-due deletion is reported and left alone. The caller owns
    the transaction (one per deletion)."""
    deletion_id = str(uuid.UUID(str(deletion_id)))
    row = session.execute(text(
        "SELECT deletion_id::text, entity_type, entity_id::text, name, snapshot, purge_after, restored_at, "
        "purged_at, purge_after <= now() AS due FROM compass.deleted_record "
        "WHERE deletion_id = CAST(:id AS uuid) FOR UPDATE"), {"id": deletion_id}).mappings().first()
    if row is None:
        raise DeletionError("Unknown deletion.")
    base = {"deletion_id": deletion_id, "entity_type": row["entity_type"], "entity_id": row["entity_id"]}
    if row["purged_at"] is not None:
        return {**base, "outcome": "already_purged"}
    if row["restored_at"] is not None:
        return {**base, "outcome": "restored"}
    if not row["due"]:
        return {**base, "outcome": "not_due", "purge_after": row["purge_after"]}
    entity_type, entity_id = row["entity_type"], row["entity_id"]
    table, key, _ = DELETABLE[entity_type]
    unplanned = _unplanned_links(session, entity_type)
    if unplanned:
        return {**base, "outcome": "blocked",
                "reason": "Links the deletion policy does not cover yet: " + ", ".join(unplanned)}
    blockers = {}
    for link_table, column, action in PURGE_POLICY[entity_type]:
        if action == "block" and _exists(session, link_table):
            count = session.execute(text(
                f"SELECT count(*) FROM {link_table} WHERE {column} = CAST(:id AS uuid)"), {"id": entity_id}).scalar()
            if count:
                blockers[f"{link_table}.{column}"] = int(count)
    if blockers:
        return {**base, "outcome": "blocked",
                "reason": "Other records were merged into it: " + ", ".join(f"{k} ({v})" for k, v in blockers.items())}

    # A dry run performs the very same purge inside a savepoint and rolls it back: its
    # report is exact (rows reached two ways are counted once) and nothing persists.
    savepoint = None if live else session.begin_nested()
    try:
        report = _purge_rows(session, deletion_id, entity_type, entity_id)
    finally:
        if savepoint is not None:
            savepoint.rollback()
    if not live:
        return {**base, "outcome": "would_purge", "rows": report}

    # The minimum kept: what the record was, when and why it went. A person's personal
    # data is not kept.
    snap = row["snapshot"] or {}
    kept = {"entity_type": entity_type, "entity_id": entity_id, "removed_rows": report}
    if entity_type == "person":
        name = "Deleted person"
    else:
        name = row["name"]
        original = snap.get("row") or {}
        kept.update({k: original.get(k) for k in ("website_domain", "website", "country") if original.get(k)})
    session.execute(text(
        "UPDATE compass.deleted_record SET purged_at = now(), purge_report = CAST(:report AS jsonb), "
        "snapshot = CAST(:kept AS jsonb), name = :name WHERE deletion_id = CAST(:id AS uuid)"),
        {"report": json.dumps(report), "kept": json.dumps(kept, default=str), "name": name, "id": deletion_id})
    return {**base, "outcome": "purged", "rows": report}


SECTOR_CODE = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")


def sector_code_for(name: str) -> str:
    """A short code from a sector name: 'Water Technology' -> 'WATER_TECHNOLOGY'."""
    words = [w for w in re.findall(r"[A-Za-z0-9]+", name or "")
             if w.lower() not in {"and", "of", "the", "for"}]
    code = "_".join(w.upper() for w in words[:2])[:20].rstrip("_")
    return code if SECTOR_CODE.match(code or "") else ""


def create_sector(
    session,
    *,
    name: str,
    created_by: str,
    code: str | None = None,
    description: str | None = None,
) -> dict[str, object]:
    """Add a GHUS sector, and its topic, when a real actor fits none of them.

    Topics mirror sectors one-to-one (same code). That is what lets a new
    sector be chosen in Review, requested on the Discovery page and used as a
    hub dimension. Both rows are reference data written only here. A sector
    that already exists (by code or name) is returned, never duplicated.
    """
    name = " ".join(str(name or "").split())
    if not 2 <= len(name) <= 80:
        raise ValueError("a sector name must be 2 to 80 characters")
    if not str(created_by or "").strip():
        raise ValueError("created_by is required: a sector is a GHUS decision")
    explicit = bool(str(code or "").strip())
    code = (code or sector_code_for(name)).strip().upper()
    if not SECTOR_CODE.match(code):
        raise ValueError("a sector code must be 2-20 capital letters, digits or _")
    # The same sector is found by its name first. A code made FROM the name is
    # cut to 20 characters, so two different names can produce the same code
    # ("Water Technology ab12cd" -> WATER_TECHNOLOGY): that is a collision to
    # avoid, never a match. Only a code the caller gave identifies a sector.
    existing = session.execute(text(
        "SELECT sector_id::text AS sector_id, code, name FROM sector "
        "WHERE lower(name) = lower(:name) OR (:explicit AND upper(code) = :code) "
        "ORDER BY (lower(name) = lower(:name)) DESC LIMIT 1"
    ), {"code": code, "name": name, "explicit": explicit}).mappings().first()
    if existing:
        return {**dict(existing), "created": False}
    taken = set(session.execute(text(
        "SELECT upper(code) FROM sector WHERE upper(code) LIKE :prefix"
    ), {"prefix": f"{code[:17]}%"}).scalars())
    if code in taken:
        code = next(f"{code[:17]}_{n}" for n in range(2, 1000) if f"{code[:17]}_{n}" not in taken)
    note = (description or "").strip() or None
    sector_id = execute_canonical_write(
        session,
        text(
            "INSERT INTO sector (code, name, description, is_thematic, active) "
            "VALUES (:code, :name, :description, true, true) RETURNING sector_id::text"
        ),
        {"code": code, "name": name,
         "description": note or f"Added by {created_by} in Review for a discovered actor."},
    ).scalar_one()
    if session.execute(text("SELECT to_regclass('public.topic') IS NOT NULL")).scalar():
        # Before 820 a sector also needed its topic row; after 820 the sector is the topic.
        execute_canonical_write(
            session,
            text(
                "INSERT INTO topic (code, name, description, active) VALUES (:code, :name, "
                ":description, true) ON CONFLICT DO NOTHING"
            ),
            {"code": code, "name": name, "description": note or f"Topic for the {name} sector."},
        )
    return {"sector_id": sector_id, "code": code, "name": name, "created": True}


AGENT_VERIFIER = "discovery-agent"


def record_agent_auto_verification(
    session,
    *,
    actor_id: str,
    topic_id: str | None,
    reason: str,
) -> None:
    """Verify an actor the discovery agent ACCEPTED (score and every gate).

    Decision 2026-10-14: accepted discovery candidates are created Verified.
    The event is labelled ``agent_auto_accept`` and carries the agent's reasons,
    so it can never be mistaken for a person's decision, and a person can still
    reject the actor later in Review. Verify only: an agent never rejects.
    """
    if not str(reason or "").strip():
        raise ValueError("an agent verification must state its reasons")
    execute_canonical_write(
        session,
        text(
            "INSERT INTO actor_verification_event (actor_id,topic_id,decision,decided_by,"
            "decided_at,reason,decision_origin) VALUES (CAST(:actor_id AS uuid),"
            "CAST(:topic_id AS uuid),'verified',:decided_by,now(),:reason,'agent_auto_accept')"
        ),
        {
            "actor_id": actor_id,
            "topic_id": topic_id,
            "decided_by": AGENT_VERIFIER,
            "reason": reason,
        },
    )


def record_import_verification(
    session,
    *,
    actor_id: str,
    topic_id: str | None,
    decided_by: str,
    reason: str,
) -> None:
    """Verify an actor a named GHUS uploader imported, attesting to it (migration 590).

    Decision 2026-10-26: a Data Feed import may create an actor Verified when
    the uploader is named and attests to their authority and the source. The
    event is labelled ``ghus_import``, names the uploader and carries the
    provenance (file, row, attestation) in its reason, so it is never mistaken
    for a reviewer's decision. Verify only. It does not authorize Deep Pull.
    """
    if not str(decided_by or "").strip():
        raise ValueError("an import verification must name its uploader")
    if not str(reason or "").strip():
        raise ValueError("an import verification must state its provenance")
    execute_canonical_write(
        session,
        text(
            "INSERT INTO actor_verification_event (actor_id,topic_id,decision,decided_by,"
            "decided_at,reason,decision_origin) VALUES (CAST(:actor_id AS uuid),"
            "CAST(:topic_id AS uuid),'verified',:decided_by,now(),:reason,'ghus_import')"
        ),
        {"actor_id": actor_id, "topic_id": topic_id, "decided_by": str(decided_by).strip(),
         "reason": str(reason).strip()},
    )


def record_category_review_decision(
    session,
    *,
    review_item_id: str,
    actor_category: str,
    decided_by: str,
    reason: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Resolve one pending category_doubt review with a GHUS-chosen category.

    A true aggregate (a bucket of organizations) is not resolved here: its
    disposition is a separate GHUS decision. Dry-run is the default.
    """
    from agents.common.actor_classification import load_category_catalog

    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    category = str(actor_category or "").strip()
    if category not in load_category_catalog().by_code:
        raise ValueError(f"unknown actor category {category!r}")
    item = session.execute(
        text(
            "SELECT r.review_item_id::text AS review_item_id,r.entity_id::text AS actor_id,"
            "r.status,r.payload,a.actor_category AS current_category "
            "FROM review_item r JOIN actor a ON a.actor_id=r.entity_id "
            "WHERE r.review_item_id=CAST(:id AS uuid) AND r.review_kind='category_doubt' "
            "AND r.entity_type='actor' FOR UPDATE OF r"
        ),
        {"id": review_item_id},
    ).mappings().first()
    if item is None:
        raise ValueError("category review item not found")
    payload = item["payload"] if isinstance(item["payload"], dict) else json.loads(item["payload"] or "{}")
    if payload.get("proposal") == "category_type":
        raise ValueError("a proposed category type is decided with record_category_type_decision")
    if payload.get("is_true_aggregate"):
        raise ValueError("a true aggregate needs a GHUS disposition, not a category")
    outcome = {
        "review_item_id": item["review_item_id"],
        "actor_id": item["actor_id"],
        "actor_category": category,
        "previous_category": item["current_category"],
    }
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    if not live:
        return {**outcome, "action": "would_resolve"}
    execute_canonical_write(session, text(
        "UPDATE actor SET actor_category=:category,category_needs_review=false,"
        "category_type=CASE WHEN actor_category IS DISTINCT FROM :category THEN NULL "
        "ELSE category_type END,"
        "category_note=:note,updated_at=now() WHERE actor_id=CAST(:actor AS uuid)"
    ), {"category": category, "actor": item["actor_id"],
        "note": str(reason or "").strip() or f"Category confirmed by GHUS review ({reviewer})."})
    execute_canonical_write(session, text(
        "INSERT INTO review_item_decision(review_item_decision_id,review_item_id,decision,"
        "decided_by,reason,decided_at) VALUES (CAST(:id AS uuid),CAST(:item AS uuid),'resolve',"
        ":by,:reason,now())"
    ), {"id": str(uuid.uuid4()), "item": item["review_item_id"], "by": reviewer,
        "reason": f"actor_category={category}" + (f"; {reason}" if reason else "")})
    execute_canonical_write(session, text(
        "UPDATE review_item SET status='resolved' WHERE review_item_id=CAST(:item AS uuid)"
    ), {"item": item["review_item_id"]})
    return {**outcome, "action": "resolved"}


def _pending_review_item(session, review_item_id: str, kinds: tuple[str, ...]):
    item = session.execute(
        text(
            "SELECT review_item_id::text AS review_item_id,review_kind,entity_type,"
            "entity_id::text AS entity_id,candidate_entity_id::text AS candidate_entity_id,"
            "status,payload FROM review_item WHERE review_item_id=CAST(:id AS uuid) "
            "AND review_kind = ANY(CAST(:kinds AS text[])) FOR UPDATE"
        ),
        {"id": review_item_id, "kinds": list(kinds)},
    ).mappings().first()
    if item is None:
        raise ValueError("review item not found for this decision")
    payload = item["payload"] if isinstance(item["payload"], dict) else json.loads(item["payload"] or "{}")
    return dict(item), payload


def _close_review_item(session, review_item_id: str, *, decision: str, status: str,
                       decided_by: str, reason: str) -> None:
    execute_canonical_write(session, text(
        "INSERT INTO review_item_decision(review_item_decision_id,review_item_id,decision,"
        "decided_by,reason,decided_at) VALUES (CAST(:id AS uuid),CAST(:item AS uuid),:decision,"
        ":by,:reason,now())"
    ), {"id": str(uuid.uuid4()), "item": review_item_id, "decision": decision,
        "by": decided_by, "reason": reason})
    execute_canonical_write(session, text(
        "UPDATE review_item SET status=:status WHERE review_item_id=CAST(:item AS uuid)"
    ), {"status": status, "item": review_item_id})


def record_actor_verification_review_decision(
    session,
    *,
    review_item_id: str,
    decided_by: str,
    verified: bool,
    rejection_reason: str | None = None,
    notes: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Record the GHUS verify/reject decision behind a ``verify_actor`` review.

    The actor's status is projected from the appended verification event, never
    written directly. A verification is topic-scoped: it authorizes Deep Pull for
    that actor and topic only.
    """
    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    if not verified and not str(rejection_reason or "").strip():
        raise ValueError("rejecting an actor requires a rejection reason")
    item, _payload = _pending_review_item(session, review_item_id, ("verify_actor",))
    topic_id = session.execute(text(
        "SELECT topic_id::text FROM review_item WHERE review_item_id=CAST(:id AS uuid)"
    ), {"id": review_item_id}).scalar()
    outcome: dict[str, object] = {
        "review_item_id": review_item_id,
        "actor_id": item["entity_id"],
        "topic_id": topic_id,
        "decision": "verified" if verified else "rejected",
    }
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    if not live:
        return {**outcome, "action": "would_decide"}
    record_verification_decision(
        session,
        entity_type="actor",
        entity_ids=[str(item["entity_id"])],
        decision="verified" if verified else "rejected",
        decided_by=reviewer,
        notes=notes,
        rejection_reason=str(rejection_reason).strip() if not verified else None,
        topic_id=topic_id,
    )
    _close_review_item(
        session, review_item_id,
        decision="approve" if verified else "reject",
        status="approved" if verified else "rejected",
        decided_by=reviewer,
        reason=("verified for this topic" if verified else f"rejected: {rejection_reason}")
        + (f"; {notes}" if notes else ""),
    )
    return {**outcome, "action": "decided"}


FACT_REVIEW_KINDS = ("fact_conflict", "pending_update")


def record_fact_review_decision(
    session,
    *,
    review_item_id: str,
    decided_by: str,
    accept: bool,
    keep_both: bool = False,
    notes: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """GHUS decides a fact conflict or a pending update raised by ``append_actor_fact``.

    ``accept`` makes the proposed fact current: the current fact is resolved
    ``superseded`` and the pointer moves. Otherwise the proposed fact is
    resolved ``rejected`` and the current one stands. Both facts stay in the
    ledger; nothing is deleted. If the current value changed after the review
    item was raised, accepting is refused rather than overwriting the newer value.

    ``keep_both`` exists only where the model holds several valid values: a
    box has one current value, but an actor may have several locations. The
    current location stays current; the proposed one is kept as an accepted
    fact with its source, once the gazetteer places it, and the actor is marked
    as having several locations (820: there is no separate location table).
    """
    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    item, payload = _pending_review_item(session, review_item_id, FACT_REVIEW_KINDS)
    if item.get("entity_type") in RECORD_FIELD_TYPES:
        if keep_both:
            raise ValueError("keep both applies only to an organization's locations")
        return _decide_record_field(session, item=item, payload=payload,
                                    review_item_id=review_item_id, reviewer=reviewer,
                                    accept=accept, notes=notes, live=live)
    new_id = str(payload.get("new_fact_id") or "")
    current_id = str(payload.get("current_fact_id") or "")
    if payload.get("field_key") == DESCRIPTION_KEY and new_id:
        # A proposed description (propose_description): the actor's own column.
        if keep_both:
            raise ValueError("an organization has one description: use the new one or keep it")
        outcome = {"review_item_id": review_item_id, "actor_id": item["entity_id"],
                   "field_key": DESCRIPTION_KEY, "new_fact_id": new_id, "current_fact_id": None,
                   "decision": "use_new_value" if accept else "keep_current_value"}
        if item["status"] != "pending":
            return {**outcome, "action": "already_resolved"}
        return _decide_description(session, item=item, payload=payload,
                                   review_item_id=review_item_id, reviewer=reviewer,
                                   accept=accept, notes=notes, outcome=outcome, live=live)
    if not new_id or (not current_id and not payload.get("disagreement")):
        raise ValueError("this review item does not name the two facts it compares")
    if keep_both and accept:
        raise ValueError("choose one: use the new value, keep the current one, or keep both")
    outcome: dict[str, object] = {
        "review_item_id": review_item_id, "actor_id": item["entity_id"],
        "field_key": payload.get("field_key"), "new_fact_id": new_id,
        "current_fact_id": current_id,
        "decision": ("keep_both" if keep_both else
                     "use_new_value" if accept else "keep_current_value"),
    }
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    fact = session.execute(text(
        "SELECT actor_id::text AS actor_id, topic_id::text AS topic_id, fact_key, "
        "fact_value, source_id::text AS source_id "
        "FROM actor_fact WHERE actor_fact_id=CAST(:id AS uuid)"
    ), {"id": new_id}).mappings().first()
    if fact is None:
        raise ValueError("the proposed fact no longer exists")
    if keep_both and (str(fact["actor_id"]) != str(item["entity_id"])
                      or fact["fact_key"] != payload.get("field_key", fact["fact_key"])):
        raise ValueError("the proposed fact does not belong to this review item")
    pointer = session.execute(text(
        "SELECT actor_fact_id::text FROM actor_fact_current_pointer WHERE "
        "actor_id=CAST(:a AS uuid) AND topic_id=CAST(:t AS uuid) AND fact_key=:k FOR UPDATE"
    ), {"a": fact["actor_id"], "t": fact["topic_id"], "k": fact["fact_key"]}).scalar()
    if (accept or keep_both) and (pointer or None) != (current_id or None):
        raise ValueError("the current value changed after this review was raised; "
                         "check the actor again before replacing it")
    if keep_both and not current_id:
        raise ValueError("there is no current value to keep beside the new one")
    if keep_both:
        return _keep_both_locations(session, item=item, fact=fact, outcome=outcome,
                                    review_item_id=review_item_id, current_id=current_id,
                                    reviewer=reviewer, notes=notes, live=live)
    if not live:
        return {**outcome, "action": "would_decide"}
    reason = ("GHUS review: use the new value" if accept else
              "GHUS review: keep the current value") + (f"; {notes}" if notes else "")
    if accept and not current_id:
        # A value the pages disputed, for a box that was empty: it becomes current.
        _append_fact_resolution(session, new_id, "accepted", None, reviewer, reason)
        execute_canonical_write(session, text(
            "INSERT INTO actor_fact_current_pointer(actor_id,topic_id,fact_key,actor_fact_id) "
            "VALUES(CAST(:a AS uuid),CAST(:t AS uuid),:k,CAST(:fact AS uuid))"
        ), {"fact": new_id, "a": fact["actor_id"], "t": fact["topic_id"], "k": fact["fact_key"]})
    elif accept:
        _append_fact_resolution(session, current_id, "superseded", new_id, reviewer, reason)
        _append_fact_resolution(session, new_id, "accepted", current_id, reviewer, reason)
        execute_canonical_write(session, text(
            "UPDATE actor_fact_current_pointer SET actor_fact_id=CAST(:fact AS uuid),"
            "changed_at=now() WHERE actor_id=CAST(:a AS uuid) AND topic_id=CAST(:t AS uuid) "
            "AND fact_key=:k"
        ), {"fact": new_id, "a": fact["actor_id"], "t": fact["topic_id"], "k": fact["fact_key"]})
    else:
        _append_fact_resolution(session, new_id, "rejected", current_id or None, reviewer, reason)
    _close_review_item(session, review_item_id, decision="approve" if accept else "reject",
                       status="approved" if accept else "rejected", decided_by=reviewer,
                       reason=reason)
    return {**outcome, "action": "decided"}


# ---------------------------------------------------------------- events and people
# Complete and Update (GHUS, 7 Dec 2026): what it could not settle for an event or a
# person - pages that disagree, a value read with low confidence or from pages not
# established as the record, a correction of a name or a date, a value GHUS set -
# was kept only in the import's report, where no one decided it. Each now goes to
# Review as a fact_conflict (or a pending_update for a GHUS value): one item per
# value found, with its page and quote. Nothing is written until a person chooses.
RECORD_FIELD_SOURCE = "complete_and_update"
RECORD_FIELD_TYPES = ("event", "person")
# A field the record holds in its own column is set there (record_directory_edit);
# every field is also kept as a sourced fact (event_fact / person_fact), as imports do.
RECORD_FIELD_COLUMNS = {"event": {k: k for k in DIRECTORY_EDIT_COLUMNS["event"]},
                        "person": {"name": "name", "role": "title"}}
_RECORD_FIELD_ACTIONS = {"conflict": "fact_conflict", "protected": "pending_update"}


def _record_field_options(change: dict) -> list[dict]:
    """The values a change proposes, each with the page and the quote that state it."""
    proposed = change.get("proposed")
    if isinstance(proposed, list) and proposed and all(
            isinstance(p, dict) and "value" in p for p in proposed):
        raw = proposed                 # pages that disagree: each value with its own page
    else:
        raw = [{"value": proposed, "source_url": change.get("source_url"),
                "quote": change.get("quote")}]
    out, seen = [], set()
    for option in raw:
        url = str(option.get("source_url") or "").strip()
        value = option.get("value")
        key = json.dumps(value, sort_keys=True, default=str)
        if value in (None, "", [], {}) or not url.startswith(("http://", "https://")) or key in seen:
            continue                   # nothing to decide without a value and its page
        seen.add(key)
        out.append({"value": value, "source_url": url,
                    "quote": str(option.get("quote") or "")[:600]})
    return out[:3]


def raise_record_field_reviews(
    session,
    *,
    entity_type: str,
    entity_id: str,
    changes: list[dict],
    run_id: str | None = None,
    identity: dict | None = None,
    live: bool = False,
) -> list[dict[str, object]]:
    """Raise in Review what Complete and Update proposed but did not write for one
    stored event or person (its report's ``conflict`` and ``protected`` fields).

    One pending item per value found; the same value already pending for the same
    field is not raised twice. The caller owns the transaction.
    """
    if entity_type not in RECORD_FIELD_TYPES:
        raise ValueError("entity_type must be event or person")
    entity_id = str(uuid.UUID(str(entity_id)))
    raised: list[dict[str, object]] = []
    for change in changes or []:
        kind = _RECORD_FIELD_ACTIONS.get(str(change.get("action") or ""))
        field = str(change.get("field") or "").strip()
        if kind is None or not field:
            continue
        options = _record_field_options(change)
        for number, option in enumerate(options, start=1):
            value = json.dumps(option["value"], sort_keys=True, default=str)
            pending = session.execute(text(
                "SELECT review_item_id::text FROM review_item WHERE status='pending' "
                "AND entity_type=:type AND entity_id=CAST(:id AS uuid) AND review_kind=:kind "
                "AND payload->>'source'=:source AND payload->>'field_key'=:field "
                "AND payload->'proposed_value'=CAST(:value AS jsonb) LIMIT 1"),
                {"type": entity_type, "id": entity_id, "kind": kind,
                 "source": RECORD_FIELD_SOURCE, "field": field, "value": value}).scalar()
            if pending:
                raised.append({"field_key": field, "action": "already_pending",
                               "review_item_id": pending})
                continue
            if not live:
                raised.append({"field_key": field, "action": "would_raise"})
                continue
            item_id = str(uuid.uuid4())
            payload = {
                "source": RECORD_FIELD_SOURCE, "run_id": run_id, "field_key": field,
                "current_value": change.get("previous"),
                "current_from": change.get("previous_from"),
                "proposed_value": option["value"], "source_url": option["source_url"],
                "quote": option["quote"], "note": change.get("note"),
                "option": number, "options": len(options),
                "identity": dict(identity or {}) or None,
            }
            execute_canonical_write(session, text(
                "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,"
                "priority,payload,status) VALUES(CAST(:id AS uuid),:kind,:type,"
                "CAST(:entity AS uuid),'normal',CAST(:payload AS jsonb),'pending')"
            ), {"id": item_id, "kind": kind, "type": entity_type, "entity": entity_id,
                "payload": json.dumps(payload, sort_keys=True, default=str)})
            raised.append({"field_key": field, "action": "raised", "review_item_id": item_id})
    return raised


def _decide_record_field(session, *, item, payload, review_item_id, reviewer, accept, notes,
                         live) -> dict[str, object]:
    """Use the value an event or person item proposes, or keep the record's own.

    Using it sets the record's column where it has one and keeps the value as a
    GHUS-decided fact with its page; the other values found for the same field
    by the same import are then closed. Keeping the current value writes nothing.
    """
    entity_type, entity_id = item["entity_type"], item["entity_id"]
    field = str(payload.get("field_key") or "")
    outcome: dict[str, object] = {
        "review_item_id": review_item_id, "entity_type": entity_type, "entity_id": entity_id,
        "field_key": field, "decision": "use_new_value" if accept else "keep_current_value"}
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    value = payload.get("proposed_value")
    url = str(payload.get("source_url") or "")
    if accept and (value in (None, "", [], {}) or not url.startswith(("http://", "https://"))):
        raise ValueError("this review item has no value with its page to use")
    if not live:
        return {**outcome, "action": "would_decide"}
    reason = ("GHUS review: use the value found" if accept else
              "GHUS review: keep the current value") + (f"; {notes}" if notes else "")
    if accept:
        column = RECORD_FIELD_COLUMNS[entity_type].get(field)
        if column:
            record_directory_edit(session, entity_type=entity_type, entity_id=entity_id,
                                  changes={column: value}, decided_by=reviewer, live=True)
        append_entity_fact(session, entity_type=entity_type, entity_id=entity_id,
                           fact_key=field, value=value, source_url=url,
                           date_read=datetime.now(UTC), confidence="high",
                           created_by=f"ghus:{reviewer}"[:120], live=True,
                           human_decision=True)
        others = session.execute(text(
            "SELECT review_item_id::text FROM review_item WHERE status='pending' "
            "AND entity_type=:type AND entity_id=CAST(:id AS uuid) "
            "AND review_kind = ANY(CAST(:kinds AS text[])) AND payload->>'source'=:source "
            "AND payload->>'field_key'=:field AND review_item_id<>CAST(:item AS uuid)"),
            {"type": entity_type, "id": entity_id, "kinds": list(FACT_REVIEW_KINDS),
             "source": RECORD_FIELD_SOURCE, "field": field, "item": review_item_id}).scalars().all()
        for other in others:
            _close_review_item(session, other, decision="reject", status="rejected",
                               decided_by=reviewer,
                               reason="GHUS review: another value was used for this field")
        outcome["value"], outcome["closed_alternatives"] = value, len(others)
    _close_review_item(session, review_item_id, decision="approve" if accept else "reject",
                       status="approved" if accept else "rejected", decided_by=reviewer,
                       reason=reason)
    return {**outcome, "action": "decided"}


def _keep_both_locations(session, *, item, fact, outcome, review_item_id, current_id,
                         reviewer, notes, live):
    """Keep the current location and add the proposed one as an additional location."""
    from agents.common.geography import default_gazetteer, normalize_state

    if fact["fact_key"] != "location":
        raise ValueError("keep both applies only to locations: every other box holds one "
                         "current value")
    if not fact.get("source_id"):
        raise ValueError("an additional location requires a source")
    value = fact["fact_value"]
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = {}
    value = value if isinstance(value, dict) else {}
    country = str(value.get("country") or "US").strip()
    if country.casefold() not in {"us", "usa", "united states", "united states of america"}:
        raise ValueError("an additional location outside the US cannot be placed yet; "
                         "keep the current value or use the new one")
    state = normalize_state(value.get("state") or value.get("state_code"))
    place = default_gazetteer().lookup(value.get("city"), state, "US")
    if not place.found:
        raise ValueError(f"the proposed location could not be placed: {place.reason}")
    located = {"city": place.city, "state_code": place.state_code,
               "region_code": place.region_code, "latitude": place.latitude,
               "longitude": place.longitude}
    # Serialize separate review items for the same actor before checking duplicates.
    actor = session.execute(text("SELECT actor_id FROM actor WHERE actor_id=CAST(:a AS uuid) FOR UPDATE"),
                            {"a": item["entity_id"]}).first()
    if actor is None:
        raise ValueError("the actor no longer exists")
    # The current location is the actor's own city and state.
    already = session.execute(text(
        "SELECT 1 FROM actor WHERE actor_id=CAST(:a AS uuid) "
        "AND lower(COALESCE(to_jsonb(actor)->>'city', '')) = lower(:city) "
        "AND state_code IS NOT DISTINCT FROM :state"
    ), {"a": item["entity_id"], "city": place.city, "state": place.state_code}).first()
    if not live:
        return {**outcome, "action": "would_decide", "added_location": located,
                "location_already_listed": already is not None}
    if _has_column(session, "actor", "is_multi_location"):
        updated = execute_canonical_write(session, text(
            "UPDATE actor SET is_multi_location=true, updated_at=now() "
            "WHERE actor_id=CAST(:a AS uuid)"), {"a": item["entity_id"]})
        if updated.rowcount != 1:
            raise ValueError("the actor location flag was not written")
    reason = ("GHUS review: keep both; the proposed location is added as an additional "
              "location and the current one stays current") + (f"; {notes}" if notes else "")
    _append_fact_resolution(session, str(outcome["new_fact_id"]), "accepted", current_id,
                            reviewer, reason)
    _close_review_item(session, review_item_id, decision="approve", status="approved",
                       decided_by=reviewer, reason=reason)
    return {**outcome, "action": "decided", "added_location": located,
            "location_already_listed": already is not None}


def propose_actor_relationship(
    session,
    *,
    subject_actor_id: str,
    object_actor_id: str,
    relationship_type: str,
    source_url: str,
    topic_id: str | None = None,
    request_id: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Ask GHUS to confirm a relationship an actor update read on a page.

    Raises a ``relationship_review`` item; the edge itself is written only when
    a person approves it (``record_relationship_review_decision``). Not raised
    twice: an existing edge or a pending proposal for the same pair and type is
    reported instead.
    """
    validate_entity_edge(EntityEdgeRequest(
        subject_type="actor", subject_id=subject_actor_id, relationship_type=relationship_type,
        object_type="actor", object_id=object_actor_id,
        source_id="00000000-0000-0000-0000-000000000000", confidence="medium"))
    pair = {"subject": subject_actor_id, "object": object_actor_id, "type": relationship_type}
    linked = session.execute(text(
        "SELECT count(*) FROM entity_edge WHERE subject_type='actor' AND object_type='actor' "
        "AND subject_id=CAST(:subject AS uuid) AND object_id=CAST(:object AS uuid) "
        "AND relationship_type=:type"), pair).scalar()
    if linked:
        return {"action": "already_linked"}
    pending = session.execute(text(
        "SELECT review_item_id::text FROM review_item WHERE review_kind='relationship_review' "
        "AND status='pending' AND payload->>'subject_actor_id'=:subject "
        "AND payload->>'object_actor_id'=:object "
        "AND payload->>'proposed_relationship_type'=:type LIMIT 1"), pair).scalar()
    if pending:
        return {"action": "already_proposed", "review_item_id": pending}
    if not live:
        return {"action": "would_propose"}
    review_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,"
        "candidate_entity_id,topic_id,priority,payload,status) VALUES(CAST(:id AS uuid),"
        "'relationship_review','actor',CAST(:subject AS uuid),CAST(:object AS uuid),"
        "CAST(:topic AS uuid),'normal',CAST(:payload AS jsonb),'pending')"
    ), {"id": review_id, "subject": subject_actor_id, "object": object_actor_id,
        "topic": topic_id, "payload": json.dumps({
            "subject_actor_id": subject_actor_id, "object_actor_id": object_actor_id,
            "proposed_relationship_type": relationship_type, "source_url": source_url,
            "origin": "actor_update", "request_id": request_id}, sort_keys=True)})
    return {"action": "proposed", "review_item_id": review_id}


def propose_hub_membership(
    session,
    *,
    actor_id: str,
    hub_id: str,
    distance_miles: float | None,
    radius_miles: float,
    sector_code: str | None,
    topic_id: str | None = None,
    request_id: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Ask GHUS to confirm that an unassigned actor now fits a hub.

    A ``hub_assignment`` item marked as a membership proposal; the membership
    is written only on acceptance (``record_hub_membership_decision``).
    """
    member = session.execute(text(
        "SELECT count(*) FROM hub_actor WHERE hub_id=CAST(:hub AS uuid) "
        "AND actor_id=CAST(:actor AS uuid)"), {"hub": hub_id, "actor": actor_id}).scalar()
    if member:
        return {"action": "already_member"}
    pending = session.execute(text(
        "SELECT review_item_id::text FROM review_item WHERE review_kind='hub_assignment' "
        "AND status='pending' AND entity_id=CAST(:actor AS uuid) "
        "AND payload->>'proposed_hub_id'=:hub LIMIT 1"), {"hub": hub_id, "actor": actor_id}).scalar()
    if pending:
        return {"action": "already_proposed", "review_item_id": pending}
    if not live:
        return {"action": "would_propose"}
    review_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,topic_id,"
        "priority,payload,status) VALUES(CAST(:id AS uuid),'hub_assignment','actor',"
        "CAST(:actor AS uuid),CAST(:topic AS uuid),'normal',CAST(:payload AS jsonb),'pending')"
    ), {"id": review_id, "actor": actor_id, "topic": topic_id, "payload": json.dumps({
        "proposal": "membership", "proposed_hub_id": hub_id, "hub_ids": [hub_id],
        "canonical_outcome": "assigned", "issue": "newly_eligible",
        "deterministic_evidence": {"sector_code": sector_code, "distance_miles": distance_miles,
                                   "radius_miles": radius_miles},
        "origin": "actor_update", "request_id": request_id}, sort_keys=True, default=str)})
    return {"action": "proposed", "review_item_id": review_id}


def record_hub_membership_decision(
    session,
    *,
    review_item_id: str,
    decided_by: str,
    accept: bool,
    notes: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """GHUS accepts or refuses a proposed hub membership. Nothing is ever removed."""
    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    item, payload = _pending_review_item(session, review_item_id, ("hub_assignment",))
    if payload.get("proposal") != "membership" or not payload.get("proposed_hub_id"):
        raise ValueError("this hub review is not a membership proposal")
    hub_id = str(payload["proposed_hub_id"])
    outcome: dict[str, object] = {"review_item_id": review_item_id, "hub_id": hub_id,
                                  "actor_id": item["entity_id"],
                                  "decision": "accepted" if accept else "refused"}
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    if not live:
        return {**outcome, "action": "would_decide"}
    reason = (("membership accepted" if accept else "membership refused")
              + (f"; {notes}" if notes else ""))
    if accept:
        hub_topic = session.execute(text(
            "SELECT topic_id::text FROM hub WHERE hub_id=CAST(:hub AS uuid)"),
            {"hub": hub_id}).scalar()
        source_id = insert_source(session, source_url=None, fetched_at=None,
                                  description=f"GHUS-accepted hub membership ({reviewer})",
                                  source_type="ghus_review", trust_tier="verified")
        evidence = payload.get("deterministic_evidence") or {}
        distance = evidence.get("distance_miles")
        execute_canonical_write(session, text(
            "INSERT INTO hub_actor (hub_id,actor_id,relationship_type,is_primary,topic_id,"
            "distance_miles,assignment_outcome,outside_radius,overlap_flag,source_id) VALUES "
            "(CAST(:hub AS uuid),CAST(:actor AS uuid),'reviewed_assignment',FALSE,"
            "CAST(:topic AS uuid),:distance,'assigned',CAST(:outside AS boolean),FALSE,"
            "CAST(:source AS uuid)) ON CONFLICT (hub_id,actor_id) DO NOTHING"
        ), {"hub": hub_id, "actor": item["entity_id"], "topic": hub_topic,
            "distance": distance, "outside": None if distance is None else False,
            "source": source_id})
    _close_review_item(session, review_item_id, decision="approve" if accept else "reject",
                       status="approved" if accept else "rejected", decided_by=reviewer,
                       reason=reason)
    return {**outcome, "action": "decided"}


CATEGORY_TYPE_PROPOSAL = "category_type"


ACTOR_SECTOR_STRENGTHS = ("strong", "moderate")


def link_actor_sector(
    session,
    *,
    actor_id: str,
    sector_code: str,
    source_id: str | None,
    reason: str,
    match_strength: str = "moderate",
    primary: bool = False,
    live: bool = False,
) -> dict[str, object]:
    """Link an existing actor to a sector, with the evidence that supports it.

    The approved path for a sector added after admission (Phase 1 records were
    migrated with none, and updates refuse an actor without one). An existing
    link is never changed, and ``primary`` is honoured only while the actor has
    no primary sector, so a reviewer's earlier choice always stands.
    """
    if match_strength not in ACTOR_SECTOR_STRENGTHS:
        raise ValueError("match_strength must be strong or moderate")
    reason = " ".join(str(reason or "").split())
    if not reason:
        raise ValueError("a sector link needs its reason")
    code = str(sector_code or "").strip().upper()
    sector_id = session.execute(text(
        "SELECT sector_id::text FROM sector WHERE active AND code=:code"), {"code": code}).scalar()
    if sector_id is None:
        raise ValueError(f"no active sector {code!r}")
    state = session.execute(text(
        "SELECT EXISTS(SELECT 1 FROM actor WHERE actor_id=CAST(:actor AS uuid)) AS actor, "
        "EXISTS(SELECT 1 FROM actor_sector WHERE actor_id=CAST(:actor AS uuid) "
        "AND sector_id=CAST(:sector AS uuid)) AS linked, "
        "EXISTS(SELECT 1 FROM actor_sector WHERE actor_id=CAST(:actor AS uuid) AND is_primary) "
        "AS has_primary"), {"actor": actor_id, "sector": sector_id}).mappings().one()
    if not state["actor"]:
        raise ValueError("actor not found")
    if state["linked"]:
        return {"action": "already_linked", "sector": code}
    primary = bool(primary) and not state["has_primary"]
    if not live:
        return {"action": "would_link", "sector": code, "primary": primary}
    if not source_id:
        raise ValueError("a live sector link needs its source")
    execute_canonical_write(session, text(
        "INSERT INTO actor_sector (actor_id,sector_id,source_id,match_strength,match_reason,"
        "is_primary) VALUES (CAST(:actor AS uuid),CAST(:sector AS uuid),CAST(:source AS uuid),"
        ":strength,:reason,:primary) ON CONFLICT DO NOTHING"
    ), {"actor": actor_id, "sector": sector_id, "source": source_id, "strength": match_strength,
        "reason": reason[:1000], "primary": primary})
    return {"action": "linked", "sector": code, "primary": primary}


def propose_category_type(
    session,
    *,
    actor_id: str,
    actor_category: str,
    category_type: str,
    category_note: str | None,
    main_job: str,
    source_url: str | None,
    topic_id: str | None = None,
    request_id: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Ask GHUS to confirm a category type an actor update read for an untyped actor.

    A ``category_doubt`` item marked as a type proposal; the type is written
    only on acceptance (``record_category_type_decision``). Raised only while
    the actor still has no type in the same category, and never twice.
    """
    from agents.common.actor_classification import (
        ActorClassification,
        ClassificationEvidence,
        needs_category_type,
        validate_actor_classification,
    )

    proposal = validate_actor_classification(ActorClassification(
        actor_category=actor_category, category_type=category_type,
        category_note=category_note, category_needs_review=False,
        evidence=ClassificationEvidence(main_job=main_job)))
    actor = session.execute(text(
        "SELECT actor_category, category_type FROM actor WHERE actor_id=CAST(:actor AS uuid)"),
        {"actor": actor_id}).mappings().first()
    if actor is None:
        raise ValueError("actor not found")
    if actor["actor_category"] != proposal.actor_category:
        return {"action": "category_changed"}
    if not needs_category_type(actor["category_type"]):
        return {"action": "already_typed"}
    pending = session.execute(text(
        "SELECT review_item_id::text FROM review_item WHERE review_kind='category_doubt' "
        "AND status='pending' AND entity_id=CAST(:actor AS uuid) "
        "AND payload->>'proposal'=:proposal LIMIT 1"),
        {"actor": actor_id, "proposal": CATEGORY_TYPE_PROPOSAL}).scalar()
    if pending:
        return {"action": "already_proposed", "review_item_id": pending}
    if not live:
        return {"action": "would_propose"}
    review_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,topic_id,"
        "priority,payload,status) VALUES(CAST(:id AS uuid),'category_doubt','actor',"
        "CAST(:actor AS uuid),CAST(:topic AS uuid),'normal',CAST(:payload AS jsonb),'pending')"
    ), {"id": review_id, "actor": actor_id, "topic": topic_id, "payload": json.dumps({
        "proposal": CATEGORY_TYPE_PROPOSAL, "issue": "category_type_missing",
        "actor_category": proposal.actor_category,
        "proposed_category_type": proposal.category_type,
        "category_note": proposal.category_note, "main_job": proposal.evidence.main_job,
        "source_url": source_url, "origin": "actor_update", "request_id": request_id},
        sort_keys=True)})
    return {"action": "proposed", "review_item_id": review_id}


CATEGORY_CHANGE_PROPOSAL = "category_change"


def propose_category_change(
    session,
    *,
    actor_id: str,
    proposed_category: str,
    proposed_category_type: str | None,
    reason: str,
    quote: str | None,
    source_url: str | None,
    fields: dict | None = None,
    topic_id: str | None = None,
    request_id: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Ask GHUS whether an actor's recorded category is wrong (Complete and Update,
    8 Dec 2026: "validate existing Category and Category Type against the approved
    taxonomy").

    A ``category_doubt`` item: nothing about the actor changes here. A person decides
    the category in Review (``record_category_review_decision``); ``actor_category`` in
    the item is the proposed one, so the choice starts from it. The proposed category's
    own boxes read in the same run travel with it (``fields``), never written. Raised
    once per proposed category; never when the actor already has that category.
    """
    from agents.common.actor_classification import load_category_catalog

    catalog = load_category_catalog()
    category = catalog.by_code.get(str(proposed_category or ""))
    if category is None:
        raise ValueError(f"unknown actor category {proposed_category!r}")
    ctype = str(proposed_category_type or "").strip() or None
    if ctype and ctype not in {t.code for t in category.types}:
        raise ValueError(f"{ctype!r} is not a type of {category.code}")
    actor = session.execute(text(
        "SELECT actor_category, category_type FROM actor WHERE actor_id=CAST(:actor AS uuid)"),
        {"actor": actor_id}).mappings().first()
    if actor is None:
        raise ValueError("actor not found")
    if actor["actor_category"] == category.code and (
            ctype is None or actor["category_type"] == ctype):
        return {"action": "already_in_category"}
    pending = session.execute(text(
        "SELECT review_item_id::text FROM review_item WHERE review_kind='category_doubt' "
        "AND status='pending' AND entity_id=CAST(:actor AS uuid) "
        "AND payload->>'proposal'=:proposal AND payload->>'proposed_category'=:category LIMIT 1"),
        {"actor": actor_id, "proposal": CATEGORY_CHANGE_PROPOSAL,
         "category": category.code}).scalar()
    if pending:
        return {"action": "already_proposed", "review_item_id": pending}
    if not live:
        return {"action": "would_propose"}
    review_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,topic_id,"
        "priority,payload,status) VALUES(CAST(:id AS uuid),'category_doubt','actor',"
        "CAST(:actor AS uuid),CAST(:topic AS uuid),'normal',CAST(:payload AS jsonb),'pending')"
    ), {"id": review_id, "actor": actor_id, "topic": topic_id, "payload": json.dumps({
        "proposal": CATEGORY_CHANGE_PROPOSAL, "issue": "category_mismatch",
        "actor_category": category.code, "proposed_category": category.code,
        "proposed_category_type": ctype,
        "current_category": actor["actor_category"],
        "current_category_type": actor["category_type"],
        "reason": str(reason or "")[:400], "quote": str(quote or "")[:600],
        "source_url": source_url, "fields": fields or {},
        "origin": "complete_and_update", "request_id": request_id},
        sort_keys=True, default=str)})
    return {"action": "proposed", "review_item_id": review_id}


DESCRIPTION_KEY = "description"


def propose_description(
    session,
    *,
    actor_id: str,
    topic_id: str,
    text_value: str,
    source_url: str,
    quotes: list[dict],
    weakness: str | None,
    request_id: str | None = None,
    date_read: datetime | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Ask GHUS to replace a weak description with one an update wrote (25 Nov 2026).

    The description is a reviewer-owned column of the actor, so an update never
    writes it. The proposed text is kept as a ``pending_update`` fact (never
    current) with its quotes, and a ``pending_update`` review item shows it
    beside the current text; ``record_fact_review_decision`` replaces the
    description only when a person accepts. Raised once per actor at a time.
    """
    proposed = " ".join(str(text_value or "").split())
    if not proposed:
        raise ValueError("a proposed description needs its text")
    actor = session.execute(text(
        "SELECT description, merged_into_actor_id FROM actor WHERE actor_id=CAST(:a AS uuid)"),
        {"a": actor_id}).mappings().first()
    if actor is None:
        raise ValueError("actor not found")
    if actor["merged_into_actor_id"]:
        return {"action": "merged"}
    current_text = " ".join(str(actor["description"] or "").split())
    if current_text.casefold() == proposed.casefold():
        return {"action": "same_value"}
    pending = session.execute(text(
        "SELECT review_item_id::text FROM review_item WHERE review_kind='pending_update' "
        "AND status='pending' AND entity_id=CAST(:a AS uuid) "
        "AND payload->>'field_key'=:key LIMIT 1"), {"a": actor_id, "key": DESCRIPTION_KEY}).scalar()
    if pending:
        return {"action": "already_proposed", "review_item_id": pending}
    if not live:
        return {"action": "would_propose"}
    fact = validate_actor_fact(ActorFactWrite(
        actor_id=actor_id, topic_id=topic_id, field_key=DESCRIPTION_KEY,
        fact_type="description_proposal", layer=1, value={"text": proposed, "quotes": quotes},
        collection_state="found", source_url=source_url, source_origin="newly_found",
        date_read=date_read or datetime.now(UTC), confidence="medium",
        created_by="agent:actor_updates", request_id=request_id))
    source_id = insert_source(
        session, source_url=fact.source_url, fetched_at=fact.date_read,
        description="Organization update: proposed description",
        source_type="agent_collection", trust_tier="candidate")
    fact_id = _insert_resolved_fact(
        session, fact=fact, source_id=source_id, semantic_hash=_fact_semantic_hash(fact),
        creator_class=_fact_creator_class(fact), lifecycle_state="pending_update",
        supersedes_fact_id=None)
    _append_fact_resolution(session, fact_id, "pending_human_update", None,
                            fact.created_by, "a description is replaced only by GHUS")
    review_id = str(uuid.uuid4())
    execute_canonical_write(session, text(
        "INSERT INTO review_item(review_item_id,review_kind,entity_type,entity_id,topic_id,"
        "priority,payload,status) VALUES(CAST(:id AS uuid),'pending_update','actor',"
        "CAST(:actor AS uuid),CAST(:topic AS uuid),'normal',CAST(:payload AS jsonb),'pending')"
    ), {"id": review_id, "actor": actor_id, "topic": topic_id, "payload": json.dumps({
        "field_key": DESCRIPTION_KEY, "new_fact_id": fact_id, "current_fact_id": None,
        "state": "pending_update", "current_text": current_text or None,
        "weakness": weakness, "origin": "actor_update", "request_id": request_id},
        sort_keys=True)})
    return {"action": "proposed", "review_item_id": review_id, "fact_id": fact_id}


def _decide_description(session, *, item, payload, review_item_id, reviewer, accept, notes,
                        outcome, live) -> dict[str, object]:
    """Accept or keep: a proposed description against the actor's current one."""
    new_id = str(payload.get("new_fact_id") or "")
    fact = session.execute(text(
        "SELECT fact_value FROM actor_fact WHERE actor_fact_id=CAST(:id AS uuid) "
        "AND actor_id=CAST(:a AS uuid) AND fact_key=:key"),
        {"id": new_id, "a": item["entity_id"], "key": DESCRIPTION_KEY}).mappings().first()
    if fact is None:
        raise ValueError("the proposed description no longer exists")
    value = fact["fact_value"] if isinstance(fact["fact_value"], dict) else json.loads(
        fact["fact_value"] or "{}")
    proposed = " ".join(str(value.get("text") or "").split())
    now_text = session.execute(text(
        "SELECT description FROM actor WHERE actor_id=CAST(:a AS uuid) FOR UPDATE"),
        {"a": item["entity_id"]}).scalar()
    if accept and " ".join(str(now_text or "").split()) != (payload.get("current_text") or ""):
        raise ValueError("the description changed after this proposal was raised; "
                         "check the organization again before replacing it")
    if not live:
        return {**outcome, "action": "would_decide"}
    reason = ("GHUS review: use the proposed description" if accept else
              "GHUS review: keep the current description") + (f"; {notes}" if notes else "")
    if accept:
        record_directory_edit(session, entity_type="actor", entity_id=item["entity_id"],
                              changes={DESCRIPTION_KEY: proposed}, decided_by=reviewer, live=True)
        _append_fact_resolution(session, new_id, "accepted", None, reviewer, reason)
    else:
        _append_fact_resolution(session, new_id, "rejected", None, reviewer, reason)
    _close_review_item(session, review_item_id, decision="approve" if accept else "reject",
                       status="approved" if accept else "rejected", decided_by=reviewer,
                       reason=reason)
    return {**outcome, "action": "decided"}


def fill_category_type(
    session,
    *,
    actor_id: str,
    actor_category: str,
    category_type: str,
    live: bool = False,
) -> dict[str, object]:
    """Fill an EMPTY category type with one from the actor's own category list.

    For the records migrated without one (4 Nov 2026: 730 of 743), classified
    within their fixed category by ``classify_type_for_existing_category``. A
    type already set - by GHUS or anyone - is never changed, a changed category
    is left alone, and a catch-all ("Not Applicable") is never written here: a
    doubtful record stays empty for a person.
    """
    from agents.common.actor_classification import (
        CATCH_ALL_TYPE_CODES,
        load_category_catalog,
        needs_category_type,
    )

    if category_type in CATCH_ALL_TYPE_CODES:
        raise ValueError("a catch-all type is never filled automatically")
    if category_type not in load_category_catalog().type_codes(actor_category):
        raise ValueError(f"{category_type!r} is not a type of {actor_category!r}")
    actor = session.execute(text(
        "SELECT actor_category, category_type FROM actor WHERE actor_id=CAST(:actor AS uuid)"),
        {"actor": actor_id}).mappings().first()
    if actor is None:
        raise ValueError("actor not found")
    if actor["actor_category"] != actor_category:
        return {"action": "category_changed"}
    if not needs_category_type(actor["category_type"]):
        return {"action": "already_typed"}
    if not live:
        return {"action": "would_fill", "category_type": category_type}
    execute_canonical_write(session, text(
        "UPDATE actor SET category_type=:type, category_needs_review=false, updated_at=now() "
        "WHERE actor_id=CAST(:actor AS uuid) AND actor_category=:category"
    ), {"type": category_type, "actor": actor_id, "category": actor_category})
    return {"action": "filled", "category_type": category_type}


def record_category_type_decision(
    session,
    *,
    review_item_id: str,
    decided_by: str,
    accept: bool,
    notes: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """GHUS accepts or refuses a proposed category type. Dry-run is the default.

    Accepting sets the type only while the actor still has none in the same
    category; if a reviewer classified it meanwhile, the proposal closes
    without changing anything.
    """
    from agents.common.actor_classification import needs_category_type

    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    item, payload = _pending_review_item(session, review_item_id, ("category_doubt",))
    if payload.get("proposal") != CATEGORY_TYPE_PROPOSAL:
        raise ValueError("this category review is not a proposed category type")
    category = str(payload.get("actor_category") or "")
    category_type = str(payload.get("proposed_category_type") or "")
    outcome: dict[str, object] = {"review_item_id": review_item_id, "actor_id": item["entity_id"],
                                  "actor_category": category, "category_type": category_type,
                                  "decision": "accepted" if accept else "refused"}
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    if not live:
        return {**outcome, "action": "would_decide"}
    written = False
    if accept:
        actor = session.execute(text(
            "SELECT actor_category, category_type FROM actor WHERE actor_id=CAST(:actor AS uuid) "
            "FOR UPDATE"), {"actor": item["entity_id"]}).mappings().first()
        if actor and actor["actor_category"] == category and needs_category_type(actor["category_type"]):
            note = str(payload.get("category_note") or "").strip() or None
            execute_canonical_write(session, text(
                "UPDATE actor SET category_type=:type,category_note=:note,"
                "category_needs_review=false,updated_at=now() WHERE actor_id=CAST(:actor AS uuid)"
            ), {"type": category_type, "note": note, "actor": item["entity_id"]})
            written = True
    if accept and not written:
        reason = "type not set: the actor was classified differently meanwhile"
    else:
        reason = f"category_type={category_type} " + ("accepted" if accept else "refused")
    _close_review_item(session, review_item_id, decision="approve" if written else "reject",
                       status="approved" if written else "rejected", decided_by=reviewer,
                       reason=reason + (f"; {notes}" if notes else ""))
    return {**outcome, "action": "decided" if written or not accept else "superseded"}


def record_geocode_review_decision(
    session,
    *,
    review_item_id: str,
    decided_by: str,
    city: str | None = None,
    state: str | None = None,
    country: str | None = "US",
    keep_unlocated: bool = False,
    reason: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Resolve an actor location review with a GHUS-supplied city/state.

    The location is looked up in the vendored Census gazetteer; nothing is
    guessed. When GHUS confirms the actor has no resolvable US location
    (e.g. it is abroad), the review closes with that reason and no change.
    """
    from agents.common.geography import default_gazetteer

    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    item, _payload = _pending_review_item(session, review_item_id, ("geocode", "geocode_failed"))
    outcome: dict[str, object] = {"review_item_id": review_item_id, "actor_id": item["entity_id"]}
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    if keep_unlocated:
        note = str(reason or "").strip()
        if not note:
            raise ValueError("keeping an actor unlocated requires a reason")
        if live:
            _close_review_item(session, review_item_id, decision="resolve", status="resolved",
                               decided_by=reviewer, reason=f"kept unlocated: {note}")
        return {**outcome, "action": "kept_unlocated" if live else "would_keep_unlocated"}
    result = default_gazetteer().lookup(city, state, country or "US")
    if not result.found:
        raise ValueError(f"location not found in the Census gazetteer ({result.reason}); "
                         "correct the city/state or keep the actor unlocated with a reason")
    outcome.update({"city": result.city, "state_code": result.state_code,
                    "region_code": result.region_code, "latitude": result.latitude,
                    "longitude": result.longitude})
    if not live:
        return {**outcome, "action": "would_locate"}
    city_column = "city" if _has_column(session, "actor", "city") else "location_city"
    execute_canonical_write(session, text(
        f"UPDATE actor SET {city_column}=:city,state_code=:state_code,region_code=:region_code,"
        "country='USA',latitude=:latitude,longitude=:longitude,updated_at=now() "
        "WHERE actor_id=CAST(:actor AS uuid)"
    ), {**outcome, "actor": item["entity_id"]})
    _close_review_item(session, review_item_id, decision="resolve", status="resolved",
                       decided_by=reviewer,
                       reason=f"located at {result.city}, {result.state_code} (Census gazetteer)"
                       + (f"; {reason}" if reason else ""))
    return {**outcome, "action": "located"}


def fill_actor_location(
    session,
    *,
    actor_id: str,
    city: str | None,
    state: str | None,
    country: str | None = "US",
    live: bool = False,
) -> dict[str, object]:
    """Fill an actor's EMPTY location from a location fact its own page stated.

    Only a record with no city, no state and no coordinates is filled - a value
    on the record, GHUS's or anyone's, is never overwritten. The place must be
    found in the vendored Census gazetteer (coordinates and region come from
    it, not from the page); anything else is left for a person.
    """
    from agents.common.geography import default_gazetteer

    city_column = "city" if _has_column(session, "actor", "city") else "location_city"
    current = session.execute(text(
        f"SELECT NULLIF(to_jsonb(a)->>'{city_column}', '') AS city, "
        "COALESCE(NULLIF(to_jsonb(a)->>'state_code', ''), NULLIF(to_jsonb(a)->>'state', '')) "
        "AS state, NULLIF(to_jsonb(a)->>'latitude', '') AS latitude FROM actor a "
        "WHERE a.actor_id=CAST(:id AS uuid)"), {"id": actor_id}).mappings().first()
    if current is None:
        raise ValueError("no actor with that id")
    from agents.common.geography import normalize_state

    if current["city"] or current["latitude"]:
        return {"action": "already_located"}
    # A recorded state with no city (often the request's area): the page's
    # city fills it only when the page's state is that same state.
    if current["state"] and normalize_state(current["state"]) != normalize_state(state):
        return {"action": "different_state", "recorded": current["state"], "read": state}
    if (country or "US").strip().upper() not in {"US", "USA", "UNITED STATES"}:
        return {"action": "outside_us"}
    result = default_gazetteer().lookup(city, state, "US")
    if not result.found:
        return {"action": "not_in_gazetteer", "reason": result.reason}
    outcome = {"city": result.city, "state_code": result.state_code,
               "region_code": result.region_code, "latitude": result.latitude,
               "longitude": result.longitude}
    if not live:
        return {"action": "would_locate", **outcome}
    # A separate parameter: state_code and the legacy state column may differ
    # in type (varchar / text), and one parameter cannot be both.
    legacy_state = ",state=:legacy_state" if _has_column(session, "actor", "state") else ""
    execute_canonical_write(session, text(
        f"UPDATE actor SET {city_column}=:city,state_code=:state_code{legacy_state},"
        "region_code=:region_code,country='USA',latitude=:latitude,longitude=:longitude,"
        "updated_at=now() WHERE actor_id=CAST(:actor AS uuid)"
    ), {**outcome, "legacy_state": result.state_code, "actor": actor_id})
    return {"action": "located", **outcome}


def fill_actor_location_gaps(
    session,
    *,
    actor_id: str,
    derivation,
    live: bool = False,
) -> dict[str, object]:
    """Write a deterministic location derivation into EMPTY fields only.

    ``derivation`` comes from ``agents.common.location_derivation.derive`` -
    the state of a city unique in the Census gazetteer, coordinates of a city
    in the record's own state, the region of a state, or a state named in the
    actor's name. A field that already holds a value is never changed.
    """
    if not derivation.any:
        return {"action": "nothing_to_derive"}
    city_column = "city" if _has_column(session, "actor", "city") else "location_city"
    legacy_state = _has_column(session, "actor", "state")
    sets, values = [], {"actor": actor_id}
    if derivation.city:
        sets.append(f"{city_column}=COALESCE(NULLIF({city_column},''),:city)")
        values["city"] = derivation.city
    if derivation.state_code:
        sets.append("state_code=COALESCE(NULLIF(state_code,''),:state_code)")
        if legacy_state:
            sets.append("state=COALESCE(NULLIF(state,''),:state_code)")
        values["state_code"] = derivation.state_code
    if derivation.region_code:
        sets.append("region_code=COALESCE(NULLIF(region_code,''),:region_code)")
        values["region_code"] = derivation.region_code
    if derivation.latitude is not None and derivation.longitude is not None:
        # Both or neither: never half a coordinate pair.
        sets.append("latitude=CASE WHEN latitude IS NULL AND longitude IS NULL "
                    "THEN :latitude ELSE latitude END")
        sets.append("longitude=CASE WHEN latitude IS NULL AND longitude IS NULL "
                    "THEN :longitude ELSE longitude END")
        values.update(latitude=derivation.latitude, longitude=derivation.longitude)
    outcome = {"how": list(derivation.how), "city": derivation.city,
               "state_code": derivation.state_code, "region_code": derivation.region_code,
               "latitude": derivation.latitude, "longitude": derivation.longitude}
    if not live:
        return {"action": "would_fill", **outcome}
    execute_canonical_write(session, text(
        f"UPDATE actor SET {','.join(sets)},updated_at=now() WHERE actor_id=CAST(:actor AS uuid)"
    ), values)
    return {"action": "filled", **outcome}


def record_relationship_review_decision(
    session,
    *,
    review_item_id: str,
    decided_by: str,
    approve: bool,
    source_url: str | None = None,
    relationship_type: str | None = None,
    reason: str | None = None,
    live: bool = False,
) -> dict[str, object]:
    """Approve (with a source) or reject an unsourced legacy relationship."""
    from urllib.parse import urlsplit

    reviewer = str(decided_by or "").strip()
    if not reviewer:
        raise ValueError("decided_by is required")
    item, payload = _pending_review_item(session, review_item_id, ("relationship_review",))
    outcome: dict[str, object] = {"review_item_id": review_item_id}
    if item["status"] != "pending":
        return {**outcome, "action": "already_resolved"}
    if not approve:
        if live:
            _close_review_item(session, review_item_id, decision="reject", status="rejected",
                               decided_by=reviewer,
                               reason=str(reason or "").strip() or "relationship not confirmed")
        return {**outcome, "action": "rejected" if live else "would_reject"}
    url = str(source_url or "").strip()
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("approving a relationship requires the http(s) URL of its source")
    request = EntityEdgeRequest(
        subject_type="actor",
        subject_id=str(payload.get("subject_actor_id") or item["entity_id"]),
        relationship_type=str(relationship_type or payload.get("proposed_relationship_type")
                              or "unit_of"),
        object_type="actor",
        object_id=str(payload.get("object_actor_id") or item["candidate_entity_id"]),
        source_id="00000000-0000-0000-0000-000000000000",
        confidence="high",
    )
    validate_entity_edge(request)
    if not live:
        return {**outcome, "action": "would_approve"}
    source_id = insert_source(session, source_url=url, fetched_at=None,
                              description=f"GHUS-confirmed relationship ({reviewer})",
                              source_type="ghus_review", trust_tier="verified")
    edge_id = append_entity_edge(session, EntityEdgeRequest(**{**request.__dict__,
                                                               "source_id": source_id}), live=True)
    _close_review_item(session, review_item_id, decision="approve", status="approved",
                       decided_by=reviewer,
                       reason=f"{request.relationship_type} confirmed with source {url}"
                       + (f"; {reason}" if reason else ""))
    return {**outcome, "action": "approved", "entity_edge_id": edge_id}


def classify_field_candidate(
    *,
    policy: FieldPolicy,
    current_value: object,
    proposed_value: object,
    source_url: str | None,
    confidence: float,
    needs_human_review: bool = False,
) -> FieldOutcome:
    if is_gap(proposed_value):
        return FieldOutcome("no_candidate_value", "candidate did not provide a usable value")
    if not source_url or is_gap(source_url):
        return FieldOutcome("missing_source_url", "candidate has no source_url; proposal/write refused")
    if is_present(current_value):
        return FieldOutcome("propose_existing_value", "current value is non-empty; overwrite refused")
    if needs_human_review:
        return FieldOutcome("propose_human_review", "candidate requested human review")
    if policy.auto_apply_floor is None:
        return FieldOutcome("propose_no_floor", "field has no auto-apply floor")
    if confidence < policy.auto_apply_floor:
        return FieldOutcome(
            "propose_below_floor",
            f"confidence {confidence:.4f} below auto-apply floor {policy.auto_apply_floor:.4f}",
        )
    return FieldOutcome("apply", "confidence meets field auto-apply floor")


def apply_or_propose_field(
    session,
    *,
    run_id: str,
    spec: EntitySpec,
    policy: FieldPolicy,
    entity_id: str,
    field_name: str,
    proposed_value: object,
    source_url: str | None,
    confidence: float,
    reason: str,
    live: bool,
    needs_human_review: bool = False,
) -> FieldOutcome:
    _assert_identifier(spec.table_name)
    _assert_identifier(spec.id_column)
    _assert_identifier(field_name)
    if field_name not in spec.fields:
        raise ValueError(f"{field_name!r} is not a column in {spec.entity_type}")
    if not policy.enrichable:
        raise ValueError(f"{spec.entity_type}.{field_name} is not enrichable")

    current_value = _select_current_value(session, spec, entity_id, field_name, for_update=live)
    outcome = classify_field_candidate(
        policy=policy,
        current_value=current_value,
        proposed_value=proposed_value,
        source_url=source_url,
        confidence=confidence,
        needs_human_review=needs_human_review,
    )

    if outcome.action == "apply":
        if not live:
            return FieldOutcome("would_apply", outcome.reason)
        # This is the explicit last-moment guard: if another process filled the
        # gap after candidate selection, the canonical update becomes a proposal.
        latest_value = _select_current_value(session, spec, entity_id, field_name, for_update=True)
        if is_present(latest_value):
            return _write_proposal(
                session,
                run_id=run_id,
                spec=spec,
                entity_id=entity_id,
                field_name=field_name,
                proposed_value=proposed_value,
                current_value=latest_value,
                source_url=str(source_url),
                confidence=confidence,
                reason="current value was filled before write; overwrite refused",
                live=live,
                action="proposed_existing_value",
            )
        source_id = insert_source(
            session,
            source_url=str(source_url),
            fetched_at=datetime.now(UTC),
            description=f"Agent enrichment for {spec.entity_type}.{field_name}",
            source_type="agent_enrichment",
            trust_tier="candidate",
        )
        _update_canonical_gap(
            session,
            spec=spec,
            entity_id=entity_id,
            field_name=field_name,
            proposed_value=proposed_value,
            source_id=source_id,
        )
        return FieldOutcome("applied", outcome.reason, source_id=source_id)

    if outcome.action.startswith("propose_"):
        if not live:
            return FieldOutcome("would_" + outcome.action, outcome.reason)
        return _write_proposal(
            session,
            run_id=run_id,
            spec=spec,
            entity_id=entity_id,
            field_name=field_name,
            proposed_value=proposed_value,
            current_value=current_value,
            source_url=str(source_url),
            confidence=confidence,
            reason=reason or outcome.reason,
            live=live,
            action=outcome.action.replace("propose_", "proposed_"),
        )

    if outcome.action == "missing_source_url":
        logger.warning(
            "refused %s.%s enrichment for %s because source_url is missing",
            spec.entity_type,
            field_name,
            entity_id,
        )
    return outcome


def record_field_proposal(
    session,
    *,
    run_id: str,
    spec: EntitySpec,
    entity_id: str,
    field_name: str,
    proposed_value: object,
    current_value: object,
    source_url: str,
    confidence: float | None,
    reason: str,
) -> str:
    if is_gap(source_url):
        raise ValueError("field_proposal.source_url must be non-null")
    source_id = insert_source(
        session,
        source_url=source_url,
        fetched_at=datetime.now(UTC),
        description=f"Agent enrichment proposal for {spec.entity_type}.{field_name}",
        source_type="agent_enrichment",
        trust_tier="candidate",
    )
    staged_record_id = _insert_enrichment_staged_record(
        session,
        run_id=run_id,
        spec=spec,
        entity_id=entity_id,
        field_name=field_name,
        proposed_value=proposed_value,
        current_value=current_value,
        source_url=source_url,
        source_id=source_id,
        confidence=confidence,
        reason=reason,
    )
    return insert_field_proposal(
        session,
        run_id=run_id,
        staged_record_id=staged_record_id,
        source_id=source_id,
        entity_type=spec.entity_type,
        entity_id=entity_id,
        field_name=field_name,
        proposed_value=proposed_value,
        current_value=current_value,
        source_url=source_url,
        confidence=confidence,
        reason=reason,
    )


def _write_proposal(
    session,
    *,
    run_id: str,
    spec: EntitySpec,
    entity_id: str,
    field_name: str,
    proposed_value: object,
    current_value: object,
    source_url: str,
    confidence: float | None,
    reason: str,
    live: bool,
    action: str,
) -> FieldOutcome:
    if not live:
        return FieldOutcome("would_" + action, reason)
    proposal_id = record_field_proposal(
        session,
        run_id=run_id,
        spec=spec,
        entity_id=entity_id,
        field_name=field_name,
        proposed_value=proposed_value,
        current_value=current_value,
        source_url=source_url,
        confidence=confidence,
        reason=reason,
    )
    return FieldOutcome(action, reason, proposal_id=proposal_id)


def _select_current_value(session, spec: EntitySpec, entity_id: str, field_name: str, *, for_update: bool):
    suffix = " FOR UPDATE" if for_update else ""
    row = session.execute(
        text(
            f"SELECT {field_name} AS current_value "
            f"FROM {spec.table_name} "
            f"WHERE {spec.id_column} = CAST(:entity_id AS uuid)"
            f"{suffix}"
        ),
        {"entity_id": entity_id},
    ).mappings().first()
    if row is None:
        raise RuntimeError(f"{spec.entity_type} {entity_id} does not exist")
    return row["current_value"]


def _update_canonical_gap(
    session,
    *,
    spec: EntitySpec,
    entity_id: str,
    field_name: str,
    proposed_value: object,
    source_id: str,
) -> None:
    if spec.entity_type == "actor":
        _append_actor_enrichment_fact(
            session,
            actor_id=entity_id,
            field_name=field_name,
            proposed_value=proposed_value,
            source_id=source_id,
        )
        return
    set_clauses = [f"{field_name} = :value"]
    params: dict[str, object] = {
        "entity_id": entity_id,
        "value": proposed_value,
        "source_id": source_id,
        "confidence": AI_CONFIDENCE,
    }
    if spec.source_id_column:
        _assert_identifier(spec.source_id_column)
        set_clauses.append(f"{spec.source_id_column} = CAST(:source_id AS uuid)")
    if spec.verification_status_column and _has_column(
        session, spec.table_name, spec.verification_status_column
    ):
        _assert_identifier(spec.verification_status_column)
        set_clauses.append(f"{spec.verification_status_column} = 'ai_inferred'")
    if spec.confidence_column:
        _assert_identifier(spec.confidence_column)
        set_clauses.append(f"{spec.confidence_column} = :confidence")
    if spec.updated_at_column:
        _assert_identifier(spec.updated_at_column)
        set_clauses.append(f"{spec.updated_at_column} = now()")

    result = session.execute(
        text(
            f"UPDATE {spec.table_name} "
            f"SET {', '.join(set_clauses)} "
            f"WHERE {spec.id_column} = CAST(:entity_id AS uuid) "
            f"AND ({sql_gap_condition(field_name)})"
        ),
        params,
    )
    if getattr(result, "rowcount", 1) != 1:
        raise RuntimeError(
            f"refused to update {spec.entity_type}.{field_name}: gap guard matched zero rows"
        )


def _append_actor_enrichment_fact(
    session,
    *,
    actor_id: str,
    field_name: str,
    proposed_value: object,
    source_id: str,
) -> None:
    """Append an Agent 2 value to the immutable V2 ledger."""
    session.execute(
        text(
            "INSERT INTO actor_fact (actor_fact_id,actor_id,topic_id,fact_type,fact_key,"
            "fact_value,collection_state,layer,source_id,source_origin,confidence,"
            "retrieved_at,generated_by) VALUES (CAST(:fact_id AS uuid),"
            "CAST(:actor_id AS uuid),NULL,'enrichment',:fact_key,CAST(:fact_value AS jsonb),"
            "'found',2,CAST(:source_id AS uuid),'newly_found','medium',now(),'agent')"
        ),
        {
            "fact_id": str(uuid.uuid4()),
            "actor_id": actor_id,
            "fact_key": field_name,
            "fact_value": json.dumps(proposed_value, sort_keys=True, default=str),
            "source_id": source_id,
        },
    )


def _insert_enrichment_staged_record(
    session,
    *,
    run_id: str,
    spec: EntitySpec,
    entity_id: str,
    field_name: str,
    proposed_value: object,
    current_value: object,
    source_url: str,
    source_id: str,
    confidence: float | None,
    reason: str,
) -> str:
    staged_record_id = str(uuid.uuid4())
    natural_key = f"enrichment:{spec.entity_type}:{entity_id}:{field_name}"
    payload = {
        "entity_id": entity_id,
        "field_name": field_name,
        "proposed_value": proposed_value,
        "current_value": current_value,
        "source_url": source_url,
        "source_id": source_id,
        "confidence": confidence,
        "reason": reason,
    }
    row = session.execute(
        text(
            "INSERT INTO staged_record (staged_record_id, run_id, raw_document_id, "
            "entity_type, natural_key, source_url, prompt_version, extracted_at, "
            "payload, normalized_payload, status, target_entity_id) "
            "VALUES (CAST(:staged_record_id AS uuid), CAST(:run_id AS uuid), NULL, "
            ":entity_type, :natural_key, :source_url, :prompt_version, :extracted_at, "
            "CAST(:payload AS jsonb), CAST(:payload AS jsonb), 'proposed', "
            "CAST(:entity_id AS uuid)) "
            "ON CONFLICT (run_id, entity_type, natural_key) DO UPDATE SET "
            "source_url = EXCLUDED.source_url, payload = EXCLUDED.payload, "
            "normalized_payload = EXCLUDED.normalized_payload, updated_at = now() "
            "RETURNING staged_record_id::text"
        ),
        {
            "staged_record_id": staged_record_id,
            "run_id": run_id,
            "entity_type": spec.entity_type,
            "natural_key": natural_key,
            "source_url": source_url,
            "prompt_version": "enrichment_v1",
            "extracted_at": datetime.now(UTC),
            "payload": json.dumps(payload, sort_keys=True, default=str),
            "entity_id": entity_id,
        },
    ).scalar_one()
    return str(row)


def _has_column(session, table: str, column: str) -> bool:
    """True when the column still exists (legacy status columns go at the V2 cutover)."""
    return bool(session.execute(text(
        "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema='public' "
        "AND table_name=:table AND column_name=:column)"
    ), {"table": table, "column": column}).scalar())


def _assert_identifier(value: str) -> None:
    if not _IDENTIFIER_RE.match(value):
        raise ValueError(f"unsafe SQL identifier: {value!r}")


# ------------------------------------------------- one form for the country (24 Nov 2026)
# Where a country is stored, and the key that names each row in the report.
_COUNTRY_COLUMNS = (("actor", "actor_id", "name"), ("hub", "hub_id", "name"),
                    ("proposed_hub", "proposed_hub_id", "name"))


def standardize_countries(session, *, live: bool = False) -> dict[str, object]:
    """Every stored US spelling ("United States", "US", "U.S.A."...) becomes "USA".

    GHUS decision of 24 Nov 2026: one form for the country everywhere. Only exact
    US spellings change; a value that is something else (a city or a state typed
    into a hub's country) is listed for a person to decide, never rewritten.
    ``updated_at`` is left as it was: nothing about the record itself changed.
    Dry run unless ``live``.
    """
    from agents.common.geography import STORED_US, US_SPELLINGS

    spellings = [s for s in US_SPELLINGS if s != STORED_US.casefold()]
    out: dict[str, object] = {"live": live, "to": STORED_US}
    for table, key, label in _country_columns_present(session):
        found = session.execute(text(
            f"SELECT {key}::text AS id, {label} AS label, country FROM {table} "
            "WHERE lower(btrim(country)) = ANY(:spellings) AND country <> :usa"),
            {"spellings": spellings, "usa": STORED_US}).mappings().all()
        blocked: list[str] = []  # 820: no location table, so no twin location to keep
        ids = [r["id"] for r in found if r["id"] not in blocked]
        others = session.execute(text(
            f"SELECT {key}::text AS id, {label} AS label, country FROM {table} "
            "WHERE country IS NOT NULL AND btrim(country) <> '' AND country <> :usa "
            "AND NOT (lower(btrim(country)) = ANY(:spellings))"),
            {"spellings": spellings, "usa": STORED_US}).mappings().all()
        out[table] = {
            "change": len(ids),
            "from": sorted({r["country"] for r in found if r["id"] not in blocked}),
            "left_duplicate": blocked,
            # Not a US spelling: kept as stored, for a person to look at.
            "other_values": sorted({str(r["country"]) for r in others}),
        }
        if live and ids:
            execute_canonical_write(session, text(
                f"UPDATE {table} SET country = :usa WHERE {key} = ANY(CAST(:ids AS uuid[]))"),
                {"usa": STORED_US, "ids": ids})
    return out


def _country_columns_present(session):
    """The country columns this database has (older test copies lack some tables)."""
    return [(t, k, n) for t, k, n in _COUNTRY_COLUMNS if _has_column(session, t, "country")]


def _countries_main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Every stored US spelling becomes 'USA'.")
    parser.add_argument("--live", action="store_true", help="write; absent means a dry run")
    args = parser.parse_args(argv)
    from agents.collection.discovery_requests import open_session

    with open_session() as session:
        with session.begin():
            outcome = standardize_countries(session, live=args.live)
    json.dump(outcome, sys.stdout, default=str, indent=1)
    return 0


# ------------------------------------------------- verified by a GHUS person (13 Nov 2026)
_REVIEWED_TABLES = {"person": ("person", "person_id"), "event": ("event", "event_id")}


def mark_reviewed_records_verified(session, *, live: bool = False) -> dict[str, object]:
    """People, events and organizations a GHUS person verified, still shown Parked:
    made Verified (organizations added 23 Nov 2026, through their verification item).

    Until 13 Nov 2026 the writer created every person and event as "parked" -
    the state of a record an agent found and nobody has checked - even when a
    GHUS person had just verified it in Review or stored it from the Data
    Feed. Only records created by such a decision (review_admission_decision,
    decision_kind 'new', approved) and still parked are changed; a record a
    person later rejected or removed is left as it is. Dry run unless ``live``.
    """
    found: dict[str, list[str]] = {}
    for entity_type, (table, id_column) in _REVIEWED_TABLES.items():
        found[entity_type] = [str(r[0]) for r in session.execute(text(
            f"SELECT t.{id_column} FROM {table} t WHERE t.record_status = 'parked' "
            "AND EXISTS (SELECT 1 FROM review_admission_decision d "
            "WHERE d.entity_type = :entity AND d.decision_kind = 'new' "
            "AND d.outcome->>'status' = 'approved' "
            f"AND d.outcome->>'canonical_entity_id' = t.{id_column}::text)"),
            {"entity": entity_type}).all()]
    # Organizations (23 Nov 2026): a new one approved in Review was created Parked
    # with a "verify this organization" item nobody decided. Their status follows
    # their verification events, so the item is decided as verified under the
    # approving reviewer's name. One pending deletion is left alone.
    actors = [(str(r[0]), str(r[1]), str(r[2])) for r in session.execute(text(
        "SELECT a.actor_id, ri.review_item_id, d.reviewer FROM actor a "
        "JOIN review_admission_decision d ON d.entity_type = 'actor' AND d.decision_kind = 'new' "
        "AND d.outcome->>'status' = 'approved' AND d.outcome->>'canonical_entity_id' = a.actor_id::text "
        "JOIN review_item ri ON ri.entity_id = a.actor_id AND ri.review_kind = 'verify_actor' "
        "AND ri.status = 'pending' "
        "WHERE COALESCE(to_jsonb(a)->>'status', to_jsonb(a)->>'record_status') = 'parked' "
        "AND a.merged_into_actor_id IS NULL "
        "ORDER BY a.name")).all()]
    actors = [a for a in actors if not pending_deletion(session, "actor", a[0])]
    found["actor"] = [a[0] for a in actors]
    if live:
        for entity_type, ids in found.items():
            if entity_type == "actor":
                continue
            table, id_column = _REVIEWED_TABLES[entity_type]
            if ids:
                execute_canonical_write(session, text(
                    f"UPDATE {table} SET record_status = 'verified' "
                    f"WHERE {id_column} = ANY(CAST(:ids AS uuid[])) AND record_status = 'parked'"),
                    {"ids": ids})
        for _actor_id, item_id, reviewer in actors:
            record_actor_verification_review_decision(
                session, review_item_id=item_id, decided_by=reviewer, verified=True,
                notes="verified when approved as a new organization in Review Results "
                      "(correction of 23 Nov 2026)", live=True)
    return {"live": live, **{f"{k}_ids": v for k, v in found.items()},
            **{k: len(v) for k, v in found.items()}}


def _verified_backfill_main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="People and events a GHUS person verified, still shown Parked: made Verified.")
    parser.add_argument("--live", action="store_true", help="write; absent means a dry run")
    args = parser.parse_args(argv)
    from agents.collection.discovery_requests import open_session

    with open_session() as session:
        with session.begin():
            outcome = mark_reviewed_records_verified(session, live=args.live)
    json.dump(outcome, sys.stdout, default=str)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_verified_backfill_main())
