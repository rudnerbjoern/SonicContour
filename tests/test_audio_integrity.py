# SPDX-License-Identifier: GPL-3.0-only
"""Truncate synthetic noise and silent MP3 frames at independently known offsets."""

from io import BytesIO
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from soniccontour import Track, analyze, analyze_batch, summarize_integrity
from soniccontour._integrity import inspect_container
from soniccontour._mp3 import inspect_mp3
from soniccontour.audio import decode

# 128 kbit/s MPEG-1 stereo at 48 kHz, 384 bytes and 24 ms per silent frame.
FRAME = b"\xff\xfb\x94\x00" + bytes(380)


@pytest.mark.parametrize(
    ("fmt", "code"),
    [
        ("WAV", "truncated_wav_data"),
        ("WAVEX", "truncated_wav_data"),
        ("RF64", "truncated_wav_data"),
        ("AIFF", "truncated_aiff_data"),
        ("FLAC", "flac_sample_count_mismatch"),
        ("OGG", "truncated_ogg_page"),
        ("MP3", "truncated_mp3_frame"),
    ],
)
def test_truncated_recordings(tmp_path: Path, fmt: str, code: str) -> None:
    path = tmp_path / "input.audio"
    rng = np.random.default_rng(42)
    with sf.SoundFile(path, mode="w", format=fmt, samplerate=44100, channels=1) as stream:
        for _ in range(5):
            stream.write(rng.uniform(-0.1, 0.1, 44100))
    clean = analyze(path, device="cpu")
    assert clean.integrity is None
    data = path.read_bytes()[:-10]
    path.write_bytes(data)
    report = analyze_batch([path], device="cpu")
    assert report.integrity_summary.warned_inputs == 1
    assert report.integrity_summary.failed_inputs == 0
    track = report[0].track
    assert track and track.integrity and track.energy.flow
    (issue,) = track.integrity.issues
    assert issue.code == code and issue.severity == "high"
    assert not issue.recovered and issue.skipped_bytes == 0
    if fmt != "FLAC":
        assert issue.missing_bytes == 10
    assert Track.from_json(track.to_json()) == track
    assert path.read_bytes() == data


def _unknown_flac(frames: int) -> bytes:
    data = np.random.default_rng(42).uniform(-0.2, 0.2, frames)
    stream = BytesIO()
    sf.write(stream, data, 44100, format="FLAC")
    raw = stream.getvalue()
    # Zero just the 36-bit total sample count, preserving the bit depth.
    return raw[:21] + bytes([raw[21] & 0xF0]) + bytes(4) + raw[26:]


@pytest.mark.parametrize("frames", [512, 1024, 1025, 2048])
def test_unknown_flac_length_at_block_boundaries(tmp_path: Path, frames: int) -> None:
    path = tmp_path / "short.flac"
    path.write_bytes(_unknown_flac(frames))
    data, _, _, info = decode(path)
    assert len(data) == frames and info.integrity is None


def test_unknown_flac_length_keeps_decodable_audio(tmp_path: Path) -> None:
    unknown = _unknown_flac(44100 * 4)
    full, cut = tmp_path / "unknown.flac", tmp_path / "short.flac"
    full.write_bytes(unknown)
    cut.write_bytes(unknown[:-20])
    report = analyze_batch([full, cut], device="cpu")
    assert report.integrity_summary.failed_inputs == 0
    assert report.integrity_summary.by_code == {"partial_decode": 1}
    complete, recovered = report
    assert complete.track and complete.track.file.duration_s == 4 and not complete.track.integrity
    assert recovered.track and 3.9 < recovered.track.file.duration_s < 4
    assert recovered.track.integrity and recovered.track.integrity.issues[0].severity == "high"


def test_partial_decode_keeps_other_warnings(tmp_path: Path) -> None:
    path = tmp_path / "input.mp3"
    path.write_bytes(FRAME * 50 + b"bad" + FRAME * 50)
    block = np.zeros((1024, 2), dtype=np.float32)
    failure = sf.SoundFileError("incomplete stream")
    with patch.object(sf.SoundFile, "read", side_effect=[failure, block, failure]):
        data, _, _, info = decode(path)
    assert len(data) == 1024 and info.integrity
    gap, tail = info.integrity.issues
    assert gap.code == "invalid_mpeg_header"
    assert tail.code == "partial_decode" and tail.severity == "high"
    with patch.object(sf.SoundFile, "read", side_effect=failure):
        with pytest.raises(sf.SoundFileError):
            decode(path)


