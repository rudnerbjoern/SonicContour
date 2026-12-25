# SPDX-License-Identifier: GPL-3.0-only
"""Check that batch backends preserve the same file, cache and CLI contracts."""

import json
import os
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
import soundfile as sf

from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import BatchReport, Settings, analyze, analyze_batch, audio
from soniccontour.cli import main


@pytest.fixture
def recordings(tmp_path: Path) -> list[Path]:
    """Encode two excerpts of a generated signal with different durations and formats."""
    first = tmp_path / "Mélodie ♫.mp3"
    second = tmp_path / "short.wav"
    samples = bass_break()
    sf.write(first, samples, SAMPLE_RATE)
    sf.write(second, samples[:SAMPLE_RATE], SAMPLE_RATE)
    return [first, tmp_path / "missing.mp3", second, first]


def test_batch_backends(
    recordings: list[Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "3")
    settings = Settings(bpm=130, interval_s=0.25)
    expected = analyze_batch(recordings, workers=1, settings=settings)
    assert expected[1].error and expected[1].track is None
    assert analyze_batch(iter(recordings), settings=settings) == expected
    cache = tmp_path / "results"
    results = analyze_batch(
        iter(recordings), backend="process", workers=2, settings=settings, cache_dir=cache
    )
    assert os.environ["OPENBLAS_NUM_THREADS"] == "3"
    assert [row.path for row in results] == recordings
    assert results == expected
    for row, reference in zip(results, expected, strict=True):
        if reference.track is not None:
            assert row.track is not None
            assert row.track.to_json() == reference.track.to_json()

    # Each distinct valid input should be readable by the threaded backend from cache.
    assert len(list(cache.glob("*.cache"))) == 2
    valid = [recordings[0], recordings[2]]
    with patch.object(audio, "decode", side_effect=AssertionError):
        hits = analyze_batch(valid, backend="thread", workers=2, settings=settings, cache_dir=cache)
    assert hits.results == (expected[0], expected[2])


def test_process_cli(recordings: list[Path]) -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "soniccontour",
            "--batch",
            *recordings,
            "--backend",
            "process",
            "--workers",
            "2",
            "--summary",
            "--bpm",
            "131",
        ],
        capture_output=True,
        check=False,
        timeout=60,
    )
    assert completed.returncode == 1, completed.stderr
    report = json.loads(completed.stdout)
    rows = report["results"]
    assert report["integrity_summary"]["total_inputs"] == 4
    assert report["integrity_summary"]["failed_inputs"] == 1
    assert [row["path"] for row in rows] == list(map(str, recordings))
    assert rows[1]["error"] and rows[1]["track"] is None
    assert rows[0] == rows[-1]
    assert rows[0]["track"] == analyze(recordings[0], bpm=131).summary().model_dump(mode="json")


@pytest.mark.parametrize("backend", ["process", "thread", "auto"])
def test_backend_forwarded(backend: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["soniccontour", "--batch", "x", "--backend", backend])
    with patch("soniccontour.cli.analyze_batch", return_value=BatchReport(())) as run:
        main()
    assert run.call_args.kwargs["backend"] == backend


@pytest.mark.parametrize(
    "args", [["--schema", "--backend", "auto"], ["--batch", "x", "--backend", "invalid"]]
)
def test_backend_cli_validation(args: list[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["soniccontour", *args])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code == 2
