# SPDX-License-Identifier: GPL-3.0-only
"""Prepare and test a release from committed sources before opening a PR."""

import argparse
import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
FILES = ("pyproject.toml", "uv.lock", "README.md", "docs/json.md", "CHANGELOG.md")
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
GH = "gh.exe" if os.name == "nt" else "gh"


def run(*args: str, cwd: Path = ROOT, capture: bool = False) -> str:
    """Run without a shell. Keep Git and uv output visible during long checks."""
    env = os.environ.copy()
    if args[0] == "uv":
        # The parent may itself be running under uv. Use the clone's environment.
        for key in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "PYTHONPATH"):
            env.pop(key, None)
    result = subprocess.run(
        args, cwd=cwd, check=True, env=env, stdout=subprocess.PIPE if capture else None
    )
    return result.stdout.decode("utf-8").strip() if capture else ""


def git(*args: str, cwd: Path = ROOT) -> str:
    return run("git", *args, cwd=cwd, capture=True)


def version_key(version: str) -> tuple[int, ...]:
    if not re.fullmatch(VERSION, version):
        raise SystemExit("Expected a release version in X.Y.Z format.")
    return tuple(map(int, version.split(".")))


def update_files(folder: Path, version: str, today: date) -> None:
    """Replace only current package references. Keep historical and schema versions."""
    files = {path: (folder / path).read_text(encoding="utf-8") for path in FILES}
    project = tomllib.loads(files["pyproject.toml"])["project"]
    old = project["version"]
    if project["name"] != "soniccontour" or version_key(version) <= version_key(old):
        raise SystemExit(f"Expected a SonicContour version newer than {old}.")

    def replace(name: str, before: str, after: str) -> None:
        if files[name].count(before) != 1:
            raise SystemExit(f"Expected one occurrence of {before!r} in {name}.")
        files[name] = files[name].replace(before, after)

    replace("pyproject.toml", f'version = "{old}"', f'version = "{version}"')
    old_wheel = f"soniccontour-{old}-py3-none-any.whl"
    new_wheel = f"soniccontour-{version}-py3-none-any.whl"
    replace(
        "README.md",
        f"releases/download/v{old}/{old_wheel}",
        f"releases/download/v{version}/{new_wheel}",
    )
    replace("README.md", f"pip install ./{old_wheel}", f"pip install ./{new_wheel}")
    replace("docs/json.md", f"SonicContour {old} reads", f"SonicContour {version} reads")
    headings = re.findall(r"^## (.+)$", files["CHANGELOG.md"], re.MULTILINE)
    if not headings or headings[0] not in ("Unreleased", f"{version} — Unreleased"):
        raise SystemExit("Add an Unreleased section at the top of CHANGELOG.md.")
    if any(h.startswith(f"{version} — ") for h in headings[1:]):
        raise SystemExit(f"CHANGELOG.md already lists {version}.")
    notes = files["CHANGELOG.md"].split("\n## ", 2)[1].partition("\n")[2]
    if not notes.strip():
        raise SystemExit("Add release notes under the Unreleased heading.")
    replace("CHANGELOG.md", f"\n## {headings[0]}\n", f"\n## {version} — {today.isoformat()}\n")

    # uv owns the lockfile. A version bump must leave dependency resolution intact.
    expected = tomllib.loads(files["uv.lock"])
    packages = [p for p in expected["package"] if p["name"] == "soniccontour"]
    if len(packages) != 1 or packages[0]["version"] != old:
        raise SystemExit("The locked package version differs from pyproject.toml.")
    packages[0]["version"] = version
    for name, text in files.items():
        if name != "uv.lock":
            (folder / name).write_text(text, encoding="utf-8", newline="\n")
    run("uv", "lock", cwd=folder)
    if tomllib.loads((folder / "uv.lock").read_text(encoding="utf-8")) != expected:
        raise SystemExit("Unexpected lockfile changes. Review dependencies separately.")


def verify(folder: Path, version: str) -> None:
    """Run the repository checks, then verify the built wheel outside the checkout."""
    run("uv", "sync", "--locked", cwd=folder)
    for command in (
        ("ruff", "check", "."),
        ("ruff", "format", "--check", "."),
        ("pyright",),
        (
            "pytest",
            "tests",
            ".github/scripts",
            "--cov=soniccontour",
            "--cov-report=term-missing",
            "--cov-fail-under=90",
        ),
    ):
        run("uv", "run", "--locked", *command, cwd=folder)
    run("uv", "build", cwd=folder)
    dist = folder / "dist"
    wheel = dist / f"soniccontour-{version}-py3-none-any.whl"
    archive = dist / f"soniccontour-{version}.tar.gz"
    if not wheel.is_file() or not archive.is_file():
        raise SystemExit(f"Missing release packages for {version}.")
    schema = run(
        "uv",
        "run",
        "--no-project",
        "--python",
        (folder / ".python-version").read_text().strip(),
        "--with",
        str(wheel),
        "soniccontour",
        "--schema",
        cwd=folder.parent,
        capture=True,
    )

    with ZipFile(wheel) as package:
        if "soniccontour/py.typed" not in package.namelist() or json.loads(schema) != json.loads(
            package.read("soniccontour/track.schema.json")
        ):
            raise SystemExit("Wheel type marker or CLI schema verification failed.")


