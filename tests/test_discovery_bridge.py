"""The Discovery page reaches GHUS only through the backend's own command."""

from __future__ import annotations

import json
import subprocess
from types import SimpleNamespace

import pytest

from src.discovery.bridge import DiscoveryBridge, DiscoveryBridgeError


def _backend(tmp_path):
    module = tmp_path / "agents" / "collection" / "discovery_requests.py"
    module.parent.mkdir(parents=True)
    module.write_text("# stand-in\n", encoding="utf-8")
    return tmp_path


def _bridge(tmp_path, *, stdout="", returncode=0, calls=None, raises=None):
    def run(command, **kwargs):
        if calls is not None:
            calls.append((command, kwargs))
        if raises:
            raise raises
        return SimpleNamespace(stdout=stdout, returncode=returncode)

    return DiscoveryBridge(project_root=_backend(tmp_path), python_executable="py",
                           database_url="postgresql://local/x_test", run_command=run)


def test_unconfigured_means_nothing_is_called(tmp_path):
    calls = []
    bridge = DiscoveryBridge(project_root=tmp_path, database_url=None,
                             run_command=lambda *a, **k: calls.append(a))
    assert not bridge.configured
    with pytest.raises(DiscoveryBridgeError, match="not configured"):
        bridge.list_requests()
    assert calls == []


def test_writes_are_explicitly_live_and_reads_are_not(tmp_path):
    calls = []
    bridge = _bridge(tmp_path, stdout=json.dumps({"ok": True, "requests": []}), calls=calls)
    bridge.list_requests()
    bridge.create({"title": "x"})
    bridge.change("00000000-0000-4000-8000-000000000001", "pause")
    assert "--live" not in calls[0][0]
    assert calls[1][0][-1] == "--live" and calls[2][0][-1] == "--live"
    assert all(c[0][1:3] == ["-m", "agents.collection.discovery_requests"] for c in calls)
    # The database the command uses is the bridge's, whatever the app's own is.
    assert calls[0][1]["env"]["DATABASE_URL"] == "postgresql://local/x_test"


def test_a_refusal_carries_ghus_reason(tmp_path):
    bridge = _bridge(tmp_path, returncode=2,
                     stdout=json.dumps({"ok": False, "error": "a discovery request needs a topic"}))
    with pytest.raises(DiscoveryBridgeError, match="needs a topic") as caught:
        bridge.create({"title": "x"})
    assert caught.value.rejected


def test_a_crash_is_not_reported_as_a_refusal(tmp_path):
    bridge = _bridge(tmp_path, returncode=1, stdout="Traceback ...")
    with pytest.raises(DiscoveryBridgeError, match="no readable answer") as caught:
        bridge.options()
    assert not caught.value.rejected


def test_a_timeout_changes_nothing(tmp_path):
    bridge = _bridge(tmp_path, raises=subprocess.TimeoutExpired("py", 120))
    with pytest.raises(DiscoveryBridgeError, match="nothing was changed"):
        bridge.change("00000000-0000-4000-8000-000000000001", "cancel")


def test_only_known_actions_are_sent(tmp_path):
    calls = []
    bridge = _bridge(tmp_path, stdout="{}", calls=calls)
    with pytest.raises(DiscoveryBridgeError):
        bridge.change("00000000-0000-4000-8000-000000000001", "delete")
    assert calls == []


def test_routes_fail_closed_and_validate(monkeypatch):
    from fastapi.testclient import TestClient

    import backend.app as app_module

    class Unconfigured:
        configured = False

        def list_requests(self):
            raise AssertionError("an unconfigured bridge must never be called")

    monkeypatch.setattr(app_module, "discovery_bridge", lambda: Unconfigured())
    client = TestClient(app_module.app)
    assert client.get("/api/discovery/status").json() == {"configured": False}
    assert client.get("/api/discovery/requests").status_code == 503

    class Recording:
        configured = True

        def __init__(self):
            self.changed = []

        def change(self, subscription_id, action):
            self.changed.append((subscription_id, action))
            return {"status": "paused"}

        def create(self, draft):
            raise DiscoveryBridgeError("a discovery request needs a topic", rejected=True)

    bridge = Recording()
    monkeypatch.setattr(app_module, "discovery_bridge", lambda: bridge)
    assert client.post("/api/discovery/requests/not-a-uuid/pause").status_code == 404
    assert client.post(
        "/api/discovery/requests/00000000-0000-4000-8000-000000000001/delete").status_code == 404
    ok = client.post("/api/discovery/requests/00000000-0000-4000-8000-000000000001/pause")
    assert ok.status_code == 200 and bridge.changed[-1][1] == "pause"
    refused = client.post("/api/discovery/requests", json={
        "title": "x", "end_date": "2027-01-01", "cadence": "weekly"})
    assert refused.status_code == 422 and "needs a topic" in refused.json()["detail"]
    too_many = client.post("/api/discovery/requests", json={
        "title": "x", "end_date": "2027-01-01", "cadence": "weekly",
        "max_new_actors_per_run": 500})
    assert too_many.status_code == 422


