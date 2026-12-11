"""The scheduled Monitor runs, started by the server itself (11 Dec 2026).

A Monitor request saved with a frequency (daily, weekly, monthly) has a next run date.
Its first run starts when it is created (when it starts today) and anyone can press
Run now; this module starts the later ones. On a timer inside the platform's server, as
the deleted-records cleanup does (backend/purge_scheduler.py), it asks the request
runner for every request whose next run has come and runs them - the same runner, the
same database and the same spending limits as Run now (``DiscoveryBridge.run_due``):

    GHUS_REQUEST_SCHEDULE_MODE=off       (default) never runs
    GHUS_REQUEST_SCHEDULE_MODE=dry-run   checks on the timer, logs what is due, runs nothing
    GHUS_REQUEST_SCHEDULE_MODE=live      runs what is due (paid searches and reads)

    GHUS_REQUEST_SCHEDULE_INTERVAL_HOURS       how often it checks (default 1)
    GHUS_REQUEST_SCHEDULE_FIRST_DELAY_MINUTES  after the server starts (default 5)

Checking every hour runs nothing twice: a request is due only when its next run date has
come, each run moves that date on, and a request already running is refused. A server
that was asleep catches up at its next check. "live" is the platform owner's standing
go-ahead for requests that people saved with a schedule (AGENTS.md rule 3, 11 Dec 2026).
"""

from __future__ import annotations

import json
import logging
import os
import threading

logger = logging.getLogger(__name__)

MODES = ("off", "dry-run", "live")


def schedule_mode() -> str:
    mode = os.environ.get("GHUS_REQUEST_SCHEDULE_MODE", "off").strip().lower() or "off"
    if mode not in MODES:
        logger.warning("GHUS_REQUEST_SCHEDULE_MODE=%r is not one of %s; scheduled runs stay off.", mode, MODES)
        return "off"
    return mode


def _number(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except ValueError:
        return default


class RequestScheduler:
    """Starts the Monitor requests whose next run has come, from a background thread."""

    def __init__(self, *, bridge, mode: str | None = None, interval_hours: float | None = None,
                 first_delay_minutes: float | None = None):
        self.bridge = bridge                  # DiscoveryBridge: the runner Run now uses
        self.mode = mode or schedule_mode()
        self.interval_s = 3600 * (interval_hours if interval_hours is not None
                                  else _number("GHUS_REQUEST_SCHEDULE_INTERVAL_HOURS", 1))
        self.first_delay_s = 60 * (first_delay_minutes if first_delay_minutes is not None
                                   else _number("GHUS_REQUEST_SCHEDULE_FIRST_DELAY_MINUTES", 5))
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_report: dict | None = None

    def run_once(self) -> dict:
        """One check in the configured mode. Never raises."""
        if self.mode == "off":
            return {"skipped": "GHUS_REQUEST_SCHEDULE_MODE is off"}
        try:
            report = self.bridge.run_due(live=self.mode == "live")
        except Exception as exc:  # noqa: BLE001 - the next check tries again
            report = {"ok": False, "live": self.mode == "live", "error": f"{type(exc).__name__}: {exc}"[:400]}
        self.last_report = report
        due = report.get("would_run")
        if report.get("error"):
            logger.warning("Scheduled runs (%s): %s", self.mode, report["error"])
        elif due:
            logger.info("Scheduled runs (dry-run): due now: %s",
                        json.dumps([d.get("title") for d in due], default=str))
        elif report.get("started") or report.get("skipped"):
            logger.info("Scheduled runs (live): %s", report.get("skipped") or "started the due requests")
        return report

    def start(self) -> bool:
        if self.mode == "off" or self._thread is not None:
            return False
        self._thread = threading.Thread(target=self._loop, name="ghus-request-schedule", daemon=True)
        self._thread.start()
        logger.info("Scheduled Monitor runs (%s): first check in %.0f min, then every %.1f h.",
                    self.mode, self.first_delay_s / 60, self.interval_s / 3600)
        return True

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        wait = self.first_delay_s
        while not self._stop.wait(wait):
            self.run_once()
            wait = max(self.interval_s, 60)