def test_multiple_issues_across_batches(tmp_path: Path) -> None:
    path = tmp_path / "both.mp3"
    path.write_bytes(FRAME * 50 + b"bad" + FRAME * 50 + FRAME[:30])
    report = analyze_batch([path, path, tmp_path / "missing"], device="cpu", workers=2)
    totals = report.integrity_summary
    assert totals.total_inputs == 3 and totals.failed_inputs == 1
    assert totals.warned_inputs == 2 and totals.total_issues == 4
    assert totals.by_severity == {"low": 0, "medium": 2, "high": 2}
    assert totals.by_code == {"invalid_mpeg_header": 2, "truncated_mp3_frame": 2}
    assert summarize_integrity(report[1:], previous=summarize_integrity(report[:1])) == totals
    track = report[0].track
    assert track and track.integrity
    gap, tail = track.integrity.issues
    assert gap.recovered and gap.skipped_bytes == 3
    assert tail.byte_offset == 38403 and tail.missing_bytes == 354
    assert tail.time_s == 2.4 and not tail.recovered
    assert Track.from_json(track.to_json()) == track


def test_mp3_end_markers_and_declared_count() -> None:
    short = inspect_mp3(BytesIO(FRAME + FRAME[:4]), 48000)
    assert short and short.issues[0].missing_bytes == 380
    prefix = FRAME * 10
    tag = b"TAG" + bytes(125)
    assert inspect_mp3(BytesIO(prefix + tag), 48000) is None
    for ending in (FRAME[:2], FRAME[:300] + tag):
        integrity = inspect_mp3(BytesIO(prefix + ending), 48000)
        assert integrity and integrity.issues[0].code == "truncated_mp3_frame"
    for ending in (b"\xff\xeb", b"\xff\xeb\xff", b"\xff\xfb\xff", b"\xff\xf3"):
        assert inspect_mp3(BytesIO(prefix + ending), 48000) is None
    info = FRAME[:36] + b"Info" + (1).to_bytes(4, "big") + (10).to_bytes(4, "big") + FRAME[48:]
    assert inspect_mp3(BytesIO(info + prefix), 48000) is None
    missing = inspect_mp3(BytesIO(info + FRAME * 7), 48000)
    assert missing and missing.issues[0].code == "mp3_frame_count_mismatch"
    gap = info + FRAME * 4 + b"bad" + FRAME * 3
    both = inspect_mp3(BytesIO(gap), 48000)
    assert both and [issue.code for issue in both.issues] == [
        "invalid_mpeg_header",
        "mp3_frame_count_mismatch",
    ]
    # Missing headers alone are explained by a gap containing entire damaged frames.
    damaged = info + FRAME * 4 + bytes(3 * len(FRAME)) + FRAME * 3
    recovered = inspect_mp3(BytesIO(damaged), 48000)
    assert recovered and [issue.code for issue in recovered.issues] == ["invalid_mpeg_header"]


def test_ape_trailer_after_truncated_frame() -> None:
    # Empty APEv2 tag with header and footer. Only the footer counts towards its size.
    marker = b"APETAGEX" + (2000).to_bytes(4, "little") + (32).to_bytes(4, "little") + bytes(7)
    tag = marker + b"\xa0" + bytes(8) + marker + b"\x80" + bytes(8)
    for trailer in (tag, tag + b"TAG" + bytes(125)):
        assert inspect_mp3(BytesIO(FRAME * 100 + trailer), 48000) is None
        issue = inspect_mp3(BytesIO(FRAME * 100 + FRAME[:-10] + trailer), 48000)
        assert issue and issue.issues[0].missing_bytes == 10


def test_aiff_alignment_pad_is_not_audio(tmp_path: Path) -> None:
    path = tmp_path / "odd.aiff"
    sf.write(path, np.zeros(44101), 44100, format="AIFF", subtype="PCM_24")
    raw = path.read_bytes()
    path.write_bytes(raw[:-1])
    track = analyze(path, device="cpu")
    assert track.integrity and track.integrity.issues[0].severity == "low"
    path.write_bytes(raw[:-2])
    track = analyze(path, device="cpu")
    assert track.integrity and track.integrity.issues[0].severity == "high"


def test_container_warnings_and_unknown_lengths() -> None:
    # A missing trailer alone gives no evidence that decoded audio was lost.
    riff = b"RIFF" + (100).to_bytes(4, "little") + b"WAVEdata" + bytes(4)
    report = inspect_container(BytesIO(riff), "WAV", 100, 8000)
    assert report and report.issues[0].severity == "low"
    unknown = riff[:4] + b"\xff" * 4 + riff[8:16] + b"\xff" * 4
    assert inspect_container(BytesIO(unknown), "WAV", 100, 8000) is None
    assert inspect_container(BytesIO(b"fLaC" + bytes(22)), "FLAC", 100, 8000) is None
    # A complete page without the final flag differs from an incomplete page.
    page = b"OggS" + bytes(22) + b"\x01\x05hello"
    missing = inspect_container(BytesIO(page), "OGG", 100, 8000)
    assert missing and missing.issues[0].code == "missing_ogg_eos"
    assert missing.issues[0].severity == "low"
    for length in (1, 2, 3, 4, 8, 27, 30):
        partial = inspect_container(BytesIO(page + page[:length]), "OGG", 100, 8000)
        assert partial and partial.issues[0].code == "truncated_ogg_page"
        assert partial.issues[0].severity == "high"