def test_run_now_starts_a_live_run_of_that_request_only(tmp_path, monkeypatch):
    monkeypatch.setenv("GHUS_AGENT_CONTACT_EMAIL", "team@example.org")  # live runs need it
    started = []
    bridge = DiscoveryBridge(
        project_root=_backend(tmp_path), python_executable="py",
        database_url="postgresql://local/x_test",
        start_process=lambda command, **kwargs: started.append((command, kwargs)),
        run_state=lambda _id: {"exists": True, "status": "active", "runner_busy": False},
    )
    result = bridge.run_now("00000000-0000-4000-8000-000000000001")
    command, kwargs = started[0]
    assert result["started"] is True
    assert command[1:3] == ["-m", "agents.collection.subscription_runner"]
    assert "--live" in command
    assert command[command.index("--request-id") + 1] == "00000000-0000-4000-8000-000000000001"
    assert kwargs["env"]["DATABASE_URL"] == "postgresql://local/x_test"
    with pytest.raises(DiscoveryBridgeError):
        bridge.run_now("../../etc")
    assert len(started) == 1


def _update_bridge(tmp_path, calls, answer=None):
    import types

    root = tmp_path / "backend"
    (root / "agents" / "collection").mkdir(parents=True)
    (root / "agents" / "collection" / "discovery_requests.py").write_text("", encoding="utf-8")

    def fake_run(command, **kwargs):
        calls.append((command, kwargs["env"], kwargs["timeout"]))
        return types.SimpleNamespace(returncode=0, stdout=json.dumps(answer or {"ok": True}))

    return DiscoveryBridge(project_root=root, database_url="postgresql://x/y_test",
                           run_command=fake_run)


def test_plan_and_check_never_set_the_write_switch_and_only_apply_does(tmp_path, monkeypatch):
    """Plan is free, check reads and writes nothing; only "Write" may write."""
    monkeypatch.setenv("GHUS_AGENT_CONTACT_EMAIL", "team@example.org")  # a check reads pages
    import sys as _sys

    calls = []
    bridge = _update_bridge(tmp_path, calls)
    actor = "11111111-2222-3333-4444-555555555555"
    options = {"scope": "specific", "depth": "light", "topic": "ENERGY",
               "fields": ["funding_signal", "recent_activity"], "categories": ["funding"],
               "focus": "  new   DOE grants "}
    bridge.plan_update(actor, options)
    bridge.check_update(actor, options)
    bridge.apply_update("a" * 32)

    plan, check, apply = calls
    assert plan[0][:4] == [_sys.executable, "-m", "agents.collection.actor_updates", "plan"]
    assert check[0][3] == "check" and apply[0][3:] == ["apply", "--check-id", "a" * 32]
    for command, env, _ in (plan, check):
        assert "ACTOR_UPDATE_WRITES_ENABLED" not in env
        assert command[command.index("--scope") + 1] == "specific"
        assert command[command.index("--topic") + 1] == "ENERGY"
        assert command[command.index("--fields") + 1] == "funding_signal,recent_activity"
        assert command[command.index("--categories") + 1] == "funding"
        assert command[command.index("--focus") + 1] == "new DOE grants"
    assert apply[1]["ACTOR_UPDATE_WRITES_ENABLED"] == "true"
    assert check[2] >= 300  # reading three pages and calling the model takes time


@pytest.mark.parametrize("actor,options", [
    ("'; drop table actor; --", {}),
    ("11111111-2222-3333-4444-555555555555", {"scope": "everything"}),
    ("11111111-2222-3333-4444-555555555555", {"depth": "deepest"}),
    ("11111111-2222-3333-4444-555555555555", {"topic": "WATER; rm -rf"}),
    ("11111111-2222-3333-4444-555555555555", {"fields": ["funding signal"]}),
    ("11111111-2222-3333-4444-555555555555", {"categories": ["--live"]}),
])
def test_an_actor_update_refuses_what_is_not_a_known_value(tmp_path, actor, options):
    calls = []
    bridge = _update_bridge(tmp_path, calls)
    with pytest.raises(DiscoveryBridgeError):
        bridge.check_update(actor, options)
    assert calls == []


