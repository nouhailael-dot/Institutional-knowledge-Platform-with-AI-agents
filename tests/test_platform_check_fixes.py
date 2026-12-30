"""Faults found by the full check of the platform on the new database (29 Dec 2026)."""
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def test_the_server_starts_without_loading_the_embedding_library():
    code = "import sys; import src.embed, src.retrieve; sys.exit('voyageai' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=120).returncode == 0


def test_the_embedding_client_loads_without_the_libraries_compass_never_uses():
    code = ("import os, sys; os.environ['VOYAGE_API_KEY'] = 'stand-in'; from src import embed; "
            "embed._get_client(); heavy = ('transformers', 'sentence_transformers', 'torch'); "
            # Neither loaded, nor left blocked for the code that does need them.
            "sys.exit(any(name in sys.modules for name in heavy))")
    assert subprocess.run([sys.executable, "-c", code], cwd=ROOT, timeout=120).returncode == 0


def test_the_local_launcher_uses_a_python_that_exists(tmp_path):
    from scripts.run_new_database_local import _backend_python
    assert _backend_python(tmp_path) == sys.executable
    own = tmp_path / ".venv" / "Scripts" / "python.exe"
    own.parent.mkdir(parents=True)
    own.touch()
    assert _backend_python(tmp_path) == str(own)


def _asked(monkeypatch, fail_after_text):
    from backend import app as app_module

    def answer(*_args, **_kwargs):
        if fail_after_text:
            yield "The FIPR Institute works on"
        raise RuntimeError("Error code: 400 - {'type': 'error', 'error': {'message': "
                           "'Your credit balance is too low'}}")
    monkeypatch.setattr(app_module, "plan", lambda q, on_usage=None: ("semantic", None))
    monkeypatch.setattr(app_module, "retrieve", lambda q: [{"name": "FIPR", "entity_id": "1",
                                                            "entity_type": "actor", "doc_text": "x"}])
    for name, value in (("_ask_visible", lambda hits: hits), ("_earlier_records", lambda turns, hits: []),
                        ("with_live_facts", lambda hits: hits), ("_parked_hits", lambda *a: []),
                        ("_sources", lambda *a: []), ("stream_answer", answer)):
        monkeypatch.setattr(app_module, name, value)
    import asyncio

    async def read():
        response = app_module.ask_stream("Who works on phosphate?", None, None)
        return "".join([part async for part in response.body_iterator])
    return asyncio.run(read())


@pytest.mark.parametrize("fail_after_text", [False, True])
def test_ask_says_why_it_could_not_answer(monkeypatch, fail_after_text):
    said = _asked(monkeypatch, fail_after_text)
    assert "run out of credit" in said and "Error code" not in said
    assert ("could not finish this answer" in said) is fail_after_text
    assert said.rstrip().endswith("event: done\ndata: {}")
