# SPDX-License-Identifier: GPL-3.0-only
"""Exercise hosted runner retries with simulated GitHub responses."""

import json
from pathlib import Path
from unittest.mock import Mock, call

import pytest
import retry_macos
import yaml

REPO = "example/soniccontour"


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.setenv("GH_REPO", REPO)
    monkeypatch.setenv("CHECKS_RUN_ID", "42")
    monkeypatch.setenv("CHECKS_ATTEMPT", "1")
    client = Mock()
    monkeypatch.setattr(retry_macos, "_api", client)
    return client


def responses(attempt: int = 1) -> list[str]:
    run = {
        "path": ".github/workflows/checks.yml",
        "status": "completed",
        "event": "pull_request",
        "conclusion": "failure",
        "head_sha": "abc",
        "head_repository": {"full_name": REPO},
        "pull_requests": [{"number": 7}],
        "run_attempt": attempt,
    }
    pull = {
        "state": "open",
        "draft": False,
        "head": {"repo": {"full_name": REPO}, "sha": "abc", "ref": "feat/audio"},
    }
    mac = {
        "id": 123,
        "run_attempt": attempt,
        "name": "Python on macos-latest",
        "labels": ["macos-latest"],
        "conclusion": "cancelled",
        "runner_id": 0,
        "runner_name": "",
        "steps": [],
    }
    jobs = [
        {"name": "Python on ubuntu-latest", "conclusion": "success"},
        {"name": "Python on windows-latest", "conclusion": "success"},
        mac,
        {"name": "PR checks", "conclusion": "failure"},
    ]
    annotations = [
        {
            "annotation_level": "failure",
            "message": "The job was not acquired by Runner of type hosted even after multiple attempts",
        }
    ]
    return [json.dumps(value) for value in (run, pull, {"jobs": jobs}, annotations)]


def test_retry_one_job_and_dependents(api: Mock) -> None:
    api.side_effect = [*responses(), ""]
    retry_macos.main()
    assert api.call_args_list == [
        call("actions/runs/42"),
        call("pulls/7"),
        call("actions/runs/42/jobs?filter=latest"),
        call("check-runs/123/annotations"),
        call("actions/jobs/123/rerun", post=True),
    ]


def test_release_draft_and_attempt_limit(api: Mock) -> None:
    data = responses(2)
    data[1] = data[1].replace("false", "true").replace("feat/audio", "release/1.2.3")
    api.side_effect = data
    assert retry_macos.retry_candidate(42, 2) == 123
    assert retry_macos.retry_candidate(42, 3) is None


@pytest.mark.parametrize(("sha", "expected"), [("abc", 123), ("new", None)])
def test_main_only_retries_current_push(api: Mock, sha: str, expected: int | None) -> None:
    data = responses()
    run = json.loads(data[0])
    run.update(event="push", head_branch="main", conclusion="cancelled", pull_requests=[])
    data[:2] = [json.dumps(run), json.dumps({"sha": sha})]
    api.side_effect = data
    assert retry_macos.retry_candidate(42, 1) == expected


@pytest.mark.parametrize(
    ("index", "old", "new"),
    [
        (0, "checks.yml", "other.yml"),
        (0, REPO, "fork/project"),
        (0, "completed", "in_progress"),
        (0, "failure", "cancelled"),
        (0, '"run_attempt": 1', '"run_attempt": 2'),
        (1, "abc", "new"),
        (1, "open", "closed"),
        (1, "false", "true"),
        (2, "cancelled", "failure"),
        (2, "windows-latest", "other"),
        (2, "success", "failure"),
        (2, '"runner_id": 0', '"runner_id": 1'),
        (2, '"steps": []', '"steps": [{}]'),
        (2, "macos-latest", "ubuntu-latest"),
        (3, "failure", "notice"),
        (3, "not acquired", "cancelled by a user"),
    ],
)
def test_skip_unrelated_or_stale_failures(api: Mock, index: int, old: str, new: str) -> None:
    data = responses()
    assert old in data[index]
    data[index] = data[index].replace(old, new)
    api.side_effect = data
    retry_macos.main()
    assert not any(c.kwargs.get("post") for c in api.call_args_list)


def test_retry_runs_only_trusted_code() -> None:
    path = Path(__file__).resolve().parents[1] / "workflows" / "retry-macos.yml"
    flow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert flow["on"] == {
        "workflow_run": {"workflows": ["Check SonicContour"], "types": ["completed"]}
    }
    job = flow["jobs"]["retry"]
    assert "workflow_run.head_repository.full_name == github.repository" in job["if"]
    assert "workflow_run.run_attempt <= 2" in job["if"]
    checkout, retry = job["steps"]
    assert checkout["with"]["ref"] == "${{ github.sha }}"
    assert checkout["with"]["persist-credentials"] == "false"
    assert retry["run"] == "python3 -I .github/scripts/retry_macos.py"
