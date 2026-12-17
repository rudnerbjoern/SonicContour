# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the real Python module and capture argument handling in-process."""

import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import Track, analyze
from soniccontour.cli import main


def _cli(*args: str | Path) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, "-B", "-m", "soniccontour", *args], capture_output=True, check=False
    )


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


def test_cli_schema_and_analysis(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsysbinary: pytest.CaptureFixture[bytes],
) -> None:
    monkeypatch.setattr(sys, "argv", ["soniccontour", "--schema"])
    main()
    assert json.loads(capsysbinary.readouterr().out) == Track.model_json_schema()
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


@pytest.mark.parametrize("args", [[], ["--schema", "sound.mp3"], ["--schema", "-o", "invalid.wav"]])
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


def test_reject_disguised_wav(tmp_path: Path) -> None:
    path = tmp_path / "invalid.mp3"
    sf.write(path, np.zeros(SAMPLE_RATE), SAMPLE_RATE, format="WAV")
    with pytest.raises(ValueError):
        analyze(path)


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
