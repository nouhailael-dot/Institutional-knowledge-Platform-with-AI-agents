"""Embed every assembled doc with Voyage and store it in search_doc.

Build step — run offline, once, and re-run whenever the source data changes:
    python -m src.embed
Free refresh of the text and keyword index only (no Voyage call; dry run unless --apply):
    python -m src.embed --text-only [--apply]

Idempotent: uses INSERT ... ON CONFLICT so re-running replaces rows in place
rather than duplicating them, and only records whose text changed are embedded
again. Safe to run as many times as you like.

The `embed_texts` helper is shared with retrieve.py so the query and the
documents are embedded by the exact same model — mismatched models would make
cosine distances meaningless.
"""

import hashlib
import os
import sys
import threading

from src.assemble import assemble_all
from src.db import get_connection

MODEL = "voyage-3"          # 1024-dim output, matches search_doc.embedding
BATCH = 128                 # Voyage accepts up to 128 texts per request

_client = None
_loading = threading.Lock()


def _voyageai():
    """The voyageai package, without two libraries it can use but Compass never does.

    Its text splitter loads transformers and sentence_transformers when they are installed
    (they are, for entity resolution): ~45 s on a PC, before the server starts or on the
    first question. Hidden while it loads, as if not installed, it takes ~5 s; other code
    can still import them afterwards (29 Dec 2026)."""
    with _loading:
        hidden = [n for n in ("transformers", "sentence_transformers") if n not in sys.modules]
        for name in hidden:
            sys.modules[name] = None
        try:
            import voyageai
        finally:
            for name in hidden:
                sys.modules.pop(name, None)
    return voyageai


# A question waits this long for its vector, then the words alone are searched (31 Dec 2026:
# with the service not answering, a question took 75 seconds and got no answer at all).
QUERY_TIMEOUT_SECONDS = 12
_query_client = None


def _get_query_client():
    global _query_client
    if _query_client is None:
        if not os.environ.get("VOYAGE_API_KEY"):
            raise RuntimeError("VOYAGE_API_KEY is not set. Add it to .env.")
        _query_client = _voyageai().Client(timeout=QUERY_TIMEOUT_SECONDS, max_retries=1)
    return _query_client


def _get_client():
    global _client
    if _client is None:
        if not os.environ.get("VOYAGE_API_KEY"):
            raise RuntimeError("VOYAGE_API_KEY is not set. Add it to .env.")
        _client = _voyageai().Client()  # reads VOYAGE_API_KEY from env
    return _client


def embed_texts(texts: list[str], input_type: str) -> list[list[float]]:
    """Embed a list of texts. input_type is 'document' when indexing and
    'query' when searching — Voyage optimizes the vector differently for each."""
    client = _get_query_client() if input_type == "query" else _get_client()
    out: list[list[float]] = []
    for i in range(0, len(texts), BATCH):
        chunk = texts[i:i + BATCH]
        resp = client.embed(chunk, model=MODEL, input_type=input_type)
        out.extend(resp.embeddings)
    return out


def _to_pgvector(vec: list[float]) -> str:
    """pgvector accepts a bracketed string literal cast to ::vector."""
    return "[" + ",".join(str(x) for x in vec) + "]"


