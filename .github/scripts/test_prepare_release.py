# SPDX-License-Identifier: GPL-3.0-only
"""Test release preparation without pushing anything or contacting GitHub."""

import tomllib
from datetime import date
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from scripts import prepare_release as prep

OLD = "0.9.9"
NEW = "0.10.0"
DAY = date(2026, 12, 17)
SHA = "a" * 40


def test_installation_links() -> None:
    """Keep package links usable when PyPI renders the README outside GitHub."""
    project = tomllib.loads((prep.ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    urls = project["urls"]
    assert {"Homepage", "Documentation", "Source", "Issues", "Changelog"} <= urls.keys()
    assert all(url.startswith("https://") for url in urls.values())
    readme = (prep.ROOT / "README.md").read_text(encoding="utf-8")
    assert "python -m pip install soniccontour\n" in readme
    assert "https://pypi.org/project/soniccontour/" in readme
    assert "](docs/" not in readme
    assert "raw.githubusercontent.com/rudnerbjoern/SonicContour/main/docs/images/" in readme
    notes = (prep.ROOT / ".github/release-notes.md").read_text(encoding="utf-8")
    assert f"pip install soniccontour=={NEW}\n" in notes.replace("VERSION", NEW)


def write_sources(folder: Path) -> None:
    (folder / "docs").mkdir(parents=True, exist_ok=True)
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "soniccontour"\nversion = "{OLD}"\ndependencies = ["other=={OLD}"]\n'
    )
    (folder / "uv.lock").write_text(
        f'[[package]]\nname = "soniccontour"\nversion = "{OLD}"\n'
        f'[[package]]\nname = "other"\nversion = "{OLD}"\n'
    )
    (folder / "README.md").write_text("python -m pip install soniccontour\n")
    (folder / "docs/json.md").write_text(f"SonicContour {OLD} reads schema 1.0\n")
    (folder / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## Unreleased\n\nNew feature\n\n## {OLD} — 2026-10-10\n",
        encoding="utf-8",
    )


def lock(folder: Path, count: int = 1) -> None:
    p = folder / "uv.lock"
    p.write_text(p.read_text().replace(OLD, NEW, count))


def test_only_current_package_references_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_sources(tmp_path)
    cli = Mock(side_effect=lambda *args, cwd: lock(cwd))
    monkeypatch.setattr(prep, "run", cli)
    prep.update_files(tmp_path, NEW, DAY)
    cli.assert_called_once_with("uv", "lock", cwd=tmp_path)
    assert "other==0.9.9" in (tmp_path / "pyproject.toml").read_text()
    assert (tmp_path / "uv.lock").read_text().count(OLD) == 1
    assert (tmp_path / "docs/json.md").read_text() == "SonicContour 0.10.0 reads schema 1.0\n"
    assert "README.md" not in prep.FILES
    assert (tmp_path / "README.md").read_text() == "python -m pip install soniccontour\n"
    log = (tmp_path / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "## 0.10.0 — 2026-12-17\n\nNew feature" in log
    assert "## 0.9.9 — 2026-10-10" in log


@pytest.mark.parametrize("version", [OLD, "0.1.0", "0.01.1", "1.0", "v1.0.0", "1.0.0rc1"])
def test_invalid_or_nonincreasing_version(tmp_path: Path, version: str) -> None:
    write_sources(tmp_path)
    with pytest.raises(SystemExit):
        prep.update_files(tmp_path, version, DAY)


def test_refuse_unrelated_lock_updates(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    write_sources(tmp_path)
    monkeypatch.setattr(prep, "run", Mock(side_effect=lambda *args, cwd: lock(cwd, 2)))
    with pytest.raises(SystemExit, match="lockfile"):
        prep.update_files(tmp_path, NEW, DAY)


@pytest.mark.parametrize("entry", ["## Unreleased\n", "## 1.0.0 — Unreleased\n\nText", ""])
def test_missing_or_mismatched_notes(tmp_path: Path, entry: str) -> None:
    write_sources(tmp_path)
    (tmp_path / "CHANGELOG.md").write_text(
        f"# Changelog\n\n{entry}\n## {OLD} — 2026-10-10\n", encoding="utf-8"
    )
    with pytest.raises(SystemExit, match="Unreleased"):
        prep.update_files(tmp_path, NEW, DAY)


@pytest.mark.parametrize(
    "refs", ["", "other\trefs/heads/main", f"{SHA}\trefs/heads/main\nb\trefs/tags/v{NEW}"]
)
def test_remote_conflicts(monkeypatch: pytest.MonkeyPatch, refs: str) -> None:
    url = "git@github.com:example/SonicContour.git"
    monkeypatch.setattr(prep, "git", Mock(side_effect=["main", SHA, "", "", "", url, url, refs]))
    with pytest.raises(SystemExit, match="origin/main"):
        prep.check_base("release/" + NEW, SHA)


@pytest.mark.parametrize("mode", ["rehearse", "failed", "changed", "open"])
def test_publication_boundary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    write_sources(tmp_path)
    monkeypatch.setattr(prep, "ROOT", tmp_path)
    check = Mock(return_value="example/SonicContour")
    monkeypatch.setattr(prep, "check_base", check)
    monkeypatch.setattr(prep, "git", Mock(side_effect=[SHA, SHA, "", "tree", "tree"]))
    commands = Mock()
    monkeypatch.setattr(prep, "run", commands)

    def simulate(folder: Path, version: str, today: date) -> None:
        write_sources(folder)
        (folder / "docs/json.md").write_text(version)

    monkeypatch.setattr(prep, "update_files", simulate)
    tests = Mock()
    monkeypatch.setattr(prep, "verify", tests)
    if mode == "failed":
        tests.side_effect = SystemExit("test failure")
    if mode == "changed":
        check.side_effect = ["example/SonicContour", "other/SonicContour"]
    if mode in {"failed", "changed"}:
        with pytest.raises(SystemExit):
            prep.prepare(NEW, False)
    else:
        prep.prepare(NEW, mode == "rehearse")
    tests.assert_called_once()
    assert not tests.call_args.args[0].exists()
    if mode == "rehearse":
        check.assert_not_called()
        assert all(c.args[0] != prep.GH for c in commands.call_args_list)
    writes = [
        c
        for c in commands.call_args_list
        if c.args[:2] in {("git", "switch"), ("git", "commit"), ("git", "push"), (prep.GH, "pr")}
    ]
    if mode != "open":
        assert not writes
        assert OLD in (tmp_path / "docs/json.md").read_text()
        return
    assert len(writes) == 4
    assert writes[0] == call("git", "switch", "-c", "release/" + NEW)
    assert writes[1] == call(
        "git",
        "commit",
        "--only",
        "-m",
        f":wrench: chore(release): prepare SonicContour {NEW}",
        "--",
        *prep.FILES,
    )
    assert writes[2] == call("git", "push", "-u", "origin", "release/" + NEW)
    assert writes[3].args[:9] == (
        prep.GH,
        "pr",
        "create",
        "--repo",
        "example/SonicContour",
        "--base",
        "main",
        "--head",
        "release/" + NEW,
    )
    assert (tmp_path / "docs/json.md").read_text() == NEW