def test_apply_refuses_a_check_id_that_is_not_one(tmp_path):
    calls = []
    with pytest.raises(DiscoveryBridgeError):
        _update_bridge(tmp_path, calls).apply_update("../../.env")
    assert calls == []


def test_actor_update_routes_validate_before_calling_the_backend(monkeypatch):
    from fastapi.testclient import TestClient

    import backend.app as app_module

    class Recording:
        configured = True

        def __init__(self):
            self.calls = []

        def plan_update(self, actor_id, options):
            self.calls.append(("plan", actor_id, options))
            return {"summary": "x"}

        def check_update(self, actor_id, options):
            self.calls.append(("check", actor_id, options))
            return {"check_id": "b" * 32}

        def apply_update(self, check_id):
            self.calls.append(("apply", check_id))
            return {"run_id": "r"}

    bridge = Recording()
    monkeypatch.setattr(app_module, "discovery_bridge", lambda: bridge)
    client = TestClient(app_module.app)
    actor = "11111111-2222-3333-4444-555555555555"
    assert client.post("/api/discovery/actors/not-an-id/plan", json={}).status_code == 404
    assert client.post("/api/discovery/actor-checks/xyz/apply").status_code == 404
    assert client.post(f"/api/discovery/actors/{actor}/check",
                       json={"focus": "x" * 300}).status_code == 422
    assert client.post(f"/api/discovery/actors/{actor}/plan",
                       json={"scope": "missing"}).json() == {"summary": "x"}
    assert client.post(f"/api/discovery/actor-checks/{'b' * 32}/apply").json() == {"run_id": "r"}
    assert [c[0] for c in bridge.calls] == ["plan", "apply"]
    assert bridge.calls[0][2]["scope"] == "missing"
    # The old one-step read-and-write route is gone.
    assert client.post(f"/api/discovery/actors/{actor}/update", json={}).status_code in (404, 405)


def test_update_requests_go_to_the_backend_and_only_writes_set_the_switch(tmp_path):
    calls = []
    bridge = _update_bridge(tmp_path, calls)
    draft = {"actor_ids": ["11111111-2222-3333-4444-555555555555"], "scope": "missing",
             "cadence": "monthly"}
    bridge.list_update_requests()
    bridge.plan_update_request(draft)
    bridge.create_update_request(draft)
    bridge.change_update_request("11111111-2222-3333-4444-555555555555", "pause")
    listing, plan, create, pause = calls
    assert listing[0][3:] == ["requests"]
    assert plan[0][3] == "request-plan" and json.loads(plan[0][5]) == draft
    assert "--live" not in plan[0] and "ACTOR_UPDATE_WRITES_ENABLED" not in plan[1]
    assert create[0][3] == "request-create" and "--live" in create[0]
    assert create[1]["ACTOR_UPDATE_WRITES_ENABLED"] == "true"
    assert pause[0][3:] == ["request-status", "--id", "11111111-2222-3333-4444-555555555555",
                            "--action", "pause", "--live"]
    with pytest.raises(DiscoveryBridgeError):
        bridge.change_update_request("11111111-2222-3333-4444-555555555555", "delete")
    with pytest.raises(DiscoveryBridgeError):
        bridge.change_update_request("../x", "pause")
    assert len(calls) == 4


