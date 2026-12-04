"""Embed every assembled doc with Voyage and store it in search_doc.

Build step — run offline, once, and re-run whenever the source data changes:
    python -m src.embed

Idempotent: uses INSERT ... ON CONFLICT so re-running replaces rows in place
rather than duplicating them, and only records whose text changed are embedded
again. Safe to run as many times as you like.

The `embed_texts` helper is shared with retrieve.py so the query and the
documents are embedded by the exact same model — mismatched models would make
cosine distances meaningless.
"""

import hashlib
import os

import voyageai

from src.assemble import assemble_all
from src.db import get_connection

MODEL = "voyage-3"          # 1024-dim output, matches search_doc.embedding
BATCH = 128                 # Voyage accepts up to 128 texts per request

_client = None


def _get_client() -> voyageai.Client:
    global _client
    if _client is None:
        if not os.environ.get("VOYAGE_API_KEY"):
            raise RuntimeError("VOYAGE_API_KEY is not set. Add it to .env.")
        _client = voyageai.Client()  # reads VOYAGE_API_KEY from env
    return _client


def embed_texts(texts: list[str], input_type: str) -> list[list[float]]:
    """Embed a list of texts. input_type is 'document' when indexing and
    'query' when searching — Voyage optimizes the vector differently for each."""
    client = _get_client()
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


if __name__ == "__main__":
    n = build_index()
    with get_connection() as conn, conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM search_doc")
        stored = cur.fetchone()[0]
    print(f"Done. Embedded {n} new or changed docs; search_doc now holds {stored} rows.")
