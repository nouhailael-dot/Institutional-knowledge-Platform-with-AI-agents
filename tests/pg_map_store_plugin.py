"""Run the map store's own tests against the new database's store (8 Dec 2026).

    WRITER_TEST_DATABASE_URL=postgresql://...local test database... \\
      .venv/bin/python -m pytest -p tests.pg_map_store_plugin tests/test_map_budget.py ...

Each test module's RunStore becomes PgRunStore on that throwaway local database; every
SQLite path a test uses is its own namespace, so tests never see each other's maps.
Never point it at the new Supabase project or the live one.
"""
import os

import pytest

URL = os.environ.get("WRITER_TEST_DATABASE_URL", "")


class _Store:
    def __new__(cls, path=None):
        from src.map_agent.pg_run_store import PgRunStore
        if not URL or "supabase" in URL:
            raise RuntimeError("Set WRITER_TEST_DATABASE_URL to a local throwaway database.")
        name = str(path)
        return PgRunStore(URL, namespace=name if name.startswith("test:") else f"test:{name}:{os.getpid()}")


@pytest.hookimpl(tryfirst=True)
def pytest_runtest_setup(item):
    module = item.module
    if hasattr(module, "RunStore"):
        module.RunStore = _Store
