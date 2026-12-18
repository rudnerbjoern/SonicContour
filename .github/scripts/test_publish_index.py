# SPDX-License-Identifier: GPL-3.0-only
"""Exercise index publication without Git operations or network access."""

import hashlib
import json
from io import BytesIO
from pathlib import Path
from unittest.mock import Mock
from urllib.error import HTTPError

import publish_index as index
import pytest

TAG = "v2.3.4"
WHEEL = "soniccontour-2.3.4-py3-none-any.whl"
SOURCE = "soniccontour-2.3.4.tar.gz"
FILES = {WHEEL: b"wheel", SOURCE: b"source"}
HASHES = {name: hashlib.sha256(data).hexdigest() for name, data in FILES.items()}
MANIFEST = f"{HASHES[WHEEL]}  {WHEEL}\n{HASHES[SOURCE]}  {SOURCE}\n"
DIGEST = hashlib.sha256(MANIFEST.encode()).hexdigest()


def release(tag: str = TAG, *, draft: bool = False, prerelease: bool = False) -> bytes:
    return json.dumps({"tag_name": tag, "draft": draft, "prerelease": prerelease}).encode()


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mock:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("GITHUB_OUTPUT", "outputs")
    monkeypatch.setattr(index, "github", Mock(return_value=release()))
    monkeypatch.setattr(index.time, "sleep", Mock())

    def download(url: str, *, timeout: int) -> BytesIO:
        name = url.split("/")[-1]
        if name.endswith(".sha256"):
            base = name.removesuffix(".sha256")
            return BytesIO(f"{HASHES[base]}  {base}\n".encode())
        return BytesIO(FILES[name])

    monkeypatch.setattr(index, "urlopen", download)
    remote = Mock(return_value={})
    monkeypatch.setattr(index, "indexed", remote)
    return remote


@pytest.mark.usefixtures("client")
@pytest.mark.parametrize(
    "data", [release("v1.0.0rc1"), release(draft=True), release(prerelease=True)]
)
def test_stable_only(data: bytes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(index, "github", Mock(return_value=data))
    with pytest.raises(SystemExit, match="stable"):
        index.stage("testpypi", "", "")


def test_original_test_only(client: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(index, "github", Mock(return_value=release("v0.3.0")))
    monkeypatch.setattr(index, "packages", Mock(return_value=FILES))
    monkeypatch.setattr(index, "ORIGINAL", HASHES)
    index.stage("testpypi", "", "")
    client.assert_called_once_with("test.pypi.org", "v0.3.0")
    assert Path("outputs").read_text().splitlines() == ["test_count=2", "prod_count=0"]
    assert {p.name: p.read_bytes() for p in Path("staging/testpypi").iterdir()} == FILES


@pytest.mark.parametrize("present", [{}, {WHEEL: HASHES[WHEEL]}, HASHES])
def test_resume_production(client: Mock, present: dict[str, str]) -> None:
    client.side_effect = [HASHES, present]
    index.stage("full-release", TAG, DIGEST)
    assert [call.args[0] for call in client.call_args_list] == ["test.pypi.org", "pypi.org"]
    assert {p.name for p in Path("staging/pypi").iterdir()} == FILES.keys() - present.keys()


def test_automatic_uploads(client: Mock) -> None:
    index.stage("full-release", TAG, DIGEST)
    for target in index.HOSTS:
        assert {p.name: p.read_bytes() for p in (Path("staging") / target).iterdir()} == FILES
    assert client.call_count == 2


def test_manual_production_requires_test(client: Mock, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(index, "github", Mock(return_value=release("v0.3.0")))
    monkeypatch.setattr(index, "packages", Mock(return_value=FILES))
    with pytest.raises(SystemExit, match="Unexpected v0.3.0"):
        index.stage("pypi", "", "")
    monkeypatch.setattr(index, "ORIGINAL", HASHES)
    with pytest.raises(SystemExit, match="TestPyPI first"):
        index.stage("pypi", "", "")
    client.side_effect = [HASHES, {}]
    index.stage("pypi", "", "")
    assert Path("outputs").read_text().splitlines() == ["test_count=0", "prod_count=2"]


def test_missing_test_files_block_production(client: Mock) -> None:
    with pytest.raises(SystemExit, match="Incomplete"):
        index.verify("test.pypi.org", TAG, HASHES)
    assert all(call.args[0] == "test.pypi.org" for call in client.call_args_list)
    assert not Path("staging/pypi").exists()


def test_reject_conflict(client: Mock) -> None:
    client.side_effect = [HASHES, {WHEEL: "wrong"}]
    with pytest.raises(SystemExit, match="conflicting"):
        index.stage("full-release", TAG, DIGEST)


@pytest.mark.usefixtures("client")
def test_reject_changed_assets(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(SystemExit, match="differ"):
        index.stage("full-release", TAG, "changed")
    monkeypatch.setattr(index, "urlopen", Mock(side_effect=[BytesIO(b"bad"), BytesIO(b"wrong")]))
    with pytest.raises(SystemExit, match="checksum"):
        index.stage("full-release", TAG, DIGEST)


@pytest.mark.usefixtures("client")
def test_newer_release_stops_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(index, "github", Mock(side_effect=[release(), release("v2.3.5")]))
    with pytest.raises(SystemExit, match="Latest"):
        index.stage("full-release", TAG, DIGEST)
    assert not Path("staging/pypi").exists()


def test_index_responses(monkeypatch: pytest.MonkeyPatch) -> None:
    entry = {"filename": SOURCE, "digests": {"sha256": HASHES[SOURCE]}, "yanked": False}
    responses = [
        HTTPError("url", 404, "absent", None, None),
        HTTPError("url", 403, "denied", None, None),
        BytesIO(json.dumps({"urls": [entry]}).encode()),
        BytesIO(json.dumps({"urls": [dict(entry, yanked=True)]}).encode()),
    ]
    monkeypatch.setattr(index, "urlopen", Mock(side_effect=responses))
    assert index.indexed("pypi.org", TAG) == {}
    with pytest.raises(HTTPError):
        index.indexed("pypi.org", TAG)
    assert index.indexed("pypi.org", TAG) == {SOURCE: HASHES[SOURCE]}
    with pytest.raises(SystemExit, match="yanked"):
        index.indexed("pypi.org", TAG)
