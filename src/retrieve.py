"""Hybrid retrieval — THE CORE FILE. Retrieval quality IS answer quality.

A question comes in; two searches run against search_doc and their results are
fused into one ranked list of the top entities:

  1. Vector search  (pgvector cosine) — matches MEANING. Finds "nutrient
     management" when you ask about "soil health".
  2. Keyword search (Postgres tsvector) — matches EXACT TERMS. Catches acronyms
     (USGS, SRNL, IFAD) that vector search ranks poorly because they carry
     little semantic weight.

Neither alone is enough for this dataset, which is dense with acronyms. We merge
the two lists with Reciprocal Rank Fusion (RRF) — a simple, robust scheme that
needs no score calibration between the two very different scoring scales.
"""

import logging

from src.db import get_connection
from src.embed import embed_texts, _to_pgvector

logger = logging.getLogger(__name__)

RRF_K = 60  # RRF constant; 60 is the standard default, tune against evals later

# search_doc is a snapshot rebuilt offline (python -m src.embed). Between rebuilds
# it can still hold records that were since deleted, merged or Rejected, so every
# search reads it through `record` and keeps only live records. Organizations are
# labelled "actor", the word the page and the answer writer use.
DOCS = """(SELECT d.record_id AS entity_id,
                  CASE r.record_type WHEN 'organization' THEN 'actor' ELSE r.record_type END
                      AS entity_type,
                  r.name, d.doc_text, d.embedding, d.doc_tsv
             FROM search_doc d JOIN record r ON r.record_id = d.record_id
            WHERE r.deleted_at IS NULL AND r.merged_into IS NULL
              AND r.status <> 'Rejected') AS docs"""


class MeaningSearchUnavailable(RuntimeError):
    """The service that turns a question into its vector did not answer."""


def vector_search(question: str, limit: int = 20) -> list[dict]:
    """Semantic search: embed the question, find the nearest doc embeddings."""
    try:
        (query_vec,) = embed_texts([question], input_type="query")
    except Exception as exc:
        raise MeaningSearchUnavailable(str(exc)) from exc
    sql = f"""
        SELECT entity_id, entity_type, name, doc_text,
               embedding <=> %s::vector AS distance
        FROM {DOCS}
        ORDER BY distance ASC
        LIMIT %s
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (_to_pgvector(query_vec), limit))
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def keyword_search(question: str, limit: int = 20, *, any_word: bool = False) -> list[dict]:
    """Lexical search over the tsvector. websearch_to_tsquery handles free text
    (quotes, OR, minus) gracefully, so raw user questions just work. Every word must be
    there; ``any_word`` ranks the records holding the most of them instead."""
    query = "websearch_to_tsquery('english', %s)"
    if any_word:
        query = f"nullif(replace({query}::text, ' & ', ' | '), '')::tsquery"
    sql = f"""
        SELECT entity_id, entity_type, name, doc_text,
               ts_rank(doc_tsv, {query}) AS rank
        FROM {DOCS}
        WHERE doc_tsv @@ {query}
        ORDER BY rank DESC
        LIMIT %s
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (question, question, limit))
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


def _rrf_merge(vector_hits: list[dict], keyword_hits: list[dict],
               top_k: int) -> list[dict]:
    """Reciprocal Rank Fusion. Each list contributes 1/(k + rank) to an entity's
    score; entities found by BOTH searches rise to the top. Rank is 0-indexed
    position in each list. Returns the top_k entities as full row dicts."""
    return _rrf_fuse([vector_hits, keyword_hits], top_k)


def _rrf_fuse(lists: list[list[dict]], top_k: int) -> list[dict]:
    """Reciprocal Rank Fusion over any number of ranked lists."""
    scores: dict = {}
    rows: dict = {}
    for hits in lists:
        for rank, hit in enumerate(hits):
            eid = hit["entity_id"]
            scores[eid] = scores.get(eid, 0.0) + 1.0 / (RRF_K + rank + 1)
            rows[eid] = hit  # both lists carry the same columns; keep one copy

    ranked_ids = sorted(scores, key=scores.get, reverse=True)[:top_k]
    result = []
    for eid in ranked_ids:
        row = dict(rows[eid])
        row["score"] = scores[eid]
        result.append(row)
    return result


def retrieve(question: str, top_k: int = 10) -> list[dict]:
    """The public entry point: question -> top_k entities (hybrid).
    Each result is {entity_id, entity_type, name, doc_text, score}."""
    try:
        vector_hits = vector_search(question, limit=20)
    except MeaningSearchUnavailable as exc:
        return _by_words_alone(question, top_k, exc)
    keyword_hits = keyword_search(question, limit=20)
    return _rrf_merge(vector_hits, keyword_hits, top_k)


def _by_words_alone(question: str, top_k: int, why: Exception) -> list[dict]:
    """Ask still answers when only the search by meaning is down (31 Dec 2026). A question
    is a sentence, so the records holding the most of its words are taken. Nothing found
    that way either: the reason is raised, never an answer that there is nothing."""
    logger.warning("Ask searched by words alone: %s", why)
    hits = _rrf_fuse([keyword_search(question, limit=20), keyword_search(question, limit=20, any_word=True)], top_k)
    if not hits:
        raise why
    return hits


# --- Ask with a document (fix A, 30 Nov 2026): a question like "who could we work
# with on this?" carries no subject; the document does. The database is searched
# with the question AND the document's passages closest to it (meaning only: a
# passage is too long for a keyword search).
DOC_PASSAGES = 3
PASSAGE_CHARS = 2000


