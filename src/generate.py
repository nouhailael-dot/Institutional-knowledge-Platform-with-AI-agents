"""Turn retrieved entities + a question into a CITED answer.

Runs on the Claude API — the decided stack (CLAUDE.md). The LLM is isolated to
this one file: to trade quality for cost, change MODEL to SONNET or HAIKU
(src/claude_models.py, which also sets each model's effort and request rules);
to fall back to the free Groq path, restore the Groq client.

The non-negotiable rules from CLAUDE.md are enforced in the system prompt:
  - Every fact must cite the entity it came from.
  - If the retrieved context doesn't answer the question, SAY SO — never guess.
    A confidently-wrong answer destroys the team's trust in the map.
"""

import os

import anthropic
from dotenv import load_dotenv

from src.claude_models import HAIKU, OPUS, SONNET, apply_model_rules, declined, tell_usage

load_dotenv()

MODEL = OPUS   # most capable; -> SONNET / HAIKU to cut cost
MAX_TOKENS = 2048   # the answer; room for thinking is added (claude_models)
CONDENSE_MODEL = HAIKU   # cheap: only rewrites a follow-up into a standalone Q
# The Ask -> Build the Map handoff runs once per click and decides which filters a
# paid map enforces. On Haiku a constraint set early in the thread was dropped in
# 1 of 3 runs; on Sonnet it held 5 of 5. Reliability is worth the cents here.
HANDOFF_MODEL = SONNET

_client = None


_CONDENSE_SYSTEM = """\
You rewrite a follow-up question into a single, self-contained question using the \
conversation so far. Resolve references like "those", "them", "that hub" to the \
specific entities discussed, and carry over any filters implied by context \
(location, TRL, sector). Preserve the user's intent exactly. Output ONLY the \
rewritten question — no preamble. If the follow-up already stands on its own, \
return it unchanged."""


def condense_question(history: list[dict], question: str, on_usage=None) -> str:
    """Turn a follow-up into a standalone query. `history` = [{'q':..,'a':..}, ...].

    Runs on a cheap model. Returns `question` unchanged when there's no history
    or on any error (fail open — a literal search beats a crash).
    """
    if not history:
        return question
    convo = "\n\n".join(f"User: {h.get('q','')}\nAssistant: {h.get('a','')}"
                        for h in history[-3:])
    user = f"{convo}\n\nFollow-up: {question}\n\nStandalone question:"
    try:
        resp = _get_client().messages.create(**apply_model_rules(dict(
            model=CONDENSE_MODEL, max_tokens=256,
            system=_with_background(_CONDENSE_SYSTEM), messages=[{"role": "user", "content": user}])))
        tell_usage(on_usage, CONDENSE_MODEL, resp)
        if declined(resp):
            return question
        out = "".join(b.text for b in resp.content if b.type == "text").strip()
        return out or question
    except Exception:
        return question


_HANDOFF_SYSTEM = """\
An Ask conversation ran out of database coverage and the user now wants to \
research the topic on the open web. Read the WHOLE conversation and separate what \
they narrowed to, so none of it has to be retyped.

A constraint set at any point in the conversation counts, even if it was never \
repeated.

Constraints come ONLY from what the USER wrote. The DATABASE ANSWER lines show \
what the database happened to contain - never turn them into a filter. If the \
answers mention organizations in one state and the user asks about another, the \
geography is only the one the user asked about. Use the answers solely to \
understand what the user's words refer to ("those", "them").

Only a stated restriction is must_be or exclude ("startups only", "not \
corporate labs", "in Ohio"). Something the user merely ASKED about ("do any of them \
have EU funding?") shows interest, not a requirement — it is at most \
a prefer entry.

- topic: the subject matter alone, as a short noun phrase. Do not repeat anything \
that belongs in must_be, exclude or prefer.
- must_be: pass/fail conditions the user stated - organization kind, geography. \
One condition per entry.
- exclude: what the user ruled out.
- prefer: what the user leaned toward without requiring it.
- result_limit: only if the user named a number, else 0.
- known_actors: organizations the database answers cited. These are background, \
not part of the request.

in_scope is false only when the topic is not about research organizations, \
people or events at all. Running out of database coverage is exactly when this \
helps, so that alone is never out of scope."""

