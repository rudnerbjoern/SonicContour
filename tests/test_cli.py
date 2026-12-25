# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the real Python module and capture argument handling in-process."""

import json
import runpy
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import Track, TrackSummary, analyze
from soniccontour.cli import main


def _cli(*args: str | Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-B", "-m", "soniccontour", *args], capture_output=True, check=False
    )


def test_summary_exports(tmp_path: Path) -> None:
    path = tmp_path / "One song.mp3"
    sf.write(path, bass_break(), SAMPLE_RATE)
    track = analyze(path)
    expected = {
        "bpm": track.bpm.main,
        "key": track.key.name,
        "camelot": track.key.camelot,
        "energy": track.energy.global_level,
        "normalized_energy": track.energy.normalized_level,
        "peak_energy": track.energy.peak_level,
        "duration_s": track.file.duration_s,
        "lufs": track.file.integrated_lufs,
    }
    assert track.summary().model_dump() == expected
    assert json.loads(_cli("--schema", "--summary").stdout) == TrackSummary.model_json_schema()
    output = tmp_path / "summary.json"
    assert _cli(path, "--summary", "-o", output).returncode == 0
    assert json.loads(output.read_bytes()) == expected

    missing = tmp_path / "missing.mp3"
    batch = _cli("--summary", "--batch", missing, path, "--workers", "1")
    assert batch.returncode == 1
    bad, good = json.loads(batch.stdout)["results"]
    assert bad["track"] is None and bad["error"]
    assert good == {"path": str(path), "track": expected, "error": None}


def test_summary_from_saved_track() -> None:
    data = json.loads((Path(__file__).parent / "fixtures" / "demo-v1.json").read_bytes())
    data["bpm"]["main"] = 150
    assert Track.model_validate(data).summary().bpm == 150
    del data["bpm"]["main"]
    summary = Track.model_validate(data).summary()
    assert summary.bpm == data["bpm"]["average"]
    assert summary.normalized_energy is None and summary.peak_energy is None


def test_analysis_imports() -> None:
    """Check optional model loading in a clean Python interpreter."""
    code = """
import sys
import soniccontour as sc
import soniccontour.cli
assert "soniccontour._lighting" not in sys.modules
from soniccontour.lighting import LightingTrack, lighting
assert LightingTrack is sc.LightingTrack
assert lighting is sc.lighting and callable(sc.lighting)
"""
    subprocess.run([sys.executable, "-B", "-c", code], check=True)


def test_cli_and_invalid_input(tmp_path: Path) -> None:
    path = tmp_path / "Prüfung 1.mp3"
    with pytest.raises(ValueError):
        analyze(path)
    for payload in (b"", b"invalid"):
        path.write_bytes(payload)
        with pytest.raises(ValueError):
            analyze(path)
    failed = _cli(path)
    assert failed.returncode != 0
    assert failed.stdout == b""
    assert b"error" in failed.stderr.lower()

    sf.write(path, bass_break(), SAMPLE_RATE)
    track = analyze(path, interval_s=2)
    out = _cli(path, "--interval-s", "2")
    assert out.returncode == 0, out.stderr
    assert Track.from_json(out.stdout.decode("utf-8")) == track
    target = path.with_suffix(".json")
    out = _cli(path, "-o", target, "--interval-s", "2")
    assert out.returncode == 0, out.stderr
    assert out.stdout == b""
    assert Track.from_json(target.read_bytes()) == track
    assert _cli("--schema", "-o", target).returncode != 0
    assert Track.from_json(target.read_bytes()) == track


def test_module_entry_point(
    monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    """Only running the package as __main__ should invoke the CLI."""
    monkeypatch.setattr(sys, "argv", ["soniccontour", "--schema"])
    runpy.run_module("soniccontour")
    assert capsysbinary.readouterr() == (b"", b"")

    runpy.run_module("soniccontour", run_name="__main__")
    result = capsysbinary.readouterr()
    assert result.err == b""
    assert json.loads(result.out) == Track.model_json_schema()


def test_cli_analysis(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    path = tmp_path / "sound.mp3"
    sf.write(path, bass_break(), SAMPLE_RATE)
    target = tmp_path / "out.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "soniccontour",
            str(path),
            "--output",
            str(target),
            "--interval-s",
            "3",
            "--min-change",
            "1.5",
            "--min-beats",
            "3",
            "--persistent-beats",
            "6",
            "--tempo-percent",
            "4",
            "--tempo-seconds",
            "7",
        ],
    )
    main()
    assert capsysbinary.readouterr().out == b""
    assert Track.from_json(target.read_bytes()) == analyze(
        path,
        interval_s=3,
        min_change=1.5,
        min_beats=3,
        persistent_beats=6,
        tempo_percent=4,
        tempo_seconds=7,
    )
    before = target.read_bytes()
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code != 0
    assert target.read_bytes() == before


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["--schema", "sound.mp3"],
        ["--schema", "-o", "invalid.wav"],
        ["--schema", "--lighting", "--summary"],
        ["song.mp3", "--summary", "--hysteresis", "0.2"],
    ],
)
def test_cli_usage_errors(
    args: list[str], monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    monkeypatch.setattr(sys, "argv", ["soniccontour", *args])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code != 0
    result = capsysbinary.readouterr()
    assert result.out == b""
    assert result.err


def test_mixed_format_batch(tmp_path: Path) -> None:
    wav = tmp_path / "actually a WAV.mp3"
    flac = tmp_path / "song.flac"
    invalid = tmp_path / "bad.wav"
    # Quantize once so both lossless containers hold exactly the same samples.
    samples = np.rint(bass_break() * 32767).astype(np.int16)
    sf.write(wav, samples, SAMPLE_RATE, format="WAV", subtype="PCM_16")
    sf.write(flac, samples, SAMPLE_RATE, subtype="PCM_16")
    invalid.write_bytes(b"not audio")
    result = _cli("--batch", wav, invalid, flac, "--workers", "2")
    assert result.returncode == 1
    first, bad, last = json.loads(result.stdout)["results"]
    assert first["track"]["file"]["format"] == "WAV"
    assert bad["error"] and bad["track"] is None
    assert last["track"]["file"]["format"] == "FLAC"
    assert first["track"]["energy"] == last["track"]["energy"]


def test_tempo_options(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    path = tmp_path / "example.mp3"
    sf.write(path, bass_break(), SAMPLE_RATE)
    args = ["soniccontour", str(path)]
    monkeypatch.setattr(sys, "argv", [*args, "--bpm", "173.5", "--lighting"])
    main()
    result = json.loads(capsysbinary.readouterr().out)
    assert result["settings"]["bpm"] == result["bpm"]["average"] == 173.5
    assert result["bpm"]["changes"] == []
    monkeypatch.setattr(sys, "argv", [*args, "--bpm-range", "100", "140"])
    main()
    track = Track.from_json(capsysbinary.readouterr().out)
    assert track.settings.bpm_range == (100, 140)
    assert track.bpm.average == pytest.approx(120, abs=0.3)
    for extra in (
        ["--bpm", "0"],
        ["--bpm", "inf"],
        ["--bpm-range", "160", "100"],
        ["--bpm-range", "65", "251"],
        ["--bpm", "120", "--bpm-range", "90", "130"],
    ):
        monkeypatch.setattr(sys, "argv", [*args, *extra])
        with pytest.raises(SystemExit) as exc:
            main()
        assert exc.value.code != 0
        assert not capsysbinary.readouterr().out
    with pytest.raises(ValueError, match="either"):
        analyze(path, bpm=120, bpm_range=(100, 140))