def test_update_request_routes_validate_and_run_now_starts_the_runner(monkeypatch):
    from fastapi.testclient import TestClient

    import backend.app as app_module

    class Recording:
        configured = True

        def __init__(self):
            self.calls = []

        def plan_update_request(self, draft):
            self.calls.append(("plan", draft))
            return {"title": "t"}

        def create_update_request(self, draft):
            self.calls.append(("create", draft))
            return {"subscription_id": "s"}

        def list_update_requests(self):
            return {"requests": [], "ready": True}

        def change_update_request(self, subscription_id, action):
            self.calls.append((action, subscription_id))
            return {"status": "paused"}

        def run_now(self, subscription_id, user=None):
            self.calls.append(("run", subscription_id))
            return {"started": True}

    bridge = Recording()
    monkeypatch.setattr(app_module, "discovery_bridge", lambda: bridge)
    client = TestClient(app_module.app)
    request_id = "00000000-0000-4000-8000-000000000001"
    assert client.get("/api/discovery/update-requests").json() == {"requests": [], "ready": True}
    assert client.post("/api/discovery/update-requests/plan",
                       json={"actor_ids": ["a"], "scope": "general"}).status_code == 200
    # Out-of-range limits are refused before the backend is called.
    assert client.post("/api/discovery/update-requests",
                       json={"max_usd_per_run": 50}).status_code == 422
    assert client.post("/api/discovery/update-requests", json={"group": {"sector": "WATER"},
                       "cadence": "weekly"}).json() == {"subscription_id": "s"}
    assert client.post(f"/api/discovery/update-requests/{request_id}/pause").status_code == 200
    assert client.post(f"/api/discovery/update-requests/{request_id}/run").json() == {"started": True}
    assert client.post(f"/api/discovery/update-requests/{request_id}/delete").status_code == 404
    assert client.post("/api/discovery/update-requests/not-an-id/run").status_code == 404
    assert [c[0] for c in bridge.calls] == ["plan", "create", "pause", "run"]
    # Unset choices are not sent: the backend applies its own defaults.
    assert bridge.calls[0][1] == {"actor_ids": ["a"], "scope": "general", "depth": "light",
                                  "categories": [], "fields": [], "focus": "", "cadence": "once",
                                  "improve_description": False}


def test_an_end_date_change_is_a_live_backend_command_for_a_real_request(tmp_path):
    calls = []
    bridge = _bridge(tmp_path, stdout=json.dumps({"ok": True, "end_date": "2027-03-01"}), calls=calls)
    request = "00000000-0000-4000-8000-000000000001"
    assert bridge.set_end_date(request, "2027-03-01")["end_date"] == "2027-03-01"
    command = calls[0][0]
    assert command[3:5] == ["end-date", request] and command[-1] == "--live"
    assert json.loads(command[command.index("--json") + 1]) == {"end_date": "2027-03-01"}
    with pytest.raises(DiscoveryBridgeError, match="unknown request"):
        bridge.set_end_date("not-a-request", "2027-03-01")
    assert len(calls) == 1


def test_the_routes_pass_on_what_the_forms_send():
    """The page's fields must survive the route's model, not only the backend."""
    from backend.app import DiscoveryDraft, UpdateRequestDraft

    people = DiscoveryDraft(title="", end_date="2026-11-01", cadence="once",
                            discovery_entity="person", requested_by="me@um6p.ma",
                            discovery_options={"brief": "Groundwater researchers in Arizona."})
    sent = people.model_dump(exclude_none=True)
    assert sent["title"] == "" and sent["requested_by"] == "me@um6p.ma"
    update = UpdateRequestDraft(actor_ids=["a"], scope="topic", focus="x" * 1000,
                                requested_by="me@um6p.ma").model_dump(exclude_none=True)
    assert len(update["focus"]) == 1000 and update["requested_by"] == "me@um6p.ma"



@pytest.mark.parametrize("state, words", [
    ({"exists": True, "status": "expired", "end_date": "2026-11-02", "runner_busy": False},
     "This request has ended on 2026-11-02"),
    ({"exists": True, "status": "cancelled", "end_date": None, "runner_busy": False}, "has ended"),
    ({"exists": False}, "no longer exists"),
])
def test_run_now_says_why_it_cannot_start_and_starts_nothing(tmp_path, monkeypatch, state, words):
    monkeypatch.setenv("GHUS_AGENT_CONTACT_EMAIL", "team@example.org")
    started = []
    bridge = DiscoveryBridge(
        project_root=_backend(tmp_path), python_executable="py",
        database_url="postgresql://local/x_test",
        start_process=lambda command, **kwargs: started.append(command),
        run_state=lambda _id: state,
    )
    with pytest.raises(DiscoveryBridgeError, match=words) as refused:
        bridge.run_now("00000000-0000-4000-8000-000000000001")
    assert refused.value.rejected and started == []


def test_run_now_goes_ahead_when_the_state_cannot_be_read(tmp_path, monkeypatch):
    from src.discovery.bridge import run_refusal

    assert run_refusal(None) is None
    assert run_refusal({"exists": True, "status": "active", "runner_busy": False}) is None
    # 12 Nov 2026: the runner never runs a paused request, so Run now says so
    # instead of showing Running while nothing happens.
    assert "paused" in run_refusal({"exists": True, "status": "paused", "runner_busy": False})


