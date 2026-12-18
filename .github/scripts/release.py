# SPDX-License-Identifier: GPL-3.0-only
"""Validate a SonicContour release and publish the exact packages tested on main."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import tomllib
from pathlib import Path

_VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"


def _gh(*args: str, body: bytes | None = None) -> bytes:
    return subprocess.check_output(["gh", *args], input=body)


def _api(path: str) -> str:
    return f"repos/{os.environ['GH_REPO']}/{path}"


def _version(branch: str | None = None) -> str:
    with Path("pyproject.toml").open("rb") as stream:
        project = tomllib.load(stream)["project"]
    version = project["version"]
    if project["name"] != "soniccontour" or not re.fullmatch(_VERSION, version):
        raise SystemExit("Expected soniccontour with a version in X.Y.Z format.")
    if branch is not None and branch != f"release/{version}":
        raise SystemExit(f"Expected release/{version} to match pyproject.toml.")
    return version


def _release_branch(sha: str) -> str | None:
    """Identify the merged release PR by its exact commit on main."""
    pulls = json.loads(_gh("api", _api(f"commits/{sha}/pulls")))
    matches = [
        pr
        for pr in pulls
        if pr["merged_at"]
        and pr["merge_commit_sha"] == sha
        and pr["base"]["ref"] == "main"
        and (pr["head"]["repo"] or {}).get("full_name") == os.environ["GH_REPO"]
        and pr["head"]["ref"].startswith("release/")
    ]
    if not matches:
        return None
    if len(matches) != 1:
        raise SystemExit("Ambiguous release PR for the main commit.")
    pr = matches[0]
    state = json.loads(
        _gh(
            "pr",
            "view",
            str(pr["number"]),
            "--repo",
            os.environ["GH_REPO"],
            "--json",
            "state,headRefOid,statusCheckRollup",
        )
    )
    if state["state"] != "MERGED" or state["headRefOid"] != pr["head"]["sha"]:
        raise SystemExit("PR state or head commit does not match the merged PR.")
    results = [
        check.get("conclusion")
        for check in state["statusCheckRollup"]
        if check.get("workflowName") == "Check SonicContour"
        and check.get("name") == "PR checks"
        and check.get("conclusion") != "SKIPPED"
    ]
    if not results or any(result != "SUCCESS" for result in results):
        raise SystemExit("The merged PR needs a successful Check SonicContour / PR checks result.")
    return pr["head"]["ref"]


def _main_run(sha: str, manual: bool) -> int:
    # The release workflow can start before the checks for the same push.
    # A manual Checks run on main also allows refreshing expired CI artifacts.
    allowed = {"push", "workflow_dispatch"} if manual else {"push"}
    path = _api(f"actions/workflows/checks.yml/runs?branch=main&head_sha={sha}&per_page=100")
    deadline = time.monotonic() + 15 * 60
    while time.monotonic() < deadline:
        runs = json.loads(_gh("api", path))["workflow_runs"]
        matching = [
            run
            for run in runs
            if run["event"] in allowed
            and run["head_branch"] == "main"
            and run["head_sha"] == sha
            and run["repository"]["full_name"] == os.environ["GH_REPO"]
        ]
        if matching:
            run = max(matching, key=lambda item: int(item["id"]))
            if run["status"] == "completed":
                if run["conclusion"] != "success":
                    raise SystemExit("The main checks failed. Review the run before retrying.")
                return int(run["id"])
        print(f"Waiting for Check SonicContour on main at {sha} ...", flush=True)
        time.sleep(15)
    raise SystemExit("No successful checks in 15 minutes. Check the main run and retry.")


def _verify_tag(tag: str, sha: str, *, required: bool = False) -> None:
    refs = json.loads(_gh("api", _api(f"git/matching-refs/tags/{tag}")))
    if any(ref["ref"] == f"refs/tags/{tag}" for ref in refs):
        commit = json.loads(_gh("api", _api(f"commits/tags/{tag}")))
        if commit["sha"] != sha:
            raise SystemExit(f"{tag} already points to another commit.")
    elif required:
        raise SystemExit(f"Missing tag {tag} for a published release.")


def prepare(sha: str) -> None:
    """Require the selected commit, matching version and successful CI before publishing."""
    event = os.environ["GITHUB_EVENT_NAME"]
    if os.environ["GITHUB_REF"] != "refs/heads/main" or event not in {"push", "workflow_dispatch"}:
        raise SystemExit("Releases require a push or manual run on main.")
    manual = event == "workflow_dispatch"
    branch = None if manual else _release_branch(sha)
    if not manual and branch is None:
        print("No matching release PR for this main commit. Skipping publication.")
        return
    tag = "v" + _version(branch)
    _verify_tag(tag, sha)
    run_id = _main_run(sha, manual)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"tag={tag}", f"run_id={run_id}", sep="\n", file=output)


def _assets(version: str) -> list[Path]:
    folder = Path(os.environ["RUNNER_TEMP"]) / "release-assets"
    packages = [folder / f"soniccontour-{version}{s}" for s in ("-py3-none-any.whl", ".tar.gz")]
    if set(folder.iterdir()) != set(packages):
        raise SystemExit("Expected exactly the versioned wheel and source archive.")
    assets = []
    for package in packages:
        if package.is_symlink() or not package.is_file() or not package.stat().st_size:
            raise SystemExit(f"Invalid release asset {package.name}.")
        digest = hashlib.sha256(package.read_bytes()).hexdigest()
        checksum = package.with_name(package.name + ".sha256")
        checksum.write_text(f"{digest}  {package.name}\n", encoding="ascii", newline="\n")
        assets.extend((package, checksum))
    return assets


def publish(sha: str) -> None:
    """Resume a matching draft and check all bytes before making the release public."""
    tag = os.environ["RELEASE_TAG"]
    version = tag.removeprefix("v")
    if not re.fullmatch(_VERSION, version) or tag != "v" + version:
        raise SystemExit("Invalid release tag.")
    files = _assets(version)
    _verify_tag(tag, sha)
    pages = json.loads(_gh("api", "--paginate", "--slurp", _api("releases?per_page=100")))
    existing = [r for page in pages for r in page if r["tag_name"] == tag]
    if len(existing) > 1:
        raise SystemExit(f"Ambiguous releases for {tag}.")
    if existing:
        release = existing[0]
    else:
        notes = Path(".github/release-notes.md").read_text(encoding="utf-8")
        payload = {
            "tag_name": tag,
            "name": tag,
            "target_commitish": sha,
            "draft": True,
            "body": notes.replace("VERSION", version),
            "generate_release_notes": True,
        }
        release = json.loads(
            _gh(
                "api",
                "--method",
                "POST",
                _api("releases"),
                "--input",
                "-",
                body=json.dumps(payload).encode(),
            )
        )
    if release["draft"] and release["target_commitish"] != sha:
        raise SystemExit("Draft is for a different or ambiguous commit.")
    if not release["draft"]:
        _verify_tag(tag, sha, required=True)

    resource = _api(f"releases/{int(release['id'])}")
    for attempt in range(2):
        assets = {asset["name"]: asset for asset in release["assets"]}
        if release["draft"] and assets.keys() - {p.name for p in files}:
            raise SystemExit("Unexpected attachments in the release draft.")
        pending: list[str] = []
        for path in files:
            asset = assets.get(path.name)
            if not asset or asset["state"] != "uploaded":
                pending.append(str(path))
                continue
            remote = _gh(
                "api",
                "-H",
                "Accept: application/octet-stream",
                _api(f"releases/assets/{int(asset['id'])}"),
            )
            if remote != path.read_bytes():
                raise SystemExit(f"Existing release asset differs: {path.name}")
        if not pending:
            break
        if attempt or not release["draft"]:
            raise SystemExit("Incomplete assets. Published releases cannot be modified.")
        # Only missing or interrupted draft attachments may be uploaded again.
        _gh("release", "upload", tag, *pending, "--clobber")
        release = json.loads(_gh("api", resource))
    if release["draft"]:
        if release["target_commitish"] != sha or release["tag_name"] != tag:
            raise SystemExit("Draft target changed during upload.")
        _verify_tag(tag, sha)
        published = json.loads(_gh("api", "--method", "PATCH", resource, "-F", "draft=false"))
        if published["draft"] or published["tag_name"] != tag:
            raise SystemExit("GitHub did not confirm publication of the expected release.")
    _verify_tag(tag, sha, required=True)
    print(f"Verified GitHub release {tag} at {sha}.")


if __name__ == "__main__":
    if sys.argv[1] == "check-version":
        _version(os.environ["GITHUB_HEAD_REF"])
        raise SystemExit(0)
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    if head != os.environ["RELEASE_SHA"]:
        raise SystemExit("The checkout does not match the selected release commit.")
    {"prepare": prepare, "publish": publish}[sys.argv[1]](head)