def retrieve_for_document(question: str, passages: list[str], top_k: int = 10) -> list[dict]:
    try:
        lists = [vector_search(question, limit=20), keyword_search(question, limit=20)]
    except MeaningSearchUnavailable as exc:
        return _by_words_alone(question, top_k, exc)
    for passage in [p for p in passages if p and p.strip()][:DOC_PASSAGES]:
        lists.append(vector_search(passage[:PASSAGE_CHARS], limit=20))
    return _rrf_fuse(lists, top_k)


def by_names(names: list[str], limit: int = 8) -> list[dict]:
    """Records cited in earlier answers, found again by their exact name, so a
    follow-up never calls them missing (fix C, 30 Nov 2026)."""
    names = list(dict.fromkeys(n.strip() for n in names if n and n.strip()))[:limit]
    if not names:
        return []
    sql = f"""
        SELECT entity_id, entity_type, name, doc_text
        FROM {DOCS}
        WHERE name = ANY(%s)
        LIMIT %s
    """
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute(sql, (names, limit))
        cols = [c.name for c in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


# --- What Ask says about a record is read now, not from the index (fix C, 30 Nov
# 2026). search_doc is rebuilt by hand, so its status and dates can be weeks old:
# an organization verified this week, or an event that has since passed. The record
# status, place and dates are read from the live tables for the records found.
_STATUS_WORDS = {"verified": "Verified",
                 "parked": "Parked (in Compass, not yet verified by the team)",
                 "imported": "Imported (not yet verified by the team)",
                 "pending review": "Pending review (not yet verified by the team)"}


def _status_words(status) -> str:
    return _STATUS_WORDS.get(str(status or "").lower(), "Not yet verified by the team")


def _when(start, end, next_date, today) -> str:
    """'2027-03-09 to 2027-03-11 (upcoming)', '(past)', or 'date not confirmed'.
    Read from the dates, not the stored date_status, which can be out of date."""
    first = start or next_date or end
    last = end or first
    if first is None:
        return "date not confirmed"
    span = str(first) if last == first else f"{first} to {last}"
    return f"{span} ({'past' if last < today else 'upcoming'})"


def _live_lines(row: dict, kind: str, today) -> list[str]:
    place = ", ".join(str(p) for p in (row.get("venue"), row.get("city"),
                                       row.get("state_code"), row.get("country")) if p)
    lines = [f"Record status: {_status_words(row.get('status'))}"]
    if kind == "event":
        lines.append(f"When: {_when(row.get('start_date'), row.get('end_date'), row.get('next_date'), today)}")
    if place:
        lines.append(f"Location: {place}")
    return lines


def _without_lines(text: str, labels: tuple[str, ...]) -> str:
    return "\n".join(line for line in (text or "").splitlines()
                     if not line.startswith(labels))


def with_live_facts(hits: list[dict], today=None) -> list[dict]:
    """The found records with their status, place and (events) dates as they are
    now. Map-parked rows and document passages are left as they are. If the live
    read fails, the index text is used as it is: Ask still answers."""
    import datetime
    today = today or datetime.date.today()
    ids = {"actor": [], "event": []}
    for h in hits:
        if h.get("entity_type") in ids and not h.get("parked"):
            ids[h["entity_type"]].append(str(h["entity_id"]))
    if not any(ids.values()):
        return hits
    live: dict = {}
    try:
        with get_connection() as conn, conn.cursor() as cur:
            if ids["actor"]:
                cur.execute("SELECT o.record_id::text AS id, r.status, o.city, o.state AS state_code, "
                            "o.country FROM organization o JOIN record r ON r.record_id = o.record_id "
                            "WHERE o.record_id = ANY(%s::uuid[])", (ids["actor"],))
                cols = [c.name for c in cur.description]
                for row in cur.fetchall():
                    r = dict(zip(cols, row))
                    live[("actor", r["id"])] = r
            if ids["event"]:
                cur.execute("SELECT e.record_id::text AS id, r.status, e.start_date, e.end_date, "
                            "NULL::date AS next_date, e.venue, e.city, e.state AS state_code, e.country "
                            "FROM event e JOIN record r ON r.record_id = e.record_id "
                            "WHERE e.record_id = ANY(%s::uuid[])", (ids["event"],))
                cols = [c.name for c in cur.description]
                for row in cur.fetchall():
                    r = dict(zip(cols, row))
                    live[("event", r["id"])] = r
    except Exception as exc:  # noqa: BLE001 - the index text is still an answer
        import sys
        print(f"Live record facts skipped: {exc}", file=sys.stderr)
        return hits
    out = []
    for h in hits:
        row = live.get((h.get("entity_type"), str(h.get("entity_id"))))
        if row is None:
            out.append(h)
            continue
        kind = h["entity_type"]
        lines = _live_lines(row, kind, today)
        # The index's own place stays when the live record has none.
        stale = ("Record status:", "Next date:", "When:") + (
            ("Location:",) if any(l.startswith("Location:") for l in lines) else ())
        old = _without_lines(h.get("doc_text") or "", stale)
        out.append({**h, "doc_text": "\n".join(lines + [old]).strip(),
                    "status": str(row.get("status") or "").lower() or None})
    return out


if __name__ == "__main__":
    import sys
    q = " ".join(sys.argv[1:]) or "who works on phosphogypsum?"
    print(f"Query: {q}\n")
    for i, hit in enumerate(retrieve(q), 1):
        print(f"{i:2}. [{hit['entity_type']:5}] {hit['name']}  "
              f"(score {hit['score']:.4f})")
