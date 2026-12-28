"""The one duplicate rule, for the platform (GHUS, 8 Dec 2026).

Explore and Map and the Data Feed preview ask the same question as the backend's
final check: "is this the same record?". There is one answer, in one file:
``ghus-backend/agents/common/same_record.py``. This module loads that file (it is
pure Python: no database, no AI, no cost), so the platform cannot drift from it.

Use it like the backend module::

    from src import same_record
    same_record.organization(a, b).outcome == same_record.SAME
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

_RELATIVE = Path("agents") / "common" / "same_record.py"
_MODULE = "ghus_same_record"


def _source() -> Path:
    here = Path(__file__).resolve().parents[1] / "ghus-backend" / _RELATIVE
    if here.is_file():
        return here
    for name in ("GHUS_DATAFEED_PROJECT_ROOT", "GHUS_DISCOVERY_PROJECT_ROOT",
                 "GHUS_ADMISSION_PROJECT_ROOT"):
        root = os.environ.get(name)
        if root and (Path(root) / _RELATIVE).is_file():
            return Path(root) / _RELATIVE
    raise ImportError(f"the duplicate rule is missing: {here}")


def _load():
    if _MODULE in sys.modules:
        return sys.modules[_MODULE]
    spec = importlib.util.spec_from_file_location(_MODULE, _source())
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE] = module  # dataclasses look their module up while it loads
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(_MODULE, None)
        raise
    return module


_rule = _load()

SAME, POSSIBLE, OTHER_EDITION, DIFFERENT = _rule.SAME, _rule.POSSIBLE, _rule.OTHER_EDITION, _rule.DIFFERENT
Verdict, Match = _rule.Verdict, _rule.Match
organization, event, person, compare = _rule.organization, _rule.event, _rule.person, _rule.compare
best_match, pairs, add_sectors, block_keys = _rule.best_match, _rule.pairs, _rule.add_sectors, _rule.block_keys
site, page, is_homepage, is_front_page = _rule.site, _rule.page, _rule.is_homepage, _rule.is_front_page
org_key, event_key, person_key, plain = _rule.org_key, _rule.event_key, _rule.person_key, _rule.plain
acronym_of, is_acronym_pair, same_person_name = _rule.acronym_of, _rule.is_acronym_pair, _rule.same_person_name