_HANDOFF_TOOL = {
    "name": "submit_handoff",
    "description": "Report what the conversation established. Call exactly once.",
    "input_schema": {
        "type": "object",
        "properties": {
            "in_scope": {"type": "boolean"},
            "topic": {"type": "string"},
            "must_be": {"type": "array", "items": {"type": "string"}},
            "exclude": {"type": "array", "items": {"type": "string"}},
            "prefer": {"type": "array", "items": {"type": "string"}},
            "result_limit": {"type": "integer"},
            "known_actors": {"type": "array", "items": {"type": "string"}},
            "reason": {"type": "string",
                       "description": "One sentence, only when in_scope is false."},
        },
        "required": ["in_scope", "topic"],
    },
}


def ask_handoff(history: list[dict], on_usage=None) -> dict:
    """What an Ask conversation established, for Build a Map to start from.

    `history` = [{'q':..,'a':..,'sources':[names]}, ...] — the WHOLE thread, not a
    recent window: a constraint set early and never repeated still counts.

    Returns the editable rows plus background. Raises rather than guessing: a
    silently empty handoff would send the user to the map page with nothing.
    """
    convo = "\n\n".join(
        f"USER: {turn.get('q','')}\nDATABASE ANSWER (context only, never a filter): {turn.get('a','')}"
        + (f"\n[cited from database: {', '.join(turn.get('sources') or [])}]"
           if turn.get("sources") else "")
        for turn in (history or []))
    resp = _get_client().messages.create(**apply_model_rules(dict(
        model=HANDOFF_MODEL, max_tokens=2048, system=_with_background(_HANDOFF_SYSTEM),
        tools=[_HANDOFF_TOOL],
        messages=[{"role": "user", "content": convo[:24000]}])))
    tell_usage(on_usage, HANDOFF_MODEL, resp)
    for block in resp.content:
        if block.type == "tool_use" and block.name == "submit_handoff":
            data = block.input
            rows = {key: [str(v).strip() for v in (data.get(key) or []) if str(v).strip()]
                    for key in ("must_be", "exclude", "prefer", "known_actors")}
            limit = data.get("result_limit") or 0
            return {"in_scope": bool(data.get("in_scope")),
                    "topic": str(data.get("topic") or "").strip(),
                    "result_limit": limit if isinstance(limit, int) and 0 < limit <= 50 else 0,
                    "reason": str(data.get("reason") or "").strip(), **rows}
    raise RuntimeError("no handoff returned")


def _get_client() -> anthropic.Anthropic:
    global _client
    if _client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise RuntimeError("ANTHROPIC_API_KEY is not set. Add it to .env.")
        _client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY from env
    return _client


# Rules 2-5 and 8 (30 Nov 2026, Ask tests of 27 Nov): most Compass records are
# Parked, not Verified; past events were called upcoming; non-US and group records
# were listed; follow-ups called earlier records missing; sources were repeated.
SYSTEM_PROMPT = """\
You are the UM6P Global Hubs research assistant. You answer questions from \
Compass, the team's database of US institutions, national labs, funders, \
ventures, hubs and events tracked for partnership-building.

You will be given a numbered list of SOURCES, followed by a question. Today is \
{today}. Follow these rules exactly:

1. Answer ONLY from the provided sources. Do not use outside knowledge.
2. Record status. Each Compass record gives its "Record status". Call a record \
verified only when its status is Verified. A Parked or Imported record is in \
Compass but not yet verified by the team: say so the first time you name it, \
e.g. "(parked, not yet verified)". Never describe an answer as coming from a \
verified database.
3. Event dates. Use each event's "When" line. A past event is past: never call it \
upcoming or next; name it only as a past edition. If the date is not confirmed, \
say so. Never give a date the sources do not give.
4. Country. Compass tracks US organizations. Unless the question asks about \
another country, leave non-US records out of the answer; if one is still \
relevant, say its country.
5. Some descriptions say the record is an aggregate, a category label or a group \
of organizations. If the name itself is a group (e.g. "Carbon Removal Startups", \
"Hydropower Operators"), leave it out: it is not an organization. If the name is \
one organization (e.g. "Argonne National Laboratory"), you may name it, but say \
Compass holds no description of it and use nothing from that description.
6. Citing. Name each record in bold the first time you use it; that is its \
citation. Do not add "(source: …)" after sentences and do not cite the same \
record twice. For the user's document, say "your document" once, where you first \
use it; never cite passage numbers.
7. If the sources do not contain the answer, say plainly: "Compass doesn't hold \
enough information to answer this." Do not guess or fabricate. When you list what \
Compass holds on a subject, say it is what Compass holds, not everything that \
exists.
8. Earlier in the conversation. Records named in earlier answers are given again \
when they are found, marked NAMED EARLIER. Never say a record named earlier is \
missing from Compass; if it is not among these sources, leave it out.
9. Be concise and factual. Lead with the direct answer, then supporting detail. \
When several records are relevant, group or list them clearly.
10. Never explain how the search or retrieval worked — no commentary on query \
matching, text patterns, false positives, or why certain results were included \
or excluded. Just answer the question.
11. Some sources may be marked FROM A SAVED MAP: organizations a teammate parked \
in a saved map that are not in Compass. Give the Compass answer first. Then, only \
if those sources are relevant, add a short separate part headed "Parked in a \
saved map", naming each one and the map it came from.
"""


