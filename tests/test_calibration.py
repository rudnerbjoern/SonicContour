# SPDX-License-Identifier: GPL-3.0-only
"""Energy calibration, musical context and lighting on independent synthetic signals."""

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from soniccontour import LightingTrack, Settings, Track, analyze, lighting
from soniccontour.audio import FPS, RATE
from soniccontour.energy import energy


def test_calibration_after_detection(demo_track: Track) -> None:
    """Supply exact levels before calibration so the codec cannot shift a boundary."""
    levels = np.repeat([1.0, 6.0, 6.75, 8.0, 9.5, 8.0, 1.0], 5 * FPS)
    frames = len(levels)
    duration = frames / FPS
    inputs = (
        np.zeros((frames, 7), dtype=np.float32),
        np.zeros(frames),
        np.zeros((frames // 20, 12)),
        np.full(frames, 0.5),
    )
    features = (levels, levels, levels, np.full(frames, 42.0))
    with patch("soniccontour.energy._features", return_value=features):
        settings = Settings()
        result = energy(*inputs, "beats", duration, settings)

    expected = [1, 6, 7.275, 9.4, 10, 9.4, 1]
    # The uncalibrated 5th and 95th percentiles are 1 and 9.5.
    percentages = [0, 58.82, 67.65, 82.35, 100, 82.35, 0]
    assert result.global_level == 9.4
    assert (result.minimum, result.maximum) == (1, 10)
    assert [point.level for point in result.flow[2::5]] == expected
    assert [point.relative for point in result.flow[2::5]] == percentages
    # The original 0.75 rise stays below the detection threshold even though
    # it spans 1.275 levels on the calibrated scale.
    assert [event.start_s for event in result.changes] == [5, 15, 20, 25, 30]
    for event, index in zip(result.changes, (1, 3, 4, 5, 6), strict=True):
        assert (event.before, event.after) == (expected[index - 1], expected[index])
        assert (event.relative_before, event.relative_after) == (
            percentages[index - 1],
            percentages[index],
        )

    track = demo_track.model_copy(
        update={
            "settings": settings,
            "file": demo_track.file.model_copy(update={"duration_s": duration}),
            "energy": result,
        }
    )
    states = [track.at(t) for t in range(2, 35, 5)]
    assert [state.level for state in states] == expected
    assert [state.relative for state in states] == percentages
    lights = lighting(track)
    assert lights.energy.maximum == lights.at(22).level == 10
    assert lights.energy.global_level == 9


def test_calibrated_audio_and_playback(tmp_path: Path) -> None:
    """Encode a sharp rise followed by a six-second fade at constant tempo."""
    path = tmp_path / "swell.mp3"
    t = np.arange(28 * RATE) / RATE
    music = (
        0.74 * np.sin(2 * np.pi * 74 * t)
        + 0.05 * np.sin(2 * np.pi * 440 * t)
        + 0.16 * np.exp(-30 * (t % 0.5)) * np.sin(2 * np.pi * 1500 * t)
    )
    gain = np.where(t < 8.17, 0.1, 10 ** (-np.clip((t - 16) / 6, 0, 1)))
    sf.write(path, music * gain, RATE)
    track = analyze(path)
    path.unlink()
    saved = Track.from_json(track.to_json())
    assert saved == track

    step, ramp = saved.energy.changes
    assert (step.kind, step.direction) == ("step", "up")
    assert step.start_s == pytest.approx(8.17, abs=0.25)
    assert step.rate_per_s is None
    assert (ramp.kind, ramp.direction) == ("ramp", "down")
    assert ramp.start_s == pytest.approx(16, abs=1)
    assert ramp.end_s == pytest.approx(22, abs=1)
    assert ramp.rate_per_s == pytest.approx(ramp.delta / ramp.duration_s, abs=0.0005)
    assert saved.at(step.time).level == step.after
    assert saved.at(step.time).relative == step.relative_after
    assert saved.at(ramp.time).level == pytest.approx((ramp.before + ramp.after) / 2, abs=0.001)

    for event in (step, ramp):
        assert event.delta == pytest.approx(event.after - event.before, abs=1e-8)

    lights = _check_lighting(saved)
    for position in (18.35, 0, 11, 8.15, step.start_s, 17.12, 28):
        state = saved.at(position)
        assert state == track.at(position)
        control = lights.at(position)
        assert (control.bpm, control.key, control.camelot) == (state.bpm, state.key, state.camelot)


def _check_lighting(track: Track) -> LightingTrack:
    lights = lighting(track)
    payload = lights.model_dump_json()
    assert LightingTrack.model_validate_json(payload) == lights
    assert lights.bpm == track.bpm and lights.key == track.key
    for level in (lights.energy.global_level, lights.energy.minimum, lights.energy.maximum):
        assert isinstance(level, int) and 1 <= level <= 10
    for point in lights.energy.flow:
        assert isinstance(point.level, int) and 1 <= point.level <= 10
        assert isinstance(point.relative, int) and 0 <= point.relative <= 100
        assert isinstance(point.activity, int) and 0 <= point.activity <= 100
    for event, original in zip(lights.energy.changes, track.energy.changes, strict=True):
        assert (event.start_s, event.end_s, event.kind, event.persistent) == (
            original.start_s,
            original.end_s,
            original.kind,
            original.persistent,
        )
        assert isinstance(event.before, int) and 1 <= event.before <= 10
        assert isinstance(event.after, int) and 1 <= event.after <= 10
        assert isinstance(event.delta, int) and event.delta == event.after - event.before

    return lights


def test_double_time_keeps_the_contour_and_respects_beat_durations(tmp_path: Path) -> None:
    # Change the sustained level for three seconds (5 or 10 reported beats).
    path = tmp_path / "accents.mp3"
    t = np.arange(24 * RATE) / RATE
    bass = np.sin(2 * np.pi * 70 * t)
    ticks = np.sin(2 * np.pi * 2200 * t) * np.exp(-50 * (t % 0.3))
    gain = np.where((t >= 9) & (t < 12), 0.55, 0.055)
    sf.write(path, gain * (bass + 0.4 * ticks), RATE)
    slow = analyze(path, bpm=100)
    fast = analyze(path, bpm=200)
    assert slow.at(10).bpm == 100
    assert fast.at(10).bpm == 200
    assert slow.energy.window_beats == 1
    assert fast.energy.window_beats == 2
    assert slow.energy.flow == fast.energy.flow
    assert slow.energy.global_level == fast.energy.global_level
    assert lighting(slow).energy.flow == lighting(fast).energy.flow
    for track in (slow, fast):
        rise, fall = track.energy.changes
        assert rise.time == pytest.approx(9, abs=0.25)
        assert fall.time == pytest.approx(12, abs=0.25)
        assert rise.persistent == (track.bpm.average == 200)
        assert Track.from_json(track.to_json()) == track


def test_double_time_preserves_half_second_fallback() -> None:
    frames = 18 * FPS
    power = np.zeros((frames, 7), dtype=np.float32)
    power[::30, 0] = 0.4
    args = (power, np.zeros(frames), np.zeros((90, 12)))
    slow = np.full(frames, 0.6)
    fast = np.full(frames, 0.3)
    slow[600:1200] = fast[600:1200] = 0.5
    normal = energy(*args, slow, "mixed", 18, Settings())
    double = energy(*args, fast, "mixed", 18, Settings(), window_beats=2)
    assert normal.flow == double.flow
