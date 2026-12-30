"""Ask's exact lookups (30 Dec 2026), from one real question on a copy of the new database.

"Which organizations are part of the Midwest hydrogen hub, and which national laboratory
takes part in it?" was looked up in the hub list only and answered "none", while the
alliance is a record that names its members; and what the question cost was recorded nowhere.
"""
import asyncio
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest

import backend.app as app_module
from src import generate, router, usage_ledger

SQL = "SELECT o.name FROM organization o"


def _reply(text, tokens_in, tokens_out):
    return SimpleNamespace(stop_reason="end_turn", content=[SimpleNamespace(type="text", text=text)],
                           usage=SimpleNamespace(input_tokens=tokens_in, output_tokens=tokens_out))


@pytest.fixture
def ask(monkeypatch):
    """Ask a question with the AI's replies and the database's rows given."""
    recorded, answered = [], []

    def stream(question, hits, on_usage=None, note=None):
        answered.append({"hits": hits, "note": note})
        yield "MACHH2 is an alliance; Argonne National Laboratory takes part."
        on_usage(generate.MODEL, SimpleNamespace(input_tokens=5000, output_tokens=200))

    def run(rows, hits=({"name": "MACHH2"},), fails=False):
        def run_sql(sql):
            if fails:
                raise RuntimeError("column does not exist")
            return ["name"], rows
        replies = iter([_reply(f"```sql\n{SQL}\n```", 3000, 90), _reply("The exact answer.", 400, 30)])
        client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: next(replies)))
        monkeypatch.setattr(router, "_get_client", lambda: client)
        monkeypatch.setattr(router, "planner_system", lambda: "plan")
        monkeypatch.setattr(app_module, "run_sql", run_sql)
        monkeypatch.setattr(app_module, "stream_answer", stream)
        monkeypatch.setattr(app_module, "retrieve", lambda q, **kw: list(hits))
        monkeypatch.setattr(app_module, "_ask_visible", lambda found: found)
        monkeypatch.setattr(app_module, "with_live_facts", lambda found: found)
        monkeypatch.setattr(app_module, "_parked_hits", lambda q, found, visible=None: [])
        monkeypatch.setattr(app_module, "_sources", lambda found: [h["name"] for h in found])
        monkeypatch.setattr(usage_ledger, "on_new_database", lambda: True)
        monkeypatch.setattr(usage_ledger, "record", lambda kind, **kw: recorded.append((kind, kw)))
        response = app_module.ask_stream(question="Who is in the Midwest hydrogen hub?", doc_id=None,
                                         history=None)

        async def drain():
            return [chunk async for chunk in response.body_iterator]
        said, meta = "", {}
        for event in asyncio.run(drain()):
            name, data = event.strip().split("\n", 1)
            data = json.loads(data.removeprefix("data: "))
            if name == "event: delta":
                said += data["text"]
            elif name == "event: meta":
                meta = data
        return SimpleNamespace(said=said, meta=meta, recorded=recorded, answered=answered)
    return run


@pytest.mark.parametrize("rows", [[], [(0,)], [(Decimal(0), None)]])
def test_a_lookup_that_finds_nothing_is_searched_by_meaning_too(ask, rows):
    out = ask(rows)
    assert "Argonne" in out.said and out.meta["mode"] == "semantic" and out.meta["sources"] == ["MACHH2"]
    assert out.answered[0]["note"] == router.NOTHING_FOUND_NOTE      # told the lookup found none


def test_a_lookup_that_finds_records_stays_the_exact_answer(ask):
    out = ask([("Argonne National Laboratory",)])
    assert (out.said, out.meta["mode"], out.answered) == ("The exact answer.", "sql", [])


def test_nothing_found_anywhere_still_gets_an_answer(ask):
    assert ask([], hits=()).said == "The exact answer."


def test_a_failed_lookup_is_not_reported_as_nothing_found(ask):
    assert ask([], fails=True).answered[0]["note"] is None


@pytest.mark.parametrize("rows, tokens", [([("Argonne",)], [3000, 400]), ([], [3000, 5000])])
def test_every_ai_call_of_a_question_is_recorded(ask, rows, tokens):
    out = ask(rows)
    assert [kind for kind, _ in out.recorded] == ["Ask"] * 2
    assert [kw["input_tokens"] for _, kw in out.recorded] == tokens
    assert all(kw["cost_usd"] > 0 for _, kw in out.recorded)
    assert len({kw["reference"] for _, kw in out.recorded}) == 2


def test_a_yes_or_no_and_a_name_are_answers_not_nothing():
    assert not router.found_nothing([(False,)])
    assert not router.found_nothing([("Argonne", 0)])
    assert not router.found_nothing([(0,), (0,)])


def test_the_note_reaches_the_answer_between_the_sources_and_the_question():
    text = generate._build_messages("Who?", [], "nothing matched")[0]["content"]
    assert text.index("SOURCES") < text.index("NOTE: nothing matched") < text.index("QUESTION: Who?")
    assert "NOTE" not in generate._build_messages("Who?", [])[0]["content"]