def build_index() -> int:
    """Index every live record. Only records whose text changed since the last
    build are sent to Voyage (content_sha256), so a rebuild pays for changes only."""
    docs = assemble_all()
    if not docs:
        raise RuntimeError("No documents assembled; search index was left unchanged.")
    for d in docs:
        d["sha"] = hashlib.sha256(d["doc_text"].encode("utf-8")).hexdigest()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT record_id::text, content_sha256 FROM search_doc")
        indexed = dict(cur.fetchall())
    changed = [d for d in docs if indexed.get(str(d["entity_id"])) != d["sha"]]
    print(f"Assembled {len(docs)} docs; {len(changed)} new or changed. Embedding with {MODEL} ...")

    embeddings = embed_texts([d["doc_text"] for d in changed], input_type="document") if changed else []
    if len(embeddings) != len(changed) or any(not embedding for embedding in embeddings):
        raise RuntimeError("Incomplete embeddings; search index was left unchanged.")

    upsert = """
        INSERT INTO search_doc (record_id, doc_text, embedding, doc_tsv, content_sha256, indexed_at)
        VALUES (%s, %s, %s::vector, to_tsvector('english', %s), %s, now())
        ON CONFLICT (record_id) DO UPDATE SET
            doc_text       = EXCLUDED.doc_text,
            embedding      = EXCLUDED.embedding,
            doc_tsv        = EXCLUDED.doc_tsv,
            content_sha256 = EXCLUDED.content_sha256,
            indexed_at     = EXCLUDED.indexed_at
    """
    with get_connection() as conn, conn.cursor() as cur:
        for d, emb in zip(changed, embeddings):
            cur.execute(upsert, (d["entity_id"], d["doc_text"], _to_pgvector(emb),
                                 d["doc_text"], d["sha"]))
        # Drop the documents of records that are no longer live (deleted, merged,
        # Rejected), so Ask never cites them.
        cur.execute("DELETE FROM search_doc WHERE NOT (record_id = ANY(%s::uuid[]))",
                    ([str(d["entity_id"]) for d in docs],))
        conn.commit()
    return len(changed)


def refresh_text(*, apply: bool = False) -> dict:
    """Free refresh (14 Dec 2026): bring every record's text and keyword index up to date
    without calling Voyage. A record already indexed keeps its old vector (and its old
    content_sha256, so the next paid build still re-embeds it); a record not yet indexed
    is added without a vector (found by keyword only until then); records no longer live
    are dropped. Dry run unless ``apply``."""
    docs = assemble_all()
    if not docs:
        raise RuntimeError("No documents assembled; search index was left unchanged.")
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT record_id::text, doc_text, content_sha256 FROM search_doc")
        rows = cur.fetchall()
        indexed = {r[0]: r[1] for r in rows}
        embedded = {r[0]: r[2] for r in rows}
        live = {str(d["entity_id"]) for d in docs}
        changed = [d for d in docs if str(d["entity_id"]) in indexed
                   and indexed[str(d["entity_id"])] != d["doc_text"]]
        added = [d for d in docs if str(d["entity_id"]) not in indexed]
        dropped = [rid for rid in indexed if rid not in live]
        report = {"apply": apply, "records": len(docs), "text_changed": len(changed),
                  "added_without_vector": len(added), "dropped": len(dropped),
                  # What the next paid build sends to Voyage (its own rule, content_sha256),
                  # counting texts refreshed by an earlier free run as well.
                  "still_to_embed": sum(embedded.get(str(d["entity_id"])) != hashlib.sha256(
                      d["doc_text"].encode("utf-8")).hexdigest() for d in docs)}
        if apply:
            for d in changed:
                cur.execute("""UPDATE search_doc SET doc_text = %s, doc_tsv = to_tsvector('english', %s),
                                      indexed_at = now() WHERE record_id = %s""",
                            (d["doc_text"], d["doc_text"], d["entity_id"]))
            for d in added:
                cur.execute("""INSERT INTO search_doc (record_id, doc_text, doc_tsv, indexed_at)
                               VALUES (%s, %s, to_tsvector('english', %s), now())""",
                            (d["entity_id"], d["doc_text"], d["doc_text"]))
            if dropped:
                cur.execute("DELETE FROM search_doc WHERE record_id = ANY(%s::uuid[])", (dropped,))
            conn.commit()
    return report


if __name__ == "__main__":
    if "--text-only" in sys.argv:
        print(refresh_text(apply="--apply" in sys.argv))
        raise SystemExit(0)
    n = build_index()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM search_doc")
        stored = cur.fetchone()[0]
    print(f"Done. Embedded {n} new or changed docs; search_doc now holds {stored} rows.")
