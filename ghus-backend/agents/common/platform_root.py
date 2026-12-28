"""The repository root on the path, for the platform's shared packages (``writer``,
``page_reader``) that the backend uses too (16 Dec 2026).

Appended last: the backend's own ``src`` package must keep winning over the platform's.
"""
from __future__ import annotations

import sys
from pathlib import Path

REPO = str(Path(__file__).resolve().parents[3])


def on_path() -> None:
    if REPO not in sys.path:
        sys.path.append(REPO)
