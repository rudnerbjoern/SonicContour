# SPDX-License-Identifier: GPL-3.0-only
"""Exercise release gates and recovery without contacting GitHub."""

import hashlib
import json
from pathlib import Path
from unittest.mock import Mock, call

import pytest
import release

_REPO = "example/soniccontour"
_SHA = "1" * 40
_TAG = "v2.3.4"
_REF = [{"ref": f"refs/tags/{_TAG}"}]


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
        "GITHUB_HEAD_REF": "release/2.3.4",
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_EVENT_PATH": "event.json",
        "GITHUB_OUTPUT": "outputs",
    }.items():
        monkeypatch.setenv(name, value)
    Path("event.json").write_text(
        json.dumps({"pull_request": {"number": 7, "head": {"sha": "abc"}}})
    )
    Path("pyproject.toml").write_text('[project]\nname="soniccontour"\nversion="2.3.4"\n')
    Path(".github").mkdir()
    Path(".github/release-notes.md").write_text("Install soniccontour-VERSION")
    Path("release-assets").mkdir()
    for ext in ("-py3-none-any.whl", ".tar.gz"):
        Path("release-assets", "soniccontour-2.3.4" + ext).write_bytes(b"test package")
    return client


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


def test_release_pr_waits_for_exact_main_commit(gh: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    pause = Mock()
    monkeypatch.setattr(release.time, "sleep", pause)
    gh.side_effect = [_pr("SUCCESS"), "[]", _runs("wrong"), _runs(event="pull_request"), _runs()]
    release.prepare(_SHA)
    assert pause.call_count == 2
    assert Path("outputs").read_text().splitlines() == ["tag=v2.3.4", "run_id=42"]


@pytest.mark.parametrize("conclusion", ["FAILURE", "SKIPPED", "CANCELLED"])
def test_failed_pr_stops_release(gh: Mock, conclusion: str) -> None:
    gh.return_value = _pr(conclusion)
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


def test_wrong_release_version(gh: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_HEAD_REF", "release/2.3.5")
    with pytest.raises(SystemExit, match="release/2.3.4"):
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
