# SPDX-License-Identifier: GPL-3.0-only
"""Sustained passage energy and legacy analysis compatibility."""

import json
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from soniccontour import Settings, Track, lighting, prepare
from soniccontour.audio import FPS, RATE
from soniccontour.energy import _peak_passage


def test_peak_is_a_sustained_mean_with_the_earliest_tie() -> None:
    levels = np.full(50 * FPS, 2.0)
    levels[:FPS] = 10
    levels[1723:3223] = 8.3
    levels[3401:4901] = 8.3
    assert _peak_passage(levels, 50) == (8.3, 17.23, 32.23)
    levels[1723:3223] = 2
    levels[3401:4901] = 2
    assert _peak_passage(levels, 50) == (2.533, 0, 15)


def test_peak_ignores_the_exclusive_end_and_handles_short_audio() -> None:
    levels = np.ones(16 * FPS + 1)
    levels[FPS:] = 7
    levels[-1] = 10
    assert _peak_passage(levels, 16) == (7, 1, 16)
    assert _peak_passage(levels, 15) == (6.6, 0, 15)
    assert _peak_passage(levels, 1) == (1, 0, 1)
    assert _peak_passage(levels, 0.003) == (1, 0, 0.003)
    assert _peak_passage(levels, 1.005) == (1.059, 0, 1.005)


def test_peak_is_independent_of_overview_and_transition_settings(tmp_path: Path) -> None:
    path = tmp_path / "passage.mp3"
    t = np.arange(46 * RATE) / RATE
    envelope = np.where((t >= 7.35) & (t < 23.35), 0.65, 0.06)
    sf.write(path, envelope * np.sin(2 * np.pi * 78 * t), RATE)
    prepared = prepare(path, Settings(bpm=120))
    track = prepared.analyze()
    sparse = prepared.analyze(Settings(bpm=120, interval_s=5, min_change=7))
    e = track.energy
    assert e.peak_level is not None and e.peak_start_s is not None
    assert e.peak_end_s is not None
    assert 7 <= e.peak_start_s <= 9
    assert e.peak_end_s - e.peak_start_s == pytest.approx(15)
    assert e.global_level < e.peak_level <= e.maximum
    assert e.peak_level == sparse.energy.peak_level
    assert e.peak_start_s == sparse.energy.peak_start_s
    assert e.peak_end_s == sparse.energy.peak_end_s
    assert Track.from_json(track.to_json()) == track
    assert "peak_level" not in lighting(track).energy.model_dump()


def test_old_tracks_omit_peak_and_invalid_passages_are_rejected(demo_json: bytes) -> None:
    legacy = Track.from_json(demo_json)
    assert legacy.energy.peak_level is None
    assert "peak_level" not in json.loads(legacy.to_json())["energy"]
    raw = json.loads(demo_json)
    raw["energy"]["peak_level"] = 6.5
    with pytest.raises(ValueError, match="both time boundaries"):
        Track.model_validate(raw)
    for start, end in [(2, 1), (2, 2), (0, legacy.file.duration_s + 1)]:
        raw["energy"].update(peak_start_s=start, peak_end_s=end)
        with pytest.raises(ValueError, match="within the recording"):
            Track.model_validate(raw)
