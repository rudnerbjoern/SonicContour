# SPDX-License-Identifier: GPL-3.0-only
"""Synthetic silent MP3 frames with known boundaries, no external recordings."""

import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from typing import Literal
from unittest.mock import patch

import jsonschema
import pytest

from soniccontour import Integrity, IntegrityIssue, Track, analyze, analyze_batch, lighting, prepare
from soniccontour._mp3 import inspect_mp3
from soniccontour.cli import main

# MPEG-1 Layer III at 48 kHz, 128 kbit/s. Zero side information and payload
# encode silence. Each 384-byte frame lasts exactly 24 ms.
FRAME = b"\xff\xfb\x94\x00" + bytes(380)
GAP = b"invalid frame"
PREFIX = FRAME * 50


@pytest.fixture
def damaged(tmp_path: Path) -> Path:
    path = tmp_path / "gap.mp3"
    path.write_bytes(PREFIX + GAP + PREFIX)
    return path


def expected() -> Integrity:
    return Integrity(
        status="warning",
        issues=(
            IntegrityIssue(
                code="invalid_mpeg_header",
                time_s=1.2,
                byte_offset=len(PREFIX),
                skipped_bytes=len(GAP),
                recovered=True,
                severity="medium",
            ),
        ),
    )


@pytest.mark.parametrize("backend", ["thread", "process"])
def test_mixed_batch(damaged: Path, tmp_path: Path, backend: Literal["thread", "process"]) -> None:
    clean = tmp_path / "clean.mp3"
    clean.write_bytes(PREFIX * 2)
    invalid = tmp_path / "unreadable.mp3"
    invalid.write_bytes(GAP)
    paths = [damaged, clean, invalid, damaged]
    rows = analyze_batch(paths, backend=backend, workers=2, device="cpu")
    assert [row.path for row in rows] == paths
    recovered, good, failed, duplicate = rows
    assert recovered == duplicate
    assert recovered.error is None and recovered.track is not None
    assert recovered.track.integrity == expected()
    assert recovered.track.energy.flow and recovered.track.file.duration_s > 2
    assert good.error is None and good.track is not None and good.track.integrity is None
    assert "integrity" not in json.loads(good.track.to_json())
    assert failed.track is None and failed.error


def test_snapshot_cache_and_exports(damaged: Path, tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    result = analyze(damaged, cache_dir=cache, device="cpu")
    snapshot = prepare(damaged, device="cpu")
    with patch("soniccontour.audio.decode", side_effect=AssertionError):
        assert analyze_batch([damaged], cache_dir=cache, device="cpu")[0].track == result
        assert snapshot.analyze().integrity == expected()
    assert result.integrity == expected()
    assert list(json.loads(result.to_json()))[:2] == ["schema_version", "integrity"]
    assert Track.from_json(result.to_json()) == result
    for view in (result, result.summary(), lighting(result)):
        payload = view.model_dump(mode="json")
        assert payload["integrity"] == expected().model_dump(mode="json")
        jsonschema.validate(payload, type(view).model_json_schema())
    assert damaged.read_bytes() == PREFIX + GAP + PREFIX


@pytest.mark.parametrize("options", [[], ["--summary"], ["--lighting"]])
def test_cli_warning_is_success(
    damaged: Path,
    options: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    args = ["soniccontour", "--batch", str(damaged), "--device", "cpu", *options]
    monkeypatch.setattr(sys, "argv", args)
    main()
    report = json.loads(capsysbinary.readouterr().out)
    assert report["integrity_summary"]["by_severity"] == {"low": 0, "medium": 1, "high": 0}
    (row,) = report["results"]
    assert row["error"] is None
    assert row["track"]["integrity"] == expected().model_dump(mode="json")
    if not options:
        assert list(row["track"])[:2] == ["schema_version", "integrity"]
    elif "--lighting" in options:
        assert list(row["track"])[:2] == ["format", "integrity"]


def test_worker_returns_warning_and_continues(damaged: Path) -> None:
    request = json.dumps({"command": "analyze", "paths": [str(damaged)]})
    run = subprocess.run(
        [sys.executable, "-m", "soniccontour", "--serve", "--summary", "--device", "cpu"],
        input=((request + "\n") * 2 + '{"command":"shutdown"}\n').encode(),
        capture_output=True,
        check=True,
        timeout=60,
    )
    reply, second, shutdown = map(json.loads, run.stdout.splitlines())
    assert reply["ok"] and second["ok"] and shutdown["ok"]
    assert reply["integrity_summary"] == second["integrity_summary"]
    assert reply["integrity_summary"]["warned_inputs"] == 1
    totals = shutdown["integrity_summary"]
    assert totals["total_inputs"] == totals["warned_inputs"] == totals["total_issues"] == 2
    assert totals["by_code"] == {"invalid_mpeg_header": 2}
    assert totals["by_severity"] == {"low": 0, "medium": 2, "high": 0}
    (row,) = reply["results"]
    assert row["error"] is None
    assert row["track"]["integrity"] == expected().model_dump(mode="json")


def test_tags_variable_bitrate_and_false_sync() -> None:
    # ID3v2 contains two fake frames (768 bytes as a synchsafe integer).
    tag = b"ID3\x04\x00\x00\x00\x00\x06\x00" + FRAME * 2
    padded = b"\xff\xfa\xa6\x00" + bytes(477)  # 160 kbit/s with CRC and padding
    audio = (FRAME + padded) * 4
    trailer = b"TAG" + bytes(125)
    assert inspect_mp3(BytesIO(tag + audio + trailer), 48000) is None
    gap = GAP + FRAME + GAP
    report = inspect_mp3(BytesIO(tag + audio + gap + audio + GAP + audio), 48000)
    assert report
    first, second = report.issues
    assert first.byte_offset == len(tag + audio) and first.skipped_bytes == len(gap)
    assert first.time_s == 0.192
    assert second.byte_offset == len(tag + audio + gap + audio)
    assert second.time_s == 0.384 and second.skipped_bytes == len(GAP)


@pytest.mark.parametrize(("version", "rate", "size"), [(0xF3, 24000, 192), (0xE3, 12000, 384)])
def test_low_rates_and_block_boundaries(version: int, rate: int, size: int) -> None:
    # 64 kbit/s, 576 samples per frame. Split a recovery header across reads.
    frame = bytes([0xFF, version, 0x84, 0]) + bytes(size - 4)
    prefix = frame * 10
    gap = b"\xff" * 5000
    with patch("soniccontour._mp3._BLOCK", len(prefix + gap) + 1):
        report = inspect_mp3(BytesIO(prefix + gap + prefix), rate)
    assert report
    (issue,) = report.issues
    assert issue.skipped_bytes == len(gap) and issue.byte_offset == len(prefix)
    assert issue.time_s == 5760 / rate


def test_optional_scan_read_failure() -> None:
    stream = BytesIO(PREFIX)
    with patch.object(stream, "read", side_effect=OSError):
        assert inspect_mp3(stream, 48000) is None


def test_damaged_header_and_unconfirmed_trailer() -> None:
    # False syncs with a different rate, free bitrate and reserved bitrate.
    broken = b"\x00" + FRAME[1:] + b"\xff\xfb\x90\x00\xff\xfb\x04\x00\xff\xfb\xf4\x00"
    data = PREFIX + broken + PREFIX + GAP + FRAME
    report = inspect_mp3(BytesIO(data), 48000)
    assert report
    (issue,) = report.issues
    assert issue.byte_offset == len(PREFIX) and issue.skipped_bytes == len(broken)