def check_base(branch: str, base: str) -> str:
    """Validate the release destination before touching the local checkout."""
    if git("branch", "--show-current") != "main" or git("rev-parse", "HEAD") != base:
        raise SystemExit("Run from main at the commit you want to release.")
    if git("status", "--porcelain", "--", *FILES):
        raise SystemExit("Release files have local edits. Commit those changes first.")
    tag = "v" + branch.removeprefix("release/")
    if git("branch", "--list", branch) or git("tag", "--list", tag):
        raise SystemExit(f"{branch} or {tag} already exists locally.")
    url = git("remote", "get-url", "--push", "--all", "origin")
    match = re.fullmatch(
        r"(?:https://github\.com/|git@github\.com:|ssh://git@github\.com/)"
        r"([\w.-]+/[\w.-]+?)(?:\.git)?",
        url,
    )
    if not match or git("remote", "get-url", "origin") != url:
        raise SystemExit("Expected a single GitHub repository for origin.")
    refs = git(
        "ls-remote",
        "--refs",
        "origin",
        "refs/heads/main",
        f"refs/heads/{branch}",
        f"refs/tags/{tag}",
    )
    if refs != f"{base}\trefs/heads/main":
        raise SystemExit(f"Check origin/main and whether {branch} or {tag} already exists.")
    return match[1]


def prepare(version: str, dry_run: bool) -> None:
    """Test a disposable copy of HEAD so a failed check leaves the checkout intact."""
    version_key(version)
    branch = f"release/{version}"
    base = git("rev-parse", "HEAD")
    repo = ""
    if not dry_run:
        repo = check_base(branch, base)
        run(GH, "repo", "view", repo, "--json", "nameWithOwner")
    with TemporaryDirectory(prefix="soniccontour-release-") as tmp:
        folder = Path(tmp) / "checkout"
        run(
            "git",
            "clone",
            "--quiet",
            "--local",
            "--no-hardlinks",
            "--single-branch",
            str(ROOT),
            str(folder),
        )
        if git("rev-parse", "HEAD", cwd=folder) != base:
            raise SystemExit("HEAD changed while preparing the release.")
        update_files(folder, version, date.today())
        run("git", "diff", "--check", cwd=folder)
        run("git", "diff", "--", *FILES, cwd=folder)
        verify(folder, version)
        if dry_run:
            print(f"Dry run passed for {branch} at {base}. No branch or PR created.")
            return
        if check_base(branch, base) != repo:
            raise SystemExit("The release destination changed during validation.")
        git("add", "--", *FILES, cwd=folder)
        tested_tree = git("write-tree", cwd=folder)
        run("git", "switch", "-c", branch)
        for path in FILES:
            (ROOT / path).write_bytes((folder / path).read_bytes())

    run(
        "git",
        "commit",
        "--only",
        "-m",
        f":wrench: chore(release): prepare SonicContour {version}",
        "--",
        *FILES,
    )
    if git("rev-parse", "HEAD^{tree}") != tested_tree:
        raise SystemExit("Local commit differs from the tested tree. Inspect it before pushing.")
    run("git", "push", "-u", "origin", branch)
    run(
        GH,
        "pr",
        "create",
        "--repo",
        repo,
        "--base",
        "main",
        "--head",
        branch,
        "--title",
        f"Release SonicContour v{version}",
        "--body",
        f"Prepare SonicContour {version}. See CHANGELOG.md for the release notes.\n\n"
        "Ruff, Pyright, the test suite, release simulations, build and wheel checks passed "
        "locally. Merging triggers publication after the checks on main pass.",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version", help="Next package version in X.Y.Z format")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Test committed HEAD in a temporary copy without pushing or opening a PR",
    )
    args = parser.parse_args()
    try:
        prepare(args.version, args.dry_run)
    except (OSError, subprocess.CalledProcessError) as error:
        sys.exit(f"Release preparation stopped. {error}")


if __name__ == "__main__":
    main()
