"""The daily Discovery Requests job is where GitHub runs it, and can import what it runs
(11 Dec 2026)."""
import re
from pathlib import Path

import yaml

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
WORKFLOW = REPO / ".github" / "workflows" / "discovery-requests.yml"


def test_the_job_is_in_the_repository_root_where_github_runs_it():
    assert WORKFLOW.is_file()
    assert not (BACKEND / ".github" / "workflows" / "discovery-requests.yml").exists()


def test_a_scheduled_run_only_plans_and_a_live_run_needs_the_manual_tick():
    job = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]["discovery-requests"]
    assert job["defaults"]["run"]["working-directory"] == "ghus-backend"
    script = "\n".join(step.get("run", "") for step in job["steps"])
    assert "directory_request_runner --due\n" in script
    assert "agents.hubs.directory_detect\n" in script
    # --live appears only behind the manual dispatch with "live" ticked (rule 3).
    assert script.count('[ "$GITHUB_EVENT_NAME" = "workflow_dispatch" ] && [ "$LIVE_INPUT" = "true" ]') == 2


def test_the_backend_requirements_carry_what_the_new_database_runner_imports():
    wanted = {re.split(r"[\[<>=; ]", line.strip(), maxsplit=1)[0].lower()
              for line in (BACKEND / "requirements.txt").read_text(encoding="utf-8").splitlines()
              if line.strip() and not line.startswith("#")}
    assert {"psycopg", "rapidfuzz", "httpx", "anthropic", "python-dotenv"} <= wanted
