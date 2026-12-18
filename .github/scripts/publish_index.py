# SPDX-License-Identifier: GPL-3.0-only
"""Stage only missing release files and verify the index after upload."""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import urlopen

HOSTS = {"testpypi": "test.pypi.org", "pypi": "pypi.org"}
REPO = "repos/rudnerbjoern/SonicContour"
VERSION = r"(?:0|[1-9][0-9]*)"


def github(path: str, accept: str = "application/vnd.github+json") -> bytes:
    return subprocess.check_output(["gh", "api", f"{REPO}/{path}", "-H", f"Accept: {accept}"])


def latest(expected: str) -> str:
    release = json.loads(github("releases/latest"))
    tag = release["tag_name"]
    if (
        release["draft"]
        or release["prerelease"]
        or not re.fullmatch(rf"v{VERSION}\.{VERSION}\.{VERSION}", tag)
    ):
        raise SystemExit("Expected a stable GitHub release tagged vX.Y.Z.")
    if expected and tag != expected:
        raise SystemExit(f"Latest release is {tag}, expected {expected}.")
    return tag


def packages(tag: str) -> dict[str, bytes]:
    """Fetch exact names only. Check both sidecars before staging any file."""
    result = {}
    for suffix in ("-py3-none-any.whl", ".tar.gz"):
        name = f"soniccontour-{tag[1:]}{suffix}"
        url = f"https://github.com/rudnerbjoern/SonicContour/releases/download/{tag}/{name}"
        with urlopen(url, timeout=30) as stream:
            data = stream.read()
        digest = hashlib.sha256(data).hexdigest()
        with urlopen(url + ".sha256", timeout=30) as stream:
            if not data or stream.read() != f"{digest}  {name}\n".encode("ascii"):
                raise SystemExit(f"GitHub checksum mismatch for {name}.")
        result[name] = data
    return result


def indexed(host: str, tag: str) -> dict[str, str]:
    url = f"https://{host}/pypi/soniccontour/{tag[1:]}/json"
    try:
        with urlopen(url, timeout=20) as response:
            files = json.load(response)["urls"]
    except HTTPError as error:
        if error.code == 404:
            return {}
        raise
    if any(file["yanked"] for file in files):
        raise SystemExit(f"Refusing to publish a yanked version on {host}.")
    return {file["filename"]: file["digests"]["sha256"] for file in files}


def missing(host: str, tag: str, hashes: dict[str, str]) -> set[str]:
    existing = indexed(host, tag)
    if not existing.items() <= hashes.items():
        raise SystemExit(f"Unexpected or conflicting files for {tag} on {host}.")
    return hashes.keys() - existing.keys()


def verify(host: str, tag: str, hashes: dict[str, str]) -> None:
    """Allow up to two minutes for the index to expose both digests."""
    for attempt in range(13):
        if not missing(host, tag, hashes):
            print(f"Verified both files for {tag} on {host}.")
            return
        if attempt < 12:
            time.sleep(10)
    raise SystemExit(f"Incomplete release on {host}.")


# The release predating index publication has no workflow outputs to pin its bytes.
ORIGINAL = {
    "soniccontour-0.3.0-py3-none-any.whl": "8550c0ca91c74bb846bcdc97d791f7bb917bb64aa7473e20804cb82d937608ca",
    "soniccontour-0.3.0.tar.gz": "d2d1c8b49e625bca3585b49f24ebf3e4253c2095b411344ca952c02031e0305d",
}


def stage(mode: str, expected_tag: str, expected_digest: str) -> None:
    if mode == "full-release":
        if not expected_tag or not expected_digest:
            raise SystemExit("Missing verified GitHub release outputs.")
    elif mode in HOSTS:
        expected_tag = "v0.3.0"
    else:
        raise SystemExit("Unknown release mode.")
    tag = latest(expected_tag)
    files = packages(tag)
    hashes = {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}
    manifest = "".join(f"{digest}  {name}\n" for name, digest in sorted(hashes.items()))
    if mode == "full-release":
        if hashlib.sha256(manifest.encode("ascii")).hexdigest() != expected_digest:
            raise SystemExit("Release files differ from the tested packages.")
    elif hashes != ORIGINAL:
        raise SystemExit("Unexpected v0.3.0 packages.")

    test = missing(HOSTS["testpypi"], tag, hashes)
    if mode == "pypi" and test:
        raise SystemExit("Verify the complete v0.3.0 release on TestPyPI first.")
    prod = set() if mode == "testpypi" else missing(HOSTS["pypi"], tag, hashes)
    latest(tag)
    root = Path("staging")
    root.mkdir()
    for target, pending in (("testpypi", test), ("pypi", prod)):
        folder = root / target
        folder.mkdir()
        for name in pending:
            (folder / name).write_bytes(files[name])
    (root / "manifest.json").write_text(
        json.dumps({"tag": tag, "hashes": hashes}), encoding="ascii"
    )
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as output:
        print(f"test_count={len(test)}", f"prod_count={len(prod)}", sep="\n", file=output)


if __name__ == "__main__":
    action = sys.argv[1]
    if action == "stage":
        stage(os.environ["MODE"], os.environ["EXPECTED_TAG"], os.environ["EXPECTED_DIGEST"])
    else:
        saved = json.loads(Path("staging/manifest.json").read_bytes())
        verify(HOSTS[action], saved["tag"], saved["hashes"])
        latest(saved["tag"])
