"""Fail-closed bridge from the Discovery page to GHUS discovery requests.

The platform never writes discovery requests itself. Every read and write goes
through the backend's own command, ``python -m agents.collection.discovery_requests``,
which validates with the same rules the scheduler and the database use. This is
the pattern Review uses for admission (``src/review/admission.py``).

Configuration:
    GHUS_DISCOVERY_PROJECT_ROOT      backend checkout (falls back to
                                     GHUS_ADMISSION_PROJECT_ROOT)
    GHUS_DISCOVERY_PYTHON            its Python (falls back to GHUS_ADMISSION_PYTHON)
    DISCOVERY_REQUESTS_DATABASE_URL  where requests are kept
    GHUS_AGENT_CONTACT_EMAIL         contact address the agents give websites;
                                     reading pages refuses without it, so live
                                     runs and checks are stopped here first

Unconfigured, the page says so and nothing is read or written.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import copy
import functools
import threading
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any, Callable

ACTIONS = ("pause", "resume", "cancel")
# On the new database (schema ``directory``) each backend command has its counterpart that
# reads and writes the new tables (9 Dec 2026). Commands not listed have none yet.
NEW_DATABASE_COMMANDS = {
    "agents.collection.actor_updates": "agents.collection.directory_updates",
    "agents.collection.discovery_requests": "agents.collection.directory_requests",
}

def _owner(owner: str | None) -> list[str]:
    """``--owner``: on the new database, the account a request or a check belongs to (only
    that person sees and changes it). Nothing on the old tables, which keep their own."""
    if not owner or not on_new_database():
        return []
    if not _UUID.match(str(owner)):
        raise DiscoveryBridgeError("unknown account", rejected=True)
    return ["--owner", str(owner)]


def on_new_database() -> bool:
    from src.db import DATABASE_SCHEMA
    return DATABASE_SCHEMA == "directory"


_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_CHECK_ID = re.compile(r"^[0-9a-f]{32}$")
_KEYS = re.compile(r"^[a-z0-9_]+(,[a-z0-9_]+)*$")
_SECTOR = re.compile(r"^[A-Za-z0-9_-]{1,20}$")
UPDATE_SCOPES = ("topic", "general", "missing", "outdated", "specific")
UPDATE_DEPTHS = ("light", "deep")
CONTACT_ENV = "GHUS_AGENT_CONTACT_EMAIL"


def _require_contact() -> None:
    """The backend refuses to read any page without a contact address, but only
    after the paid search has run. Say so before anything is searched."""
    if not os.environ.get(CONTACT_ENV, "").strip():
        raise DiscoveryBridgeError(
            f"Discovery needs a contact address before it reads websites: add {CONTACT_ENV}="
            "<address> to .env and restart. Nothing was searched or charged.", rejected=True)


def _update_arguments(actor_id: str, options: dict[str, Any]) -> list[str]:
    """Command-line arguments for one actor update, checked before they leave."""
    if not _UUID.match(actor_id or ""):
        raise DiscoveryBridgeError("unknown organization", rejected=True)
    scope = str(options.get("scope") or "general")
    depth = str(options.get("depth") or "light")
    if scope not in UPDATE_SCOPES or depth not in UPDATE_DEPTHS:
        raise DiscoveryBridgeError("unknown update scope or depth", rejected=True)
    arguments = ["--actor-id", actor_id, "--scope", scope, "--depth", depth]
    topic = str(options.get("topic") or "")
    if topic:
        if not _SECTOR.match(topic):
            raise DiscoveryBridgeError("unknown sector", rejected=True)
        arguments += ["--topic", topic]
    for name in ("fields", "categories"):
        value = ",".join(str(v).strip() for v in options.get(name) or () if str(v).strip())
        if value:
            if not _KEYS.match(value):
                raise DiscoveryBridgeError(f"unknown {name}", rejected=True)
            arguments += [f"--{name}", value]
    focus = " ".join(str(options.get("focus") or "").split())[:200]
    if focus:
        arguments += ["--focus", focus]
    return arguments


class DiscoveryBridgeError(RuntimeError):
    """The request could not be carried out. ``rejected`` means GHUS refused it."""

    def __init__(self, message: str, *, rejected: bool = False):
        super().__init__(message)
        self.rejected = rejected


# How long a started request reads "Running" before its run record appears.
STARTING_FOR_S = 20 * 60
# Run now when the host already runs as many as it may (12 Nov 2026): the
# request waits its turn; the queue is checked this often.
QUEUE_POLL_S = 15
# 12 Nov 2026 (GHUS): everyone may run requests at the same time, and each
# person up to two at once. No team-wide number: a run waits only when the host
# has no memory left for another (each run is a process of its own, about
# 160 MB at start and more while it reads pages).
DEFAULT_RUNS_PER_PERSON = 2
DEFAULT_RUN_MEMORY_MB = 400


def _env_int(name: str, default: int | None) -> int | None:
    raw = str(os.environ.get(name) or "").strip()
    if not raw:
        return default
    try:
        return max(1, int(raw))
    except ValueError:
        return default


def runs_per_person() -> int:
    return _env_int("GHUS_RUNS_PER_PERSON", DEFAULT_RUNS_PER_PERSON)


def parallel_runs() -> int | None:
    """A team-wide cap only when the host sets one (GHUS_MAX_PARALLEL_RUNS); none by default."""
    return _env_int("GHUS_MAX_PARALLEL_RUNS", None)


def run_memory_mb() -> int:
    return _env_int("GHUS_RUN_MEMORY_MB", DEFAULT_RUN_MEMORY_MB)


def _read_int(path: str) -> int | None:
    try:
        raw = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return int(raw) if raw.isdigit() else None


def memory_headroom_mb() -> int | None:
    """Memory still free for this service, in MB; None when it cannot be told (not Linux).

    The container's own limit first (cgroup v2, then v1), else the machine's
    available memory. A container reads the machine's memory in /proc, not its
    own limit, so the cgroup comes first.
    """
    for limit_file, used_file in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                                  ("/sys/fs/cgroup/memory/memory.limit_in_bytes",
                                   "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        limit, used = _read_int(limit_file), _read_int(used_file)
        if limit and used is not None and limit < 1 << 60:
            return max(0, (limit - used) // (1024 * 1024))
    try:
        for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    except (OSError, ValueError, IndexError):
        pass
    return None


def _epoch(value: Any) -> float:
    try:
        return datetime.fromisoformat(str(value).replace(" ", "T")).timestamp()
    except (TypeError, ValueError):
        return 0.0


# agents/collection/subscription_runner._ADVISORY_LOCK: one runner at a time.
RUNNER_LOCK = 550_001
RUNNABLE_STATUSES = ("active", "paused")


def run_refusal(state: dict[str, Any] | None) -> str | None:
    """Why "Run now" cannot start, in words for the page; None when it can.

    Without this the button answered "started" and the runner then refused in
    the background: an ended request, or another run already going.
    """
    if not state:
        return None
    if not state.get("exists"):
        return "That request no longer exists."
    if state.get("status") not in RUNNABLE_STATUSES:
        ended = f" on {state['end_date']}" if state.get("end_date") else ""
        return (f"This request has ended{ended}, so it cannot run again. Create a new "
                "request with the same settings to run it now.")
    if state.get("status") == "paused":
        # The runner never runs a paused request; say so instead of "Running".
        return "This request is paused. Resume it first, then run it."
    if state.get("runner_busy"):
        return ("Another request is running right now. Run this one when it has "
                "finished: a run takes a few minutes.")
    return None


# 5 Nov 2026: listing requests reads three tables per request from the shared
# database (about 25 seconds for 36 requests) and Monitor, the Dashboard and the
# Review hand-off asked for it every 15 seconds, each starting its own read.
# The app keeps the last list: served at once while fresh, served and refreshed
# in the background while recent, read again after any change.
LIST_FRESH_FOR_S = 10
LIST_KEEP_FOR_S = 900


class _ListCache:
    """The last answer of one read-only list command, refreshed in the background."""

    def __init__(self, load, *, fresh_for: float | None = None):
        self._load = load
        self._fresh_for = fresh_for
        self._value = None
        self._at = 0.0
        self._lock = threading.Lock()
        self._refreshing = False
        self._generation = 0

    @property
    def fresh_for(self) -> float:
        return LIST_FRESH_FOR_S if self._fresh_for is None else self._fresh_for

    def get(self):
        age = time.monotonic() - self._at
        if self._value is not None and age < self.fresh_for:
            return copy.deepcopy(self._value)
        if self._value is not None and age < LIST_KEEP_FOR_S:
            self.refresh_in_background()
            return copy.deepcopy(self._value)
        with self._lock:                       # one read at a time; the others wait for it
            if self._value is not None and time.monotonic() - self._at < self.fresh_for:
                return copy.deepcopy(self._value)
            generation = self._generation
            value = self._load()
            if generation == self._generation:
                self._value, self._at = value, time.monotonic()
            return copy.deepcopy(value)

    def invalidate(self):
        """After a change: the next read waits for the database, never shows the old list."""
        self._generation += 1
        self._value, self._at = None, 0.0

    def refresh_in_background(self):
        if self._refreshing:
            return
        self._refreshing = True
        generation = self._generation

        def run():
            try:
                with self._lock:
                    value = self._load()
                    if generation == self._generation:
                        self._value, self._at = value, time.monotonic()
            except Exception:  # noqa: BLE001 - the last list stays; the next read retries
                pass
            finally:
                self._refreshing = False

        threading.Thread(target=run, name="discovery-list", daemon=True).start()


def _invalidates_lists(method):
    """A write: once it is done, the cached lists are read fresh."""
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        finally:
            self._changed()
    return wrapper


class DiscoveryBridge:
    def __init__(
        self,
        *,
        project_root: str | Path | None = None,
        python_executable: str | Path | None = None,
        database_url: str | None = None,
        run_command: Callable[..., Any] = subprocess.run,
        start_process: Callable[..., Any] = subprocess.Popen,
        run_state: Callable[[str], dict[str, Any] | None] | None = None,
        cache_lists: bool = False,
    ):
        self.project_root = Path(
            project_root
            or os.environ.get("GHUS_DISCOVERY_PROJECT_ROOT")
            or os.environ.get("GHUS_ADMISSION_PROJECT_ROOT")
            or ""
        )
        self.python_executable = str(
            python_executable
            or os.environ.get("GHUS_DISCOVERY_PYTHON")
            or os.environ.get("GHUS_ADMISSION_PYTHON")
            # This app's interpreter: a bare "python" from PATH may lack the
            # backend's dependencies (the admission bridge failed that way).
            or sys.executable
            or "python"
        )
        self.database_url = database_url or os.environ.get("DISCOVERY_REQUESTS_DATABASE_URL")
        self._run_command = run_command
        self._start_process = start_process
        self._run_state = run_state or self._read_run_state
        # Requests started by Run now, until their run record appears (4 Nov 2026:
        # the page said "Scheduled" for the minute or two the runner takes to start).
        self._started: dict[str, float] = {}
        # Run now pressed while another run was going: first come, first run.
        self._queue: list[str] = []
        self._queue_lock = threading.Lock()
        self._queue_thread: threading.Thread | None = None
        self._last_launch = 0.0
        # Who started each run, and its process: up to two at once per person.
        self._owner: dict[str, str] = {}
        self._memory = memory_headroom_mb
        self._launched: dict[str, tuple[float, Any]] = {}
        # The scheduled runs' process (backend/request_scheduler.py): one at a time.
        self._due_process: Any = None
        # New database: the account that pressed Run now, for each request it started.
        self._started_by: dict[str, str] = {}
        # The app caches the two lists (cache_lists=True); tests read them fresh.
        self._lists = ({"requests": _ListCache(lambda: self._call(["list"], retries=1)),
                        # Sectors, regions and kinds: they change with a deployment.
                        "options": _ListCache(lambda: self._call(["options"], retries=1),
                                              fresh_for=300),
                        "updates": _ListCache(lambda: self._call(
                            ["requests"], module="agents.collection.actor_updates", retries=1))}
                       if cache_lists else None)

    @property
    def local_database(self) -> bool:
        raw = str(self.database_url or "").replace("postgresql+psycopg://", "postgresql://")
        parts = urlsplit(raw)
        return parts.hostname in ("127.0.0.1", "localhost", "::1") and parts.path.endswith("_test")

    @property
    def configured(self) -> bool:
        return bool(
            self.database_url
            and self.project_root.is_dir()
            and (self.project_root / "agents" / "collection" / "discovery_requests.py").is_file()
        )

    # ---------------------------------------------------------------- reads
    def options(self) -> dict[str, Any]:
        if self._lists is not None:
            return self._lists["options"].get()
        return self._call(["options"], retries=1)

    def list_requests(self) -> dict[str, Any]:
        if self._lists is not None:
            return self.mark_starting(self._lists["requests"].get())
        return self.mark_starting(self._call(["list"], retries=1))

    def warm_lists(self) -> None:
        """Read both lists in the background (the shared server, at start)."""
        for cache in (self._lists or {}).values():
            cache.refresh_in_background()

    def _changed(self) -> None:
        """A request was created, run or changed: the next list is read fresh."""
        for name in ("requests", "updates"):
            if self._lists is not None:
                self._lists[name].invalidate()

    def mark_starting(self, payload: dict[str, Any], *, now: float | None = None) -> dict[str, Any]:
        """Mark a request started by Run now as starting until its run record appears."""
        now = time.time() if now is None else now
        for request in (payload or {}).get("requests") or []:
            sid = str(request.get("subscription_id") or "")
            began = self._started.get(sid)
            if began is None:
                continue
            recorded = any(_epoch(run.get("started_at")) >= began - 120
                           for run in request.get("runs") or [])
            if recorded or now - began > STARTING_FOR_S or request.get("status") == "cancelled":
                self._started.pop(sid, None)
                continue
            request["starting"] = True
        with self._queue_lock:
            waiting = list(self._queue)
        for request in (payload or {}).get("requests") or []:
            sid = str(request.get("subscription_id") or "")
            if sid in waiting:
                request["queued"] = waiting.index(sid) + 1
        return payload

    def preview(self, draft: dict[str, Any]) -> dict[str, Any]:
        return self._call(["preview", "--json", json.dumps(draft)])

    # --------------------------------------------------------------- writes
    @_invalidates_lists
    def create(self, draft: dict[str, Any], *, owner: str | None = None) -> dict[str, Any]:
        return self._call(["create", "--json", json.dumps(draft), *_owner(owner), "--live"])

    @_invalidates_lists
    def change(self, subscription_id: str, action: str, *,
               owner: str | None = None) -> dict[str, Any]:
        if action not in ACTIONS:
            raise DiscoveryBridgeError(f"unknown action {action!r}", rejected=True)
        return self._call([action, subscription_id, *_owner(owner), "--live"])

    @_invalidates_lists
    def set_end_date(self, subscription_id: str, end_date: str, *,
                     owner: str | None = None) -> dict[str, Any]:
        """Extend or shorten a recurring request; the saved schedule stands until this succeeds."""
        if not _UUID.match(subscription_id or ""):
            raise DiscoveryBridgeError("unknown request", rejected=True)
        return self._call(["end-date", subscription_id, "--json",
                           json.dumps({"end_date": end_date}), *_owner(owner), "--live"])

    @_invalidates_lists
    def run_now(self, subscription_id: str, user: str | None = None, *,
                owner: str | None = None) -> dict[str, Any]:
        """Start a live run of one request, in the background.

        A person pressing "Run now" is the explicit dispatch a live run needs.
        The run takes minutes (search, read pages, score), so it is started and
        left to finish; the page follows it through the request's run history.
        """
        if not self.configured:
            raise DiscoveryBridgeError("Discovery requests are not configured.")
        if not _UUID.match(subscription_id or ""):
            raise DiscoveryBridgeError("unknown request", rejected=True)
        if owner and on_new_database():
            # The run is started by this account; the runner records it (run.started_by).
            self._started_by[subscription_id] = _owner(owner)[1]
        _require_contact()
        state = self._run_state(subscription_id)
        refusal = run_refusal({**state, "runner_busy": False} if state else state)
        if refusal:
            raise DiscoveryBridgeError(refusal, rejected=True)
        who = str(user or "").strip() or "everyone"
        with self._queue_lock:
            if (state and state.get("request_busy")) or self._is_active(subscription_id):
                raise DiscoveryBridgeError("This request is already running or waiting to run.",
                                           rejected=True)
            mine = [sid for sid, owner in self._owner.items()
                    if owner == who and self._is_active(sid)]
            if len(mine) >= runs_per_person():
                # Up to two at once per person (GHUS_RUNS_PER_PERSON); everyone side by side.
                limit = runs_per_person()
                raise DiscoveryBridgeError(
                    f"You already have {limit} request{'s' if limit > 1 else ''} running. "
                    "Run this one when one has finished.", rejected=True)
            self._owner[subscription_id] = who
            if self._queue or not self._room(state):
                self._queue.append(subscription_id)
                self._ensure_queue_watcher()
                return {"started": False, "queued": True,
                        "position": self._queue.index(subscription_id) + 1,
                        "subscription_id": subscription_id}
        return self._launch(subscription_id)

    def _is_active(self, subscription_id: str, now: float | None = None) -> bool:
        """Queued, or started and still going (its process alive, or just started)."""
        if subscription_id in self._queue:
            return True
        launched = self._launched.get(subscription_id)
        if launched is None:
            return False
        began, process = launched
        now = time.time() if now is None else now
        poll = getattr(process, "poll", None)
        if callable(poll):
            return poll() is None
        return now - began < STARTING_FOR_S

    def _room(self, state: dict[str, Any] | None, now: float | None = None) -> bool:
        """Whether another run may start now: memory left, and under any host cap."""
        cap = parallel_runs()
        if cap is not None and self._running_count(state, now) >= cap:
            return False
        headroom = self._memory()
        return headroom is None or headroom >= run_memory_mb()

    def _running_count(self, state: dict[str, Any] | None, now: float | None = None) -> int:
        """Runs going now: the larger of what the database and this server know."""
        now = time.time() if now is None else now
        known = sum(1 for sid in self._launched if self._is_active(sid, now))
        return max(known, int((state or {}).get("runs_going") or 0))

    def _ensure_queue_watcher(self) -> None:
        """One background thread starts each queued request when its turn comes."""
        if self._queue_thread is not None and self._queue_thread.is_alive():
            return
        def watch():
            while True:
                time.sleep(QUEUE_POLL_S)
                if not self.advance_queue():
                    return
        self._queue_thread = threading.Thread(target=watch, name="run-now-queue", daemon=True)
        self._queue_thread.start()

    def advance_queue(self, now: float | None = None) -> bool:
        """Start the next queued request when the host has room. True while any still wait."""
        now = time.time() if now is None else now
        with self._queue_lock:
            if not self._queue:
                return False
            head = self._queue[0]
        state = self._run_state(head)
        with self._queue_lock:
            if not self._room(state, now):
                return True
        with self._queue_lock:
            if not self._queue or self._queue[0] != head:
                return bool(self._queue)
            self._queue.pop(0)
        # Ended or paused while it waited: it does not run.
        if not run_refusal({**state, "runner_busy": False} if state else state):
            try:
                self._launch(head)
            except DiscoveryBridgeError:
                pass
        if self._lists is not None:
            self._lists["requests"].invalidate()
            self._lists["updates"].invalidate()
        with self._queue_lock:
            return bool(self._queue)

    def _launch(self, subscription_id: str) -> dict[str, Any]:
        env = os.environ.copy()
        env["DATABASE_URL"] = str(self.database_url)
        runs = self.project_root / "agents" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        stem = f"discovery-request-{subscription_id[:8]}"
        log = open(runs / f"{stem}-run.log", "a", encoding="utf-8")  # noqa: SIM115
        flags = 0
        if os.name == "nt":
            flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
        if on_new_database():
            # 10 Dec 2026: the new database's runner (directory_request_runner).
            who = self._started_by.pop(subscription_id, None)
            command = [self.python_executable, "-m", "agents.collection.directory_request_runner",
                       "--live", "--request-id", subscription_id,
                       *(["--started-by", who] if who else []),
                       *([] if self.local_database else ["--allow-shared-database"])]
        else:
            command = [self.python_executable, "-m", "agents.collection.subscription_runner",
                       "--live", "--request-id", subscription_id, "--light-pull",
                       "--report-out", str(runs / f"{stem}-summary.md"),
                       # The team database is shared (29 Oct 2026); reading kept
                       # organizations' own pages there was authorised on 4 Nov 2026.
                       *([] if self.local_database else ["--allow-shared-database"])]
        try:
            process = self._start_process(
                command,
                cwd=self.project_root, env=env, stdout=log, stderr=log,
                stdin=subprocess.DEVNULL, creationflags=flags,
            )
        except OSError as exc:
            raise DiscoveryBridgeError("The GHUS discovery run could not be started.") from exc
        finally:
            log.close()
        self._started[subscription_id] = self._last_launch = time.time()
        self._launched[subscription_id] = (self._last_launch, process)
        return {"started": True, "subscription_id": subscription_id}

    def run_due(self, *, live: bool, timeout: float = 600) -> dict[str, Any]:
        """The scheduled runs (11 Dec 2026): every request whose next run has come, run by
        the same runner, from the same folder and on the same database as Run now. Its
        runs are marked Scheduled; a request already running is refused by the runner,
        and each run stays within its request's own spending limit.

        ``live=False`` only reports what is due (and nothing is searched or written).
        ``live=True`` starts the runner in the background and returns at once; while
        the previous scheduled run is still going, nothing new is started."""
        if not self.configured:
            return {"ok": False, "live": live, "error": "Monitor requests are not configured on this server."}
        runs = self.project_root / "agents" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        env = os.environ.copy()
        env["DATABASE_URL"] = str(self.database_url)
        shared = [] if self.local_database else ["--allow-shared-database"]
        if on_new_database():
            command = [self.python_executable, "-m", "agents.collection.directory_request_runner", "--due",
                       *(["--live", *shared] if live else [])]
        else:
            command = [self.python_executable, "-m", "agents.collection.subscription_runner",
                       *(["--live", "--light-pull", *shared] if live else []),
                       "--report-out", str(runs / "discovery-requests-scheduled-summary.md")]
        if not live:
            try:
                done = self._run_command(command, cwd=self.project_root, env=env, text=True,
                                         capture_output=True, check=False, timeout=timeout)
            except (OSError, subprocess.TimeoutExpired) as exc:
                return {"ok": False, "live": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
            try:
                return json.loads(done.stdout or "")
            except json.JSONDecodeError:
                tail = [line for line in str(done.stdout or "").splitlines() if line.strip()]
                return {"ok": done.returncode == 0, "live": False, "report": tail[-20:]}
        previous = self._due_process
        if previous is not None and previous.poll() is None:
            return {"ok": True, "live": True, "skipped": "The previous scheduled run is still going."}
        log = open(runs / "discovery-requests-scheduled.log", "a", encoding="utf-8")  # noqa: SIM115
        flags = (subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW) if os.name == "nt" else 0
        try:
            self._due_process = self._start_process(command, cwd=self.project_root, env=env, stdout=log,
                                                    stderr=log, stdin=subprocess.DEVNULL, creationflags=flags)
        except OSError as exc:
            return {"ok": False, "live": True, "error": f"The scheduled runs could not be started: {exc}"[:400]}
        finally:
            log.close()
        if self._lists is not None:
            self._lists["requests"].invalidate()
            self._lists["updates"].invalidate()
        return {"ok": True, "live": True, "started": True}

    def _read_run_state(self, subscription_id: str) -> dict[str, Any] | None:
        """The request's status and whether a run is already going (read-only).

        None when it cannot be read: the runner then decides, as before.
        """
        if on_new_database():
            return self._read_new_run_state(subscription_id)
        try:
            from src.db import connect_resilient, psycopg_database_url

            with connect_resilient(psycopg_database_url(str(self.database_url)),
                                   connect_timeout=10) as conn:
                row = conn.execute(
                    "SELECT status, end_date::text FROM actor_update_subscription "
                    "WHERE actor_update_subscription_id = %s::uuid", (subscription_id,)).fetchone()
                busy = conn.execute(
                    "SELECT EXISTS (SELECT 1 FROM pg_locks WHERE locktype = 'advisory' "
                    "AND granted AND objsubid = 1 AND objid = %s)", (RUNNER_LOCK,)).fetchone()[0]
                # Run now locks its own request (classid = the runner's key,
                # objid = the request's hash): this one, and how many go.
                mine, going = conn.execute(
                    "SELECT bool_or(objid::bigint = (hashtext(%s)::bigint & 4294967295)), count(*) "
                    "FROM pg_locks WHERE locktype = 'advisory' AND granted AND objsubid = 2 "
                    "AND classid = %s", (subscription_id, RUNNER_LOCK)).fetchone()
        except Exception:  # noqa: BLE001 - an unreadable state never blocks a run
            return None
        return {"exists": row is not None, "status": row[0] if row else None,
                "end_date": row[1] if row else None, "runner_busy": bool(busy),
                "request_busy": bool(mine), "runs_going": int(going or 0) + (1 if busy else 0)}

    def _read_new_run_state(self, subscription_id: str) -> dict[str, Any] | None:
        """The same answer from the new database: the request row and its Running runs
        (a run still Running after three hours stopped answering and does not count)."""
        try:
            from src.db import connect_resilient, psycopg_database_url

            with connect_resilient(psycopg_database_url(str(self.database_url)),
                                   connect_timeout=10) as conn:
                row = conn.execute(
                    "SELECT q.status, q.end_date::text, q.end_date < current_date, "
                    "q.scope->>'ended', EXISTS (SELECT 1 FROM directory.run u WHERE "
                    "u.request_id = q.request_id AND u.status = 'Running' "
                    "AND u.started_at > now() - interval '3 hours') FROM directory.request q "
                    "WHERE q.request_id::text = %s AND q.kind = 'Update request'",
                    (subscription_id,)).fetchone()
                going = conn.execute(
                    "SELECT count(*) FROM directory.run u JOIN directory.request q "
                    "ON q.request_id = u.request_id WHERE q.kind = 'Update request' "
                    "AND u.status = 'Running' AND u.started_at > now() - interval '3 hours'"
                ).fetchone()[0]
        except Exception:  # noqa: BLE001 - an unreadable state never blocks a run
            return None
        if row is None:
            return {"exists": False}
        status, end_date, past, ended, busy = row
        word = ("cancelled" if status == "Ended" and ended == "cancelled" else
                "expired" if status == "Ended" or past else
                "paused" if status == "Paused" else "active")
        return {"exists": True, "status": word, "end_date": end_date, "runner_busy": False,
                "request_busy": bool(busy), "runs_going": int(going or 0)}

    # Actor updates: plan (free), check (one capped read, writes nothing),
    # apply (writes what the check found through the backend's fact writer).
    def plan_update(self, actor_id: str, options: dict[str, Any]) -> dict[str, Any]:
        return self._call(["plan", *_update_arguments(actor_id, options)],
                          module="agents.collection.actor_updates", timeout=120)

    def check_update(self, actor_id: str, options: dict[str, Any]) -> dict[str, Any]:
        """Read the actor's own pages once and compare every box. Nothing is written."""
        arguments = _update_arguments(actor_id, options)   # a bad value is refused first
        if options.get("improve_description"):
            # 25 Nov 2026: a weak description gets a better one, raised in Review.
            arguments.append("--improve-description")
        _require_contact()
        return self._call(["check", *arguments],
                          module="agents.collection.actor_updates", timeout=600)

    # Update requests: one actor or a bounded group, once or on a frequency.
    # They are saved as requests and run by the backend's request runner -
    # the same one as Discovery requests ("Run now" starts it for one request).
    def list_update_requests(self) -> dict[str, Any]:
        if self._lists is not None:
            return self._lists["updates"].get()
        return self._call(["requests"], module="agents.collection.actor_updates", retries=1)

    def plan_update_request(self, draft: dict[str, Any]) -> dict[str, Any]:
        """What a request would do on its first run. Free: nothing read or written."""
        return self._call(["request-plan", "--json", json.dumps(draft)],
                          module="agents.collection.actor_updates")

    @_invalidates_lists
    def create_update_request(self, draft: dict[str, Any], *,
                              owner: str | None = None) -> dict[str, Any]:
        return self._call(["request-create", "--json", json.dumps(draft), *_owner(owner),
                           "--live"],
                          module="agents.collection.actor_updates",
                          extra_env={"ACTOR_UPDATE_WRITES_ENABLED": "true"})

    @_invalidates_lists
    def change_update_request(self, subscription_id: str, action: str, *,
                              owner: str | None = None) -> dict[str, Any]:
        if action not in ACTIONS:
            raise DiscoveryBridgeError(f"unknown action {action!r}", rejected=True)
        if not _UUID.match(subscription_id or ""):
            raise DiscoveryBridgeError("unknown request", rejected=True)
        return self._call(["request-status", "--id", subscription_id, "--action", action,
                           *_owner(owner), "--live"], module="agents.collection.actor_updates",
                          extra_env={"ACTOR_UPDATE_WRITES_ENABLED": "true"})

    @_invalidates_lists
    def apply_update(self, check_id: str, edits: dict[str, Any] | None = None,
                     reviewer: str | None = None, *, owner: str | None = None) -> dict[str, Any]:
        """A person pressing "Write to the map" (or verifying a Deep Pull in Review,
        with their edits): the explicit dispatch a write needs. ``owner``: on the new
        database, the account whose Review page gets the cards."""
        if not _CHECK_ID.match(check_id or ""):
            raise DiscoveryBridgeError("unknown check", rejected=True)
        arguments = ["apply", "--check-id", check_id]
        if edits:
            arguments += ["--edits-json", json.dumps(edits)]
        if reviewer:
            arguments += ["--reviewer", reviewer]
        arguments += _owner(owner)
        return self._call(arguments, module="agents.collection.actor_updates", timeout=600,
                          extra_env={"ACTOR_UPDATE_WRITES_ENABLED": "true"})

    def reject_update(self, check_id: str, reviewer: str, reason: str = "") -> dict[str, Any]:
        """A Deep Pull rejected in Review: nothing of it is written (7 Dec 2026)."""
        if not _CHECK_ID.match(check_id or ""):
            raise DiscoveryBridgeError("unknown check", rejected=True)
        return self._call(["reject", "--check-id", check_id, "--reviewer", reviewer,
                           "--reason", reason], module="agents.collection.actor_updates")

    def pending_deep_pull(self, actor_id: str) -> dict[str, Any]:
        """The organization's Deep Pull still waiting for a decision, if any. Reads only
        the check files: no page, no model, no database row."""
        if not _UUID.match(actor_id or ""):
            raise DiscoveryBridgeError("unknown organization", rejected=True)
        return self._call(["deep-pending", "--actor-id", actor_id],
                          module="agents.collection.actor_updates", retries=1)

    # ------------------------------------------------------------- plumbing
    def _call(self, arguments: list[str], *, module: str = "agents.collection.discovery_requests",
              timeout: float = 120, extra_env: dict[str, str] | None = None,
              retries: int = 0) -> dict[str, Any]:
        """Run one backend command. ``retries`` is for read-only commands only (options,
        the request lists): on 2026-11-03 one crashed mid-start under load ("no readable
        answer") and the whole Monitor page switched itself off; a second try answered.
        On the new database the command's counterpart runs instead (``NEW_DATABASE_COMMANDS``)."""
        if on_new_database():
            module = NEW_DATABASE_COMMANDS.get(module, module)
        for attempt in range(retries + 1):
            try:
                return self._call_once(arguments, module=module, timeout=timeout, extra_env=extra_env)
            except DiscoveryBridgeError as exc:
                if exc.rejected or attempt == retries:
                    raise
        raise DiscoveryBridgeError("GHUS refused the request.")  # pragma: no cover

    def _call_once(self, arguments: list[str], *, module: str, timeout: float,
                   extra_env: dict[str, str] | None) -> dict[str, Any]:
        if not self.configured:
            raise DiscoveryBridgeError(
                "Discovery requests are not configured. Set GHUS_DISCOVERY_PROJECT_ROOT and "
                "DISCOVERY_REQUESTS_DATABASE_URL."
            )
        env = os.environ.copy()
        env["DATABASE_URL"] = str(self.database_url)
        env.update(extra_env or {})
        try:
            completed = self._run_command(
                [self.python_executable, "-m", module, *arguments],
                cwd=self.project_root,
                env=env,
                text=True,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except subprocess.TimeoutExpired as exc:
            raise DiscoveryBridgeError("GHUS did not answer in time; nothing was changed.") from exc
        except OSError as exc:
            raise DiscoveryBridgeError("The GHUS discovery command could not be started.") from exc
        try:
            payload = json.loads((completed.stdout or "").strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError) as exc:
            raise DiscoveryBridgeError(
                f"GHUS returned no readable answer (exit code {completed.returncode})."
            ) from exc
        if not isinstance(payload, dict):
            raise DiscoveryBridgeError("GHUS returned an unexpected answer.")
        if payload.get("ok") is not True:
            raise DiscoveryBridgeError(str(payload.get("error") or "GHUS refused the request."),
                                       rejected=completed.returncode == 2)
        payload.pop("ok", None)
        return payload
