"""The UM6P / OCP background, for the platform's agents (18 Dec 2026).

Explore and Map and Ask read the same background as the backend agents, from the same
two files: ``ghus-backend/agents/common/um6p_profile.py`` and its ``um6p_profile.json``
(built from UM6P's institutional deck). This module loads that file, as
``src/same_record.py`` loads the duplicate rule, so there is one background to correct.
Pure Python: no database, no AI, no cost.

    from src import um6p_profile
    system = um6p_profile.with_context(system, "answer")
"""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

_RELATIVE = Path("agents") / "common" / "um6p_profile.py"
_MODULE = "ghus_um6p_profile"

# Explore and Map's paid stages (src/map_agent/costs.paid_message) by kind of task. The
# website search runs the query word for word and takes no background.
STAGE_ROLES = {
    "Planning": "plan", "People query planning": "plan", "Discovery proposal": "plan",
    "Verification": "judge", "Selection": "judge", "Web search": "judge",
}
NO_BACKGROUND_STAGES = frozenset({"Website search"})


def _source() -> Path:
    here = Path(__file__).resolve().parents[1] / "ghus-backend" / _RELATIVE
    if here.is_file():
        return here
    for name in ("GHUS_DATAFEED_PROJECT_ROOT", "GHUS_DISCOVERY_PROJECT_ROOT",
                 "GHUS_ADMISSION_PROJECT_ROOT"):
        root = os.environ.get(name)
        if root and (Path(root) / _RELATIVE).is_file():
            return Path(root) / _RELATIVE
    raise ImportError(f"the UM6P background is missing: {here}")


def _load():
    if _MODULE in sys.modules:
        return sys.modules[_MODULE]
    spec = importlib.util.spec_from_file_location(_MODULE, _source())
    module = importlib.util.module_from_spec(spec)
    sys.modules[_MODULE] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(_MODULE, None)
        raise
    return module


def with_context(system, role: str = "read"):
    return _load().with_context(system, role)


def context_text(role: str = "read") -> str:
    return _load().context_text(role)


def for_stage(system, stage: str | None):
    """Explore and Map: the background for a paid stage, or the prompt as it is."""
    if stage in NO_BACKGROUND_STAGES:
        return system
    return with_context(system, STAGE_ROLES.get(str(stage or ""), "read"))
