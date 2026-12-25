# SPDX-License-Identifier: GPL-3.0-only
"""Compatibility, metadata isolation and audio measurements."""

import hashlib
import json
from importlib.resources import files
from pathlib import Path

import jsonschema
import numpy as np
import pytest
import soundfile as sf
from mutagen.id3 import ID3, TBPM, TIT2, TKEY, TPE1, TXXX, ID3NoHeaderError

from examples.generate_demo import bass_break, write_demo
from soniccontour import Settings, Track, analyze
from soniccontour.audio import RATE, read_audio


def test_levels_and_unknown_values(tmp_path: Path) -> None:
    path = tmp_path / "levels.mp3"
    sf.write(path, np.zeros(RATE * 4), RATE)
    silence = analyze(path)
    assert silence.energy.window_mode == "seconds"
    assert silence.bpm.average is None
    assert silence.key.name is None
    assert silence.energy.normalized_level == silence.energy.global_level == 1
    assert silence.file.integrated_lufs is None
    assert silence.file.rms_dbfs is None
    assert not silence.energy.changes

    sf.write(path, 0.1 * np.sin(2 * np.pi * 1000 * np.arange(4 * RATE) / RATE), RATE)
    info = analyze(path).file
    assert (info.duration_s, info.sample_rate_hz, info.channels) == (4, RATE, 1)
    assert info.bitrate_kbps is not None and info.bitrate_kbps > 0
    assert info.rms_dbfs == pytest.approx(-23, abs=1)
    assert info.peak_dbfs == pytest.approx(-20, abs=1)
    assert info.integrated_lufs == pytest.approx(-23, abs=1)

    sf.write(path, np.zeros(RATE // 10), RATE)
    short = analyze(path)
    assert short.file.integrated_lufs is None
    assert short.energy.normalized_level == short.energy.global_level


def test_stereo_phase_cancellation(tmp_path: Path) -> None:
    """An inverted right channel must not erase the music in the reduced signal."""
    path = tmp_path / "stereo.mp3"
    t = np.arange(2 * 44100) / 44100
    left = 0.3 * np.sin(2 * np.pi * 440 * t)
    sf.write(path, np.column_stack((left, -left)), 44100)
    info, mono = read_audio(path)
    assert info.channels == 2
    assert info.sample_rate_hz == 44100
    assert len(mono) == 2 * RATE
    assert np.max(np.abs(mono)) > 0.1


def test_tags_and_schema(tmp_path: Path) -> None:
    path = tmp_path / "tags.mp3"
    sf.write(path, bass_break(), RATE)
    first = analyze(path)
    assert first.file.artist is None and first.file.title is None
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    for tag in [
        TKEY(text=["5B"]),
        TBPM(text=["195"]),
        TXXX(desc="EnergyLevel", text=["10"]),
        TIT2(text=["Test"]),
        TPE1(text=["Künstler"]),
    ]:
        tags.add(tag)
    tags.save(path)
    original = hashlib.sha256(path.read_bytes()).digest()
    track = analyze(path)
    assert original == hashlib.sha256(path.read_bytes()).digest()
    assert track.file.artist == "Künstler"
    assert (track.bpm, track.key, track.energy) == (first.bpm, first.key, first.energy)
    payload = track.to_json()
    assert "cue" not in payload.lower()
    package = files("soniccontour")
    assert package.joinpath("py.typed").is_file()
    schema = json.loads(package.joinpath("track.schema.json").read_bytes())
    assert schema == Track.model_json_schema()
    jsonschema.validate(json.loads(payload), schema)
    path.unlink()
    loaded = Track.from_json(payload)
    assert track == loaded
    assert loaded.at(9) == track.at(9)
    assert loaded.upcoming_changes(7, 5) == track.energy.changes


def test_schema_v1_round_trip(demo_json: bytes, demo_track: Track) -> None:
    """Check that schema 1.0 round-trips exactly and supports playback queries."""
    expected = json.loads(demo_json)
    jsonschema.validate(expected, Track.model_json_schema())
    assert demo_track.schema_version == "1.0"
    assert demo_track.file.format is demo_track.file.codec is demo_track.file.bit_depth is None
    assert demo_track.energy.normalized_level is None
    assert json.loads(demo_track.to_json()) == expected
    assert demo_track.at(9).level == 1.405
    assert demo_track.at(9).activity == 41.14
    assert [c.start_s for c in demo_track.upcoming_changes(5, 8)] == [8.16, 10.17]
    assert [c.delta for c in demo_track.energy.changes] == [-3.47, 3.482]


def test_demo_generation(tmp_path: Path, demo_track: Track) -> None:
    path = tmp_path / "demo.mp3"
    write_demo(path)
    with pytest.raises(FileExistsError):
        write_demo(path)
    track = analyze(path)
    assert track.file.artist == demo_track.file.artist
    assert track.file.title == demo_track.file.title
    assert track.bpm.average == demo_track.bpm.average
    assert track.settings.tempo_seconds is track.settings.tempo_percent is None
    assert (
        track.settings.model_copy(update={"tempo_seconds": 8.0, "tempo_percent": 5.0})
        == demo_track.settings
    )
    assert [event.direction for event in track.energy.changes] == ["down", "up"]
    # Allow 0.25 s for step timing across platform codecs.
    for event, reference in zip(track.energy.changes, demo_track.energy.changes, strict=True):
        assert event.time == pytest.approx(reference.time, abs=0.25)
        assert event.persistent == reference.persistent


@pytest.mark.parametrize(
    "field,value",
    [
        ("interval_s", 0.009),
        ("min_change", 0),
        ("min_change", 9.1),
        ("min_beats", -1),
        ("tempo_percent", float("inf")),
        ("tempo_seconds", float("nan")),
        ("unknown", 1),
    ],
)
def test_bad_settings(field: str, value: float) -> None:
    with pytest.raises(ValueError):
        Settings.model_validate({field: value})


def test_invalid_result_data(demo_json: bytes) -> None:
    for field in ("unknown", "schema_version"):
        raw = json.loads(demo_json)
        raw[field] = "unsupported"
        with pytest.raises(ValueError):
            Track.from_json(json.dumps(raw))
    raw = json.loads(demo_json)
    raw["energy"]["flow"][0]["level"] = 10.1
    with pytest.raises(ValueError):
        Track.from_json(json.dumps(raw))
