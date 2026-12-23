# SPDX-License-Identifier: GPL-3.0-only
"""Exercise post-merge platform selection without network or Git mutations."""

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock, call

import check_matrix
import pytest
import yaml

REPO = "example/soniccontour"
HEAD = "a" * 40
MERGE = "b" * 40
TREE = "c" * 40


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mock:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_SHA", MERGE)
    monkeypatch.setenv("GH_REPO", REPO)
    monkeypatch.setenv("GITHUB_OUTPUT", "outputs")
    monkeypatch.setattr(subprocess, "check_output", Mock(return_value=TREE))
    client = Mock()
    monkeypatch.setattr(check_matrix, "_api", client)
    return client


def responses() -> list[str]:
    pull = {
        "merged_at": "2026-01-01",
        "merge_commit_sha": MERGE,
        "base": {"ref": "main"},
        "head": {"sha": HEAD, "repo": {"full_name": REPO}},
        "number": 7,
    }
    run = {
        "id": 42,
        "event": "pull_request",
        "head_sha": HEAD,
        "head_repository": {"full_name": REPO},
        "status": "completed",
        "conclusion": "success",
    }
    names = [
        "Python on ubuntu-latest",
        "Python on windows-latest",
        "PR checks",
    ]
    jobs = [{"name": name, "conclusion": "success"} for name in names]
    marker = {"name": f"pr-7-tree-{TREE}", "expired": False}
    return [
        json.dumps([pull]),
        json.dumps({"workflow_runs": [run]}),
        json.dumps({"jobs": jobs}),
        json.dumps({"artifacts": [marker]}),
    ]


def test_identical_merge_tree_reuses_windows(api: Mock) -> None:
    api.side_effect = responses()
    check_matrix.main()
    assert Path("outputs").read_text() == "reuse=true\n"
    assert api.call_args_list == [
        call(f"commits/{MERGE}/pulls"),
        call(f"actions/workflows/checks.yml/runs?event=pull_request&head_sha={HEAD}"),
        call("actions/runs/42/jobs?filter=latest"),
        call("actions/runs/42/artifacts"),
    ]


@pytest.mark.parametrize(
    ("index", "old", "new"),
    [
        (0, REPO, "fork/project"),
        (0, MERGE, HEAD),
        (0, "main", "dev"),
        (1, HEAD, MERGE),
        (1, "success", "failure"),
        (1, "completed", "in_progress"),
        (1, "pull_request", "push"),
        (1, REPO, "fork/project"),
        (2, "windows-latest", "other"),
        (2, "ubuntu-latest", "other"),
        (2, "success", "cancelled"),
        (2, "PR checks", "other"),
        (3, TREE, HEAD),
        (3, "pr-7", "pr-8"),
        (3, "false", "true"),
    ],
)
def test_unconfirmed_checks_keep_full_matrix(api: Mock, index: int, old: str, new: str) -> None:
    data = responses()
    assert old in data[index]
    data[index] = data[index].replace(old, new)
    api.side_effect = data
    check_matrix.main()
    assert not Path("outputs").exists()


@pytest.mark.parametrize("response", ["[]", "invalid", "{}", subprocess.TimeoutExpired("gh", 30)])
def test_missing_or_unavailable_metadata(api: Mock, response: str | Exception) -> None:
    api.side_effect = [response]
    check_matrix.main()
    assert not Path("outputs").exists()


def test_draft_review_release_and_merge_platforms() -> None:
    path = Path(__file__).resolve().parents[1] / "workflows" / "checks.yml"
    flow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    assert flow["on"]["push"]["branches"] == ["main"]
    assert set(flow["on"]["pull_request"]["types"]) == {
        "opened",
        "synchronize",
        "reopened",
        "ready_for_review",
        "converted_to_draft",
    }
    jobs = flow["jobs"]
    assert jobs["plan"]["if"] == "github.event_name == 'push'"
    verify = jobs["verify"]
    assert verify["needs"] == "plan" and verify["if"] == "!cancelled()"
    matrix = " ".join(verify["strategy"]["matrix"]["os"].split())
    option = flow["on"]["workflow_dispatch"]["inputs"]["include_macos"]
    assert option["type"] == "boolean" and option["default"] == "false"
    assert matrix == (
        """${{ fromJSON( needs.plan.outputs.reuse == 'true' && '["ubuntu-latest"]' || """
        """github.event_name == 'workflow_dispatch' && inputs.include_macos && """
        """'["ubuntu-latest","windows-latest","macos-latest"]' || """
        """'["ubuntu-latest","windows-latest"]') }}"""
    )
    draft = """!startsWith(github.head_ref, 'release/')"""
    gate = jobs["pr-checks"]["name"]
    assert "github.event.pull_request.draft == true" in gate
    assert draft + " && 'Draft checks' || 'PR checks'" in gate
    assert jobs["pr-checks"]["needs"] == "verify"
    assert (
        verify["steps"][-2]["with"]["name"]
        == "pr-${{ github.event.number }}-tree-${{ steps.tree.outputs.id }}"
    )
