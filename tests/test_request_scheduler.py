"""Monitor requests' later runs, started by the server itself (11 Dec 2026)."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

from backend.request_scheduler import RequestScheduler, schedule_mode
from src.discovery.bridge import DiscoveryBridge


def _backend(tmp_path):
    module = tmp_path / "agents" / "collection" / "discovery_requests.py"
    module.parent.mkdir(parents=True)
    module.write_text("# stand-in\n", encoding="utf-8")
    return tmp_path


class Process:
    def __init__(self, running=True):
        self.running = running

    def poll(self):
        return None if self.running else 0


def _bridge(tmp_path, url="postgresql://ghus@db.example.org/postgres", stdout="", calls=None, started=None):
    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout=stdout, returncode=0)

    def start(command, **kwargs):
        started.append(command)
        return Process()

    return DiscoveryBridge(project_root=_backend(tmp_path), python_executable="py", database_url=url,
                           run_command=run, start_process=start)


def test_off_by_default_and_an_unknown_mode_stays_off(monkeypatch):
    monkeypatch.delenv("GHUS_REQUEST_SCHEDULE_MODE", raising=False)
    assert schedule_mode() == "off"
    monkeypatch.setenv("GHUS_REQUEST_SCHEDULE_MODE", "always")
    assert schedule_mode() == "off"
    asked = []
    scheduler = RequestScheduler(bridge=SimpleNamespace(run_due=lambda **k: asked.append(k)), mode="off")
    assert scheduler.start() is False
    assert scheduler.run_once() == {"skipped": "GHUS_REQUEST_SCHEDULE_MODE is off"}
    assert asked == []


def test_dry_run_only_asks_what_is_due_and_live_runs_it():
    asked = []
    bridge = SimpleNamespace(run_due=lambda **k: asked.append(k) or {"ok": True, "would_run": []})
    RequestScheduler(bridge=bridge, mode="dry-run").run_once()
    RequestScheduler(bridge=bridge, mode="live").run_once()
    assert asked == [{"live": False}, {"live": True}]


def test_a_failing_check_never_stops_the_timer():
    def boom(**kwargs):
        raise RuntimeError("database asleep")
    report = RequestScheduler(bridge=SimpleNamespace(run_due=boom), mode="live").run_once()
    assert report["ok"] is False and "database asleep" in report["error"]


def test_on_the_new_database_the_runners_due_mode_runs_on_the_shared_database(tmp_path):
    calls, started = [], []
    due = {"ok": True, "live": False, "would_run": [{"title": "Water events", "refused": None}]}
    bridge = _bridge(tmp_path, stdout=json.dumps(due), calls=calls, started=started)
    with patch("src.discovery.bridge.on_new_database", return_value=True):
        assert bridge.run_due(live=False) == due
        assert bridge.run_due(live=True) == {"ok": True, "live": True, "started": True}
        # The previous scheduled run is still going: nothing new starts.
        assert bridge.run_due(live=True)["skipped"]
    assert calls == [["py", "-m", "agents.collection.directory_request_runner", "--due"]]
    assert started == [["py", "-m", "agents.collection.directory_request_runner", "--due", "--live",
                        "--allow-shared-database"]]
    bridge._due_process.running = False
    with patch("src.discovery.bridge.on_new_database", return_value=True):
        assert bridge.run_due(live=True)["started"]
    assert len(started) == 2


def test_on_the_old_database_the_old_runner_runs_its_due_requests(tmp_path):
    calls, started = [], []
    bridge = _bridge(tmp_path, url="postgresql://ghus_test@127.0.0.1/ghus_v2_x_test", stdout="Due: 0",
                     calls=calls, started=started)
    with patch("src.discovery.bridge.on_new_database", return_value=False):
        assert bridge.run_due(live=False)["report"] == ["Due: 0"]
        bridge.run_due(live=True)
    assert calls[0][:3] == ["py", "-m", "agents.collection.subscription_runner"]
    assert "--live" not in calls[0]
    assert started[0][3:5] == ["--live", "--light-pull"]
    assert "--allow-shared-database" not in started[0]          # a local test database


def test_not_configured_runs_nothing(tmp_path):
    bridge = DiscoveryBridge(project_root=tmp_path, database_url=None,
                             run_command=lambda *a, **k: (_ for _ in ()).throw(AssertionError("called")))
    assert bridge.run_due(live=True)["ok"] is False
