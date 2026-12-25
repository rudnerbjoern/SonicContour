# SPDX-License-Identifier: GPL-3.0-only
"""Regression checks for reuse, concurrency and per-file failures."""

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from examples import listen
from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import (
    LightingTrack,
    Settings,
    Track,
    analyze,
    analyze_batch,
    audio,
    batch,
    cache,
    lighting,
    prepare,
)
from soniccontour.cli import main


@pytest.fixture
def recording(tmp_path: Path) -> Path:
    path = tmp_path / "demo.mp3"
    sf.write(path, bass_break(), SAMPLE_RATE)
    return path


def test_prepared_track_is_a_snapshot(recording: Path) -> None:
    initial = Settings(min_change=0.8)
    options = [
        initial,
        Settings(min_beats=3, persistent_beats=6, min_change=1.5, interval_s=0.2),
        Settings(bpm=174),
        Settings(bpm_range=(110, 150), tempo_percent=4, tempo_seconds=7),
        initial,
    ]
    baseline = [analyze(recording, **s.model_dump()) for s in options]
    prepared = prepare(recording, initial)
    recording.unlink()
    assert prepared.analyze() == baseline[0]
    for settings, expected in zip(options, baseline, strict=True):
        actual = prepared.analyze(settings)
        assert actual.to_json() == expected.to_json()
        assert lighting(actual) == lighting(expected)


def test_listening_reuses_decoding_and_peaks(recording: Path) -> None:
    session = listen._Session()
    with (
        patch.object(audio, "decode", wraps=audio.decode) as decode,
        patch.object(listen, "_waveform", wraps=listen._waveform) as waveform,
    ):
        first = session.review(recording, Settings(), 0.2)
        adjusted = session.review(recording, Settings(min_change=1.5), 0.3)
        assert not first["reused"] and adjusted["reused"]
        assert first["waveform"] == adjusted["waveform"]
        assert LightingTrack.model_validate(adjusted["lighting"]).hysteresis == 0.3
        assert Track.model_validate(adjusted["track"]).settings.min_change == 1.5
        assert decode.call_count == waveform.call_count == 1
        sf.write(recording, np.zeros(SAMPLE_RATE), SAMPLE_RATE)
        other = session.review(recording, Settings(), 0.2)
        assert other["digest"] != first["digest"]
        assert decode.call_count == waveform.call_count == 2


def test_stereo_display_uses_both_channels_without_mutating() -> None:
    samples = np.array([[-0.3, 0.2], [0.2, -0.9], [0, 0]], dtype=np.float32)
    samples.flags.writeable = False
    assert listen._waveform(samples) == [0.3, 0.9, 0.0]


def test_cache_key_and_corruption(recording: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    directory = recording.parent / "cache"
    original = recording.read_bytes()
    expected = analyze(recording)
    assert list(recording.parent.iterdir()) == [recording]
    with patch.object(audio, "decode", wraps=audio.decode) as decode:
        assert analyze(recording, cache_dir=directory) == expected
        assert analyze_batch([recording], cache_dir=directory)[0].track == expected
        assert decode.call_count == 1
        (entry,) = directory.iterdir()
        entry.write_bytes(b"partial")
        assert analyze(recording, cache_dir=directory).to_json() == expected.to_json()
        assert decode.call_count == 2
        assert analyze(recording, cache_dir=directory, min_change=1.7).settings.min_change == 1.7
        monkeypatch.setattr(cache, "_ANALYSIS_REVISION", "future")
        assert analyze(recording, cache_dir=directory) == expected
        assert decode.call_count == 4
        alias = recording.with_name("copy.mp3")
        alias.write_bytes(original)
        assert analyze(alias, cache_dir=directory).file.name == alias.name
        assert recording.read_bytes() == original
        # A same-size edit with its old mtime must miss the cache.
        stamp = recording.stat()
        recording.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
        os.utime(recording, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        analyze(recording, cache_dir=directory)
        assert decode.call_count == 6


def test_cache_write_failure_and_racing_inputs(recording: Path) -> None:
    expected = analyze(recording)
    directory = recording.parent / "cache"
    with patch("soniccontour.cache.os.replace", side_effect=PermissionError):
        assert analyze(recording, cache_dir=directory) == expected
    assert not list(directory.iterdir())
    entry = cache.CacheEntry.locate(recording, directory, Settings())
    assert entry is not None
    recording.write_bytes(b"changed")
    entry.save(expected)
    assert not list(directory.iterdir())
    with pytest.raises(ValueError):
        analyze(recording.with_name("absent.mp3"), cache_dir=directory)


def test_batch_worker_limits_and_errors(recording: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    inputs = [recording, recording.with_name("missing.mp3"), recording]
    sequential = analyze_batch(inputs, workers=1)
    assert [r.path for r in sequential] == inputs
    assert sequential[0].track == sequential[2].track == analyze(recording)
    assert sequential[1].error and sequential[1].track is None
    empty = analyze_batch([])
    assert not empty.results and empty.integrity_summary.total_inputs == 0
    with pytest.raises(ValueError, match="workers"):
        analyze_batch(inputs, workers=0)
    monkeypatch.setattr(
        os, "process_cpu_count" if sys.version_info >= (3, 13) else "cpu_count", lambda: 4
    )
    # Reserve 512 MiB for the host and 512 MiB per concurrent file.
    for available, expected in [(0, 1), (1536 * 1024**2 - 1, 1), (1536 * 1024**2, 2)]:
        with patch.object(batch, "_available_bytes", return_value=available):
            assert batch._plan(inputs, 4, "auto", None).limit == expected
    monkeypatch.setattr(batch, "_available_bytes", lambda: 8 * 1024**3)
    assert batch._plan(inputs, None, "auto", None).limit == 2
    assert batch._plan(inputs, 4, "auto", None).limit == 3
    with patch("soniccontour.analyzer.ThreadPoolExecutor", side_effect=AssertionError):
        assert analyze_batch(inputs) == sequential


@pytest.mark.parametrize("lights", [False, True])
def test_cli_batch(
    recording: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
    lights: bool,
) -> None:
    args = [
        "soniccontour",
        "--batch",
        str(recording),
        "missing.mp3",
        "--workers",
        "1",
        "--cache-dir",
        str(recording.parent / "cache"),
        "--bpm",
        "130",
    ]
    if lights:
        args.append("--lighting")
    monkeypatch.setattr(sys, "argv", args)
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 1
    report = json.loads(capsysbinary.readouterr().out)
    first, failure = report["results"]
    assert report["integrity_summary"]["failed_inputs"] == 1
    expected = analyze(recording, bpm=130)
    assert first["path"] == str(recording)
    assert first["error"] is None
    if lights:
        assert first["track"] == lighting(expected).model_dump(mode="json")
    else:
        assert Track.model_validate(first["track"]) == expected
    assert failure["error"] and failure["track"] is None
    for extra in (
        ["--workers", "1"],
        ["--batch", str(recording), "--workers", "0"],
        ["--schema", "--cache-dir", "cache"],
    ):
        monkeypatch.setattr(sys, "argv", ["soniccontour", *extra])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code == 2
