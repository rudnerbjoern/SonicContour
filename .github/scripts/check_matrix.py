# SPDX-License-Identifier: GPL-3.0-only
"""Reuse platform checks only for an identical, successfully tested PR tree."""

import json
import os
import re
import subprocess
from pathlib import Path


def _api(path: str) -> bytes:
    return subprocess.check_output(
        ["gh", "api", f"repos/{os.environ['GH_REPO']}/{path}"], timeout=30
    )


def tested_tree(sha: str, tree: str) -> bool:
    """Match the PR head to its run and the synthetic merge tree to main."""
    repo = os.environ["GH_REPO"]
    pulls = [
        pr
        for pr in json.loads(_api(f"commits/{sha}/pulls"))
        if pr["merged_at"]
        and pr["merge_commit_sha"] == sha
        and pr["base"]["ref"] == "main"
        and (pr["head"]["repo"] or {}).get("full_name") == repo
    ]
    if len(pulls) != 1:
        return False
    pr = pulls[0]
    head = pr["head"]["sha"]
    if not re.fullmatch("[0-9a-f]{40}", head):
        return False
    path = f"actions/workflows/checks.yml/runs?event=pull_request&head_sha={head}"
    runs = json.loads(_api(path))["workflow_runs"]
    if not runs:
        return False
    run = max(runs, key=lambda item: int(item["id"]))
    if not (
        run["event"] == "pull_request"
        and run["head_sha"] == head
        and run["head_repository"]["full_name"] == repo
        and run["status"] == "completed"
        and run["conclusion"] == "success"
    ):
        return False
    # Read only metadata. PR artifacts must never supply code or release packages.
    prefix = f"actions/runs/{int(run['id'])}"
    jobs = json.loads(_api(f"{prefix}/jobs?filter=latest"))["jobs"]
    expected = {
        "PR checks",
        *(f"Python on {platform}-latest" for platform in ("ubuntu", "windows", "macos")),
    }
    if not expected.issubset({job["name"] for job in jobs if job["conclusion"] == "success"}):
        return False
    marker = f"pr-{int(pr['number'])}-tree-{tree}"
    artifacts = json.loads(_api(f"{prefix}/artifacts"))["artifacts"]
    return any(item["name"] == marker and item["expired"] is False for item in artifacts)


def main() -> None:
    """Default to all platforms if GitHub cannot confirm the exact tree."""
    try:
        tree = subprocess.check_output(["git", "rev-parse", "HEAD^{tree}"], text=True).strip()
        reuse = tested_tree(os.environ["GITHUB_SHA"], tree)
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ValueError):
        print("::warning::Could not confirm PR checks. Running all platforms.")
        return
    if reuse:
        print(f"Reusing successful Windows and macOS checks for tree {tree}.")
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
            print("reuse=true", file=output)
    else:
        print("No matching PR verification. Running all platforms.")


if __name__ == "__main__":
    main()
