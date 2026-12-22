# SPDX-License-Identifier: GPL-3.0-only
"""Exercise release gates and recovery without contacting GitHub."""

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock, call

import pytest
import release
import yaml

_REPO = "example/soniccontour"
_SHA = "1" * 40
_TAG = "v2.3.4"
_REF = [{"ref": f"refs/tags/{_TAG}"}]


def test_release_workflow_requires_completed_main_push() -> None:
    """Keep deployment jobs off the pull request merge ref."""
    path = Path(__file__).resolve().parents[1] / "workflows" / "release.yml"
    workflow = yaml.load(path.read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    events = workflow["on"]
    assert set(events) == {"workflow_run", "workflow_dispatch"}
    assert events["workflow_run"] == {
        "workflows": ["Check SonicContour"],
        "branches": ["main"],
        "types": ["completed"],
    }
    assert (
        workflow["env"]["RELEASE_SHA"] == "${{ github.event.workflow_run.head_sha || github.sha }}"
    )
    jobs = workflow["jobs"]
    gate = jobs["prepare"]["if"]
    for condition in (
        "event == 'push'",
        "head_branch == 'main'",
        "conclusion == 'success'",
        "head_repository.full_name == github.repository",
    ):
        assert f"github.event.workflow_run.{condition}" in gate
    validate = jobs["prepare"]["steps"][-1]
    assert validate["env"]["CHECKS_RUN_ID"] == "${{ github.event.workflow_run.id }}"
    assert "steps.metadata.outputs.changed == 'true'" in validate["if"]
    for job in jobs.values():
        for step in job["steps"]:
            if step.get("uses", "").startswith("actions/checkout@"):
                assert step["with"]["ref"] == "${{ env.RELEASE_SHA }}"
    assert "needs.prepare.outputs.tag != ''" in jobs["publish"]["if"]
    for index in ("testpypi", "pypi"):
        assert jobs[index]["environment"]["name"] == index


@pytest.fixture
def gh(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Mock:
    """Use a disposable workspace and intercept every GitHub request."""
    client = Mock()
    monkeypatch.setattr(release, "_gh", client)
    monkeypatch.chdir(tmp_path)
    for name, value in {
        "GH_REPO": _REPO,
        "RELEASE_TAG": _TAG,
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_EVENT_NAME": "workflow_run",
        "CHECKS_RUN_ID": "42",
        "GITHUB_OUTPUT": "outputs",
    }.items():
        monkeypatch.setenv(name, value)
    Path("pyproject.toml").write_text('[project]\nname="soniccontour"\nversion="2.3.4"\n')
    Path(".github").mkdir()
    Path(".github/release-notes.md").write_text("Install soniccontour-VERSION")
    Path("release-assets").mkdir()
    for ext in ("-py3-none-any.whl", ".tar.gz"):
        Path("release-assets", "soniccontour-2.3.4" + ext).write_bytes(b"test package")
    return client


def _pulls(
    branch: str = "release/2.3.4",
    repo: str = _REPO,
    sha: str = _SHA,
    base: str = "main",
    merged: bool = True,
) -> str:
    return json.dumps(
        [
            {
                "number": 7,
                "head": {"sha": "abc", "ref": branch, "repo": {"full_name": repo}},
                "base": {"ref": base},
                "merged_at": "2026-01-01T10:00:00Z" if merged else None,
                "merge_commit_sha": sha,
            }
        ]
    )


def _pr(conclusion: str) -> str:
    return json.dumps(
        {
            "state": "MERGED",
            "headRefOid": "abc",
            "statusCheckRollup": [
                {
                    "workflowName": "Check SonicContour",
                    "name": "PR checks",
                    "conclusion": conclusion,
                }
            ],
        }
    )


def _runs(sha: str = _SHA, event: str = "push", conclusion: str = "success") -> str:
    return json.dumps(
        {
            "workflow_runs": [
                {
                    "event": event,
                    "head_branch": "main",
                    "head_sha": sha,
                    "repository": {"full_name": _REPO},
                    "status": "completed",
                    "conclusion": conclusion,
                    "id": 42,
                }
            ]
        }
    )


def test_release_uses_triggering_run_without_waiting(gh: Mock) -> None:
    gh.side_effect = [_pulls(), _pr("SUCCESS"), "[]", _runs()]
    release.prepare(_SHA)
    assert gh.call_args_list[0] == call("api", f"repos/{_REPO}/commits/{_SHA}/pulls")
    assert gh.call_count == 4
    assert Path("outputs").read_text().splitlines() == ["tag=v2.3.4", "run_id=42"]


@pytest.mark.parametrize(
    "runs",
    [
        _runs("wrong"),
        _runs(event="pull_request"),
        _runs(event="workflow_dispatch"),
        _runs(conclusion="failure"),
        _runs().replace("completed", "in_progress"),
        _runs().replace("42", "43"),
        _runs().replace(_REPO, "fork/project"),
        _runs().replace('"main"', '"dev"'),
    ],
)
def test_untrusted_or_incomplete_run_stops_immediately(gh: Mock, runs: str) -> None:
    gh.side_effect = [_pulls(), _pr("SUCCESS"), "[]", runs]
    with pytest.raises(SystemExit, match="main checks"):
        release.prepare(_SHA)
    assert gh.call_count == 4
    assert not Path("outputs").exists()


@pytest.mark.parametrize("conclusion", ["FAILURE", "SKIPPED", "CANCELLED"])
def test_failed_pr_stops_release(gh: Mock, conclusion: str) -> None:
    gh.side_effect = [_pulls(), _pr(conclusion)]
    with pytest.raises(SystemExit, match="PR checks"):
        release.prepare(_SHA)
    assert not Path("outputs").exists()


def test_manual_release_requires_checks(gh: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", "workflow_dispatch")
    gh.side_effect = ["[]", _runs(conclusion="failure")]
    with pytest.raises(SystemExit, match="main checks failed"):
        release.prepare(_SHA)
    gh.side_effect = ["[]", _runs(event="workflow_dispatch")]
    release.prepare(_SHA)
    assert "run_id=42" in Path("outputs").read_text()


def test_wrong_release_version(gh: Mock) -> None:
    gh.side_effect = [_pulls("release/2.3.5"), _pr("SUCCESS")]
    with pytest.raises(SystemExit, match="release/2.3.4"):
        release.prepare(_SHA)
    assert not Path("outputs").exists()


@pytest.mark.parametrize(
    "pulls",
    [
        "[]",
        _pulls("fix/docs"),
        _pulls(repo="fork/project"),
        _pulls(sha="wrong"),
        _pulls(base="dev"),
        _pulls(merged=False),
    ],
)
def test_skip_unrelated_push(gh: Mock, pulls: str) -> None:
    gh.return_value = pulls
    release.prepare(_SHA)
    assert gh.call_count == 1
    assert not Path("outputs").exists()


def test_reject_ambiguous_release(gh: Mock) -> None:
    gh.return_value = json.dumps(json.loads(_pulls()) * 2)
    with pytest.raises(SystemExit, match="Ambiguous"):
        release.prepare(_SHA)


@pytest.mark.parametrize(
    ("event", "ref"),
    [
        ("pull_request", "refs/heads/main"),
        ("pull_request", "refs/pull/17/merge"),
        ("workflow_dispatch", "refs/heads/dev"),
        ("push", "refs/heads/main"),
        ("workflow_run", "refs/tags/v2.3.4"),
    ],
)
def test_require_main_deployment(
    gh: Mock, monkeypatch: pytest.MonkeyPatch, event: str, ref: str
) -> None:
    monkeypatch.setenv("GITHUB_EVENT_NAME", event)
    monkeypatch.setenv("GITHUB_REF", ref)
    with pytest.raises(SystemExit, match="on main"):
        release.prepare(_SHA)
    gh.assert_not_called()


def test_conflicting_tag(gh: Mock) -> None:
    gh.side_effect = [json.dumps(_REF), json.dumps({"sha": "different"})]
    with pytest.raises(SystemExit, match="another commit"):
        release.publish(_SHA)


def _draft(target: str = _SHA, count: int = 0, *, draft: bool = True) -> str:
    names = sorted(
        p.name for p in Path("release-assets").iterdir() if not p.name.endswith(".sha256")
    )
    files = [asset for name in names for asset in (name, name + ".sha256")]
    return json.dumps(
        {
            "id": 1,
            "tag_name": _TAG,
            "draft": draft,
            "target_commitish": target,
            "assets": [
                {"id": i, "state": "uploaded", "name": name} for i, name in enumerate(files[:count])
            ],
        }
    )


def _bytes() -> list[bytes]:
    content = b"test package"
    digest = hashlib.sha256(content).hexdigest()
    return [
        data
        for path in sorted(Path("release-assets").iterdir())
        for data in [content, f"{digest}  {path.name}\n".encode()]
    ]


@pytest.mark.parametrize("resume", [False, True])
def test_publish_and_resume(gh: Mock, resume: bool) -> None:
    data = _bytes()
    initial = ["[[" + _draft(count=1) + "]]", data[0]] if resume else ["[[]]", _draft()]
    gh.side_effect = [
        "[]",
        *initial,
        "",
        _draft(count=4),
        *data,
        "[]",
        _draft(count=4, draft=False),
        json.dumps(_REF),
        json.dumps({"sha": _SHA}),
    ]
    release.publish(_SHA)
    uploads = [c for c in gh.call_args_list if c.args[:2] == ("release", "upload")]
    assert len(uploads) == 1
    assert len(uploads[0].args[3:-1]) == (3 if resume else 4)
    if not resume:
        body = json.loads(gh.call_args_list[2].kwargs["body"])
        assert body["draft"] and body["generate_release_notes"]
        assert body["target_commitish"] == _SHA and body["body"] == "Install soniccontour-2.3.4"
    assert (
        call("api", "--method", "PATCH", f"repos/{_REPO}/releases/1", "-F", "draft=false")
        in gh.call_args_list
    )


def test_repeated_publication_is_read_only(gh: Mock) -> None:
    tag = [json.dumps(_REF), json.dumps({"sha": _SHA})]
    gh.side_effect = [*tag, "[[" + _draft(count=4, draft=False) + "]]", *tag, *_bytes(), *tag]
    release.publish(_SHA)
    assert all(c.args[0] == "api" and "--method" not in c.args for c in gh.call_args_list)


def test_wrong_draft_target(gh: Mock) -> None:
    gh.side_effect = ["[]", "[[" + _draft("other") + "]]"]
    with pytest.raises(SystemExit, match="Draft"):
        release.publish(_SHA)


def test_reject_different_upload(gh: Mock) -> None:
    gh.side_effect = ["[]", "[[" + _draft(count=1) + "]]", b"unexpected"]
    with pytest.raises(SystemExit, match="asset differs"):
        release.publish(_SHA)
