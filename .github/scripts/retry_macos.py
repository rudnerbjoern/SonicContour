# SPDX-License-Identifier: GPL-3.0-only
"""Retry a hosted macOS job only when GitHub never assigned a runner."""

import json
import os
import subprocess

_MAC = "Python on macos-latest"
_UNASSIGNED = "The job was not acquired by Runner of type hosted even after multiple attempts"


def _api(path: str, *, post: bool = False) -> bytes:
    method = "POST" if post else "GET"
    return subprocess.check_output(
        ["gh", "api", "--method", method, f"repos/{os.environ['GH_REPO']}/{path}"], timeout=20
    )


def retry_candidate(run_id: int, attempt: int) -> int | None:
    """Verify the live run, current revision and job-level infrastructure failure."""
    if not 1 <= attempt <= 2:
        return None
    repo = os.environ["GH_REPO"]
    prefix = f"actions/runs/{run_id}"
    run = json.loads(_api(prefix))
    if not (
        run["path"] == ".github/workflows/checks.yml"
        and run["head_repository"]["full_name"] == repo
        and run["status"] == "completed"
        and run["run_attempt"] == attempt
    ):
        return None
    head = run["head_sha"]
    if run["event"] == "pull_request":
        if run["conclusion"] != "failure" or len(run["pull_requests"]) != 1:
            return None
        number = int(run["pull_requests"][0]["number"])
        pull = json.loads(_api(f"pulls/{number}"))
        if not (
            pull["state"] == "open"
            and pull["head"]["repo"]["full_name"] == repo
            and pull["head"]["sha"] == head
            and (not pull["draft"] or pull["head"]["ref"].startswith("release/"))
        ):
            return None
    elif run["event"] == "push":
        if run["head_branch"] != "main" or run["conclusion"] not in ("failure", "cancelled"):
            return None
        if json.loads(_api("commits/main"))["sha"] != head:
            return None
    else:
        return None

    jobs = json.loads(_api(f"{prefix}/jobs?filter=latest"))["jobs"]
    mac = [job for job in jobs if job["name"] == _MAC]
    if len(mac) != 1:
        return None
    job = mac[0]
    if not (
        job["run_attempt"] == attempt
        and job["conclusion"] == "cancelled"
        and job["labels"] == ["macos-latest"]
        and job["runner_id"] == 0
        and not job["runner_name"]
        and job["steps"] == []
    ):
        return None
    # A retry also re-runs dependent jobs. Keep unrelated test failures visible.
    successful = {item["name"] for item in jobs if item["conclusion"] == "success"}
    if not {"Python on ubuntu-latest", "Python on windows-latest"} <= successful:
        return None
    job_id = int(job["id"])
    annotations = json.loads(_api(f"check-runs/{job_id}/annotations"))
    if any(a["annotation_level"] == "failure" and a["message"] == _UNASSIGNED for a in annotations):
        return job_id
    return None


def main() -> None:
    """Submit at most one job retry per completed attempt."""
    run_id = int(os.environ["CHECKS_RUN_ID"])
    attempt = int(os.environ["CHECKS_ATTEMPT"])
    job = retry_candidate(run_id, attempt)
    if job is None:
        print("No current unassigned macOS job eligible for retry.")
        return
    print(f"Retrying unassigned macOS job {job} after attempt {attempt}.")
    _api(f"actions/jobs/{job}/rerun", post=True)


if __name__ == "__main__":
    main()