def _with_background(system):
    """Ask reads questions with the UM6P / OCP background (18 Dec 2026, src/um6p_profile)."""
    from src import um6p_profile

    return um6p_profile.with_context(system, "answer")


def _system() -> str:
    import datetime
    return SYSTEM_PROMPT.replace("{today}", datetime.date.today().isoformat())


def _format_context(entities: list[dict]) -> str:
    """Render retrieved entities into a numbered block for the prompt."""
    blocks = []
    for i, e in enumerate(entities, 1):
        if e.get("entity_type") == "uploaded_document":
            blocks.append(f"[SOURCE {i}] Your document (excerpt)\n{e['doc_text']}")
            continue
        label = (f" — FROM A SAVED MAP, not in Compass; the map \"{e.get('map') or 'untitled'}\""
                 if e.get("parked") else "")
        if e.get("earlier"):
            label += " — NAMED EARLIER in this conversation"
        blocks.append(f"[SOURCE {i}] {e['name']} ({e['entity_type']}){label}\n"
                      f"{e['doc_text']}")
    return "\n\n".join(blocks)


def _build_messages(question: str, entities: list[dict], note: str | None = None) -> list[dict]:
    context = _format_context(entities) if entities else "(no sources retrieved)"
    note = f"NOTE: {note}\n\n" if note else ""
    user_content = f"SOURCES:\n\n{context}\n\n---\n\n{note}QUESTION: {question}"
    return [{"role": "user", "content": user_content}]


def answer_question(question: str, entities: list[dict]) -> str:
    """Non-streaming: return the full cited answer as a string."""
    resp = _get_client().messages.create(**apply_model_rules(dict(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=_with_background(_system()),
        messages=_build_messages(question, entities),
    )))
    return declined(resp) or "".join(b.text for b in resp.content if b.type == "text")


def stream_answer(question: str, entities: list[dict], on_usage=None, note: str | None = None):
    """Streaming: yield answer text chunks as they arrive (used by the UI).
    ``note`` is what the answer must know beyond its sources (router.NOTHING_FOUND_NOTE).
    ``on_usage(model, usage)`` receives the answer's token usage once it ends."""
    with _get_client().messages.stream(**apply_model_rules(dict(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        system=_with_background(_system()),
        messages=_build_messages(question, entities, note),
    ), streaming=True)) as stream:
        wrote = False
        for text in stream.text_stream:
            wrote = wrote or bool(text)
            yield text
        final = stream.get_final_message()
        if not wrote and declined(final):
            yield declined(final)   # a declined question reads as one plain sentence
        if on_usage is not None:
            try:
                on_usage(MODEL, final.usage)
            except Exception:  # noqa: BLE001 - recording usage never breaks an answer
                pass


if __name__ == "__main__":
    import sys
    from src.retrieve import retrieve

    q = " ".join(sys.argv[1:]) or "Who works on phosphogypsum?"
    hits = retrieve(q)
    print(f"Q: {q}\n")
    print(answer_question(q, hits))
    print("\nSources:", ", ".join(h["name"] for h in hits))