def test_run_now_lets_the_light_pull_read_on_the_shared_database_only(tmp_path, monkeypatch):
    monkeypatch.setenv("GHUS_AGENT_CONTACT_EMAIL", "team@example.org")
    ready = lambda _id: {"exists": True, "status": "active", "runner_busy": False}  # noqa: E731
    root = _backend(tmp_path)
    for url, expected in (("postgresql+psycopg://u@pooler.example.com:6543/postgres", True),
                          ("postgresql+psycopg://ghus_test@127.0.0.1:55432/ghus_v2_x_test", False)):
        started = []
        bridge = DiscoveryBridge(project_root=root, python_executable="py",
                                 database_url=url, run_state=ready,
                                 start_process=lambda command, **kwargs: started.append(command))
        bridge.run_now("00000000-0000-4000-8000-000000000001")
        assert ("--allow-shared-database" in started[0]) is expected



def test_a_request_started_by_run_now_reads_running_until_its_run_appears(tmp_path, monkeypatch):
    monkeypatch.setenv("GHUS_AGENT_CONTACT_EMAIL", "team@example.org")
    sid = "00000000-0000-4000-8000-000000000001"
    bridge = DiscoveryBridge(project_root=_backend(tmp_path), python_executable="py",
                             database_url="postgresql://local/x_test",
                             start_process=lambda command, **kwargs: None,
                             run_state=lambda _id: {"exists": True, "status": "active",
                                                    "runner_busy": False})
    bridge.run_now(sid)
    began = bridge._started[sid]
    waiting = {"requests": [{"subscription_id": sid, "runs": []}, {"subscription_id": "other"}]}
    marked = bridge.mark_starting(waiting, now=began + 60)
    assert marked["requests"][0]["starting"] is True and "starting" not in marked["requests"][1]
    from datetime import datetime, timezone
    run_at = datetime.fromtimestamp(began + 90, tz=timezone.utc).isoformat()
    recorded = {"requests": [{"subscription_id": sid, "runs": [{"started_at": run_at}]}]}
    assert "starting" not in bridge.mark_starting(recorded, now=began + 100)["requests"][0]
    assert sid not in bridge._started
    # Cancelled before its run appeared: Cancelled, not Running (29 Dec 2026).
    bridge._started[sid] = began
    cancelled = {"requests": [{"subscription_id": sid, "status": "cancelled", "runs": []}]}
    assert "starting" not in bridge.mark_starting(cancelled, now=began + 60)["requests"][0]


def test_the_app_reads_each_list_once_and_again_after_a_change(tmp_path, monkeypatch):
    """5 Nov 2026: a list read takes ~25 s; Monitor, the Dashboard and Review asked
    every 15 s. The app keeps the last list and reads it fresh after any change."""
    from src.discovery import bridge as module

    calls = []

    def run(command, **kwargs):
        calls.append(command)
        return SimpleNamespace(stdout=json.dumps({"requests": [{"subscription_id": "a"}],
                                                  "ok": True}), returncode=0)

    cached = DiscoveryBridge(project_root=_backend(tmp_path), python_executable="py",
                             database_url="postgresql://local/x_test", run_command=run,
                             cache_lists=True)
    first = cached.list_requests()
    first["requests"][0]["changed_by_caller"] = True
    second = cached.list_requests()
    assert len([c for c in calls if "list" in c]) == 1
    assert "changed_by_caller" not in second["requests"][0]     # each caller gets its own copy
    cached.change("a", "pause")
    cached.list_requests()
    assert len([c for c in calls if "list" in c]) == 2           # read fresh after the change
    # An old list is served at once and read again in the background.
    monkeypatch.setattr(module, "LIST_FRESH_FOR_S", 0)
    cached.list_requests()
    import time as _time
    for _ in range(50):
        if len([c for c in calls if "list" in c]) == 3:
            break
        _time.sleep(0.02)
    assert len([c for c in calls if "list" in c]) == 3
    # Without the switch (tests, scripts) every read goes to the backend.
    plain = _bridge(tmp_path / "plain", stdout=json.dumps({"requests": [], "ok": True}),
                    calls=(seen := []))
    plain.list_requests(); plain.list_requests()
    assert len(seen) == 2


# ----------------------------------------- several people press Run now (12 Nov 2026)

class _Process:
    """A started run: alive until it is finished."""
    def __init__(self):
        self.done = False
    def poll(self):
        return 0 if self.done else None


def _queue_bridge(tmp_path, monkeypatch, state, parallel=None, memory=None):
    monkeypatch.setenv("GHUS_AGENT_CONTACT_EMAIL", "team@example.org")
    monkeypatch.delenv("GHUS_RUNS_PER_PERSON", raising=False)
    if parallel is None:
        monkeypatch.delenv("GHUS_MAX_PARALLEL_RUNS", raising=False)
    else:
        monkeypatch.setenv("GHUS_MAX_PARALLEL_RUNS", str(parallel))
    monkeypatch.setattr("src.discovery.bridge.DiscoveryBridge._ensure_queue_watcher", lambda self: None)
    started = {}
    def start(command, **kwargs):
        process = _Process()
        started[command[command.index("--request-id") + 1]] = process
        return process
    bridge = DiscoveryBridge(project_root=_backend(tmp_path), python_executable="py",
                             database_url="postgresql://local/x_test", start_process=start,
                             run_state=lambda _id: state)
    free = {"mb": memory}
    bridge._memory = lambda: free["mb"]
    return bridge, started, free


def _id(n):
    return f"00000000-0000-4000-8000-{n:012d}"


ACTIVE = {"exists": True, "status": "active", "runner_busy": False}


def test_everyone_runs_at_the_same_time_with_no_team_limit(tmp_path, monkeypatch):
    """GHUS, 12 Nov 2026: no limit across accounts; each person up to two at once."""
    bridge, started, _free = _queue_bridge(tmp_path, monkeypatch, dict(ACTIVE))
    people = ("zahra", "david", "tariq", "ismail", "nouhaila", "amina")
    for n, who in enumerate(people, 1):
        assert bridge.run_now(_id(n), user=who)["started"] is True
        assert bridge.run_now(_id(100 + n), user=who)["started"] is True    # a second each
    assert len(started) == 12


def test_a_person_runs_up_to_two_at_once(tmp_path, monkeypatch):
    bridge, started, _free = _queue_bridge(tmp_path, monkeypatch, dict(ACTIVE))
    assert bridge.run_now(_id(1), user="zahra")["started"] is True
    assert bridge.run_now(_id(2), user="zahra")["started"] is True
    with pytest.raises(DiscoveryBridgeError, match="You already have 2 requests running"):
        bridge.run_now(_id(3), user="zahra")
    with pytest.raises(DiscoveryBridgeError, match="already running"):
        bridge.run_now(_id(1), user="david")                            # the same request
    started[_id(1)].done = True
    assert bridge.run_now(_id(3), user="zahra")["started"] is True      # one ended: she may


def test_a_run_waits_only_when_the_server_has_no_memory_left(tmp_path, monkeypatch):
    bridge, started, free = _queue_bridge(tmp_path, monkeypatch, dict(ACTIVE), memory=2000)
    assert bridge.run_now(_id(1), user="zahra")["started"] is True
    free["mb"] = 150                                                    # the server is full
    queued = bridge.run_now(_id(2), user="david")
    assert queued == {"started": False, "queued": True, "position": 1, "subscription_id": _id(2)}
    listed = bridge.mark_starting({"requests": [{"subscription_id": _id(2), "runs": []}]})
    assert listed["requests"][0]["queued"] == 1
    assert bridge.advance_queue() is True and _id(2) not in started
    free["mb"] = 900                                                    # memory freed
    assert bridge.advance_queue() is False and _id(2) in started


def test_a_request_running_from_elsewhere_is_not_started_again(tmp_path, monkeypatch):
    bridge, started, _free = _queue_bridge(tmp_path, monkeypatch, {**ACTIVE, "request_busy": True})
    with pytest.raises(DiscoveryBridgeError, match="already running"):
        bridge.run_now(_id(1), user="zahra")
    assert started == {}


def test_a_queued_request_that_ended_meanwhile_does_not_run(tmp_path, monkeypatch):
    state = dict(ACTIVE)
    bridge, started, _free = _queue_bridge(tmp_path, monkeypatch, state, parallel=1)
    bridge.run_now(_id(1), user="zahra")
    assert bridge.run_now(_id(2), user="david")["queued"] is True       # a cap set by the host
    started[_id(1)].done = True
    state["status"] = "paused"
    assert bridge.advance_queue() is False and _id(2) not in started


def test_the_memory_left_is_read_from_the_container_first(tmp_path, monkeypatch):
    from src.discovery import bridge as module

    files = {"/sys/fs/cgroup/memory.max": 2 * 1024 ** 3, "/sys/fs/cgroup/memory.current": 1536 * 1024 ** 2}
    monkeypatch.setattr(module, "_read_int", lambda path: files.get(path))
    assert module.memory_headroom_mb() == 512
