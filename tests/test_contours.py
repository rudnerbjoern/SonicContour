# SPDX-License-Identifier: GPL-3.0-only
"""Independent source-time envelopes and tempo schedules."""

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf
from numpy.typing import NDArray

from soniccontour import LightingTrack, Settings, TempoPoint, TempoRamp, Track, analyze, lighting
from soniccontour.audio import FPS, RATE
from soniccontour.contours import energy_trends, tempo_contour
from soniccontour.models import Tempo, TempoSection
from soniccontour.tempo import tempo


def _attacks(start: float, end: float, subdivisions: int = 1) -> NDArray[np.float64]:
    """Integrate a nonlinear tempo schedule with two fixed end plateaus."""
    times = np.arange(108 * FPS) / FPS
    rates = start + (end - start) * np.clip((times - 18) / 60, 0, 1) ** 1.5
    return np.diff(np.floor(np.cumsum(rates * subdivisions / (60 * FPS))), prepend=0)


@pytest.mark.parametrize("start,end", [(90, 150), (150, 90)])
def test_nonlinear_ramp_and_playback(demo_track: Track, start: int, end: int) -> None:
    attacks = _attacks(start, end)
    settings = Settings()
    raw, _, _ = tempo(attacks, 108, settings)
    result = tempo_contour(attacks, raw, 108, settings)
    (ramp,) = result.ramps
    assert ramp.direction == ("up" if end > start else "down")
    assert ramp.start_s == pytest.approx(18, abs=4)
    assert ramp.end_s == pytest.approx(78, abs=3)
    assert result.main == pytest.approx(end, abs=1)
    assert result.average == pytest.approx(
        (18 * start + 60 * (start + 0.4 * (end - start)) + 30 * end) / 108, abs=1
    )
    assert len(result.changes) == 2
    track = demo_track.model_copy(
        update={"bpm": result, "file": demo_track.file.model_copy(update={"duration_s": 108})}
    )
    lights = lighting(track)
    for playback in (
        Track.from_json(track.to_json()),
        LightingTrack.model_validate_json(lights.model_dump_json()),
    ):
        for t in (108, 48.5, 0, 68, 21, 48.5):
            expected = start + (end - start) * np.clip((t - 18) / 60, 0, 1) ** 1.5
            assert playback.at(t).bpm == pytest.approx(expected, abs=1.5)
        for point in (ramp.points[0], ramp.points[-1]):
            assert playback.at(point.time).bpm == point.bpm


def test_stable_and_stepped_tempos_do_not_become_ramps() -> None:
    a, b = _attacks(120, 120), _attacks(150, 150)
    settings = Settings()
    for data in (a, np.r_[a, b], np.zeros_like(a)):
        duration = len(data) / FPS
        raw, _, _ = tempo(data, duration, settings)
        result = tempo_contour(data, raw, duration, settings)
        assert not result.ramps
        assert result.changes == raw.changes
        if len(data) > len(a):
            assert [x.kind for x in result.changes] == ["stable", "step"]
    fixed = Settings(bpm=120)
    data = _attacks(90, 150)
    raw, _, _ = tempo(data, 108, fixed)
    assert not tempo_contour(data, raw, 108, fixed).ramps
    assert not tempo_contour(data, raw, 108, Settings(tempo_percent=90)).ramps


@pytest.mark.parametrize("descending", [False, True])
def test_centered_slope_does_not_extend_ramp_over_plateaus(descending: bool) -> None:
    # One observation per second, centered from 3 to 57 seconds inclusive.
    seconds = np.arange(3.0, 58.0)
    rates = 90 + 3 * np.clip(seconds - 20, 0, 20)
    if descending:
        rates = rates[::-1]
    steady = Tempo(average=120, quality=1, changes=())
    with patch("soniccontour.contours._follow", return_value=(rates, np.ones_like(rates))):
        contour = tempo_contour(np.zeros(60 * FPS), steady, 60, Settings())
    (ramp,) = contour.ramps
    assert (ramp.start_s, ramp.end_s) == (20, 40)
    assert contour.at(18) == rates[0]
    assert contour.at(42) == rates[-1]
    assert contour.average == 120


def test_trimming_keeps_minimum_rhythmic_support() -> None:
    seconds = np.arange(3.0, 58.0)
    rates = 90 + 3 * np.clip(seconds - 20, 0, 17)
    support = np.ones_like(rates)
    support[(seconds >= 26) & (seconds < 30)] = 0
    steady = Tempo(average=120, quality=1, changes=())
    with patch("soniccontour.contours._follow", return_value=(rates, support)):
        contour = tempo_contour(np.zeros(60 * FPS), steady, 60, Settings())
    (ramp,) = contour.ramps
    # The full interval has 16/20 supported observations, trimming gives 14/18.
    assert (ramp.start_s, ramp.end_s) == (19, 38)


def test_ramp_and_later_step() -> None:
    raw = Tempo(
        average=120,
        quality=1,
        changes=(
            TempoSection(start_s=0, end_s=108, bpm=140),
            TempoSection(start_s=108, end_s=138, bpm=100, kind="step"),
        ),
    )
    rhythm = np.r_[_attacks(100, 140), _attacks(100, 100)[: 30 * FPS]]
    result = tempo_contour(rhythm, raw, 138, Settings())
    assert len(result.ramps) == 1
    assert result.at(95) == pytest.approx(140, abs=1)
    assert result.at(115) == 100
    assert result.changes[-1].kind == "step"


def test_invalid_tempo_points() -> None:
    a, b = TempoPoint(time=0, bpm=90), TempoPoint(time=10, bpm=110)
    for points in [(a, a, b), (b, a)]:
        with pytest.raises(ValueError):
            TempoRamp(start_s=0, end_s=10, direction="up", points=points)


def test_distributed_energy_changes() -> None:
    steady = np.full(40 * FPS, 4.0)
    assert not energy_trends(np.r_[steady, steady * 2])
    assert not energy_trends(np.linspace(4, 4.8, 60 * FPS))
    assert not energy_trends(np.r_[steady, np.linspace(4, 8, 7 * FPS), steady * 2])
    assert not energy_trends(np.tile([2.0, 8.0], 60 * FPS))
    levels = np.r_[
        steady, np.linspace(4, 8, 45 * FPS), steady * 2, np.linspace(8, 4, 30 * FPS), steady
    ]
    rise, fall = energy_trends(levels)
    for trend, left, right, direction in [(rise, 40, 85, "up"), (fall, 125, 155, "down")]:
        assert trend.direction == direction
        assert trend.start_s == pytest.approx(left, abs=2)
        assert trend.end_s == pytest.approx(right, abs=2)
        assert trend.duration_s == trend.end_s - trend.start_s
        assert trend.delta == pytest.approx(trend.after - trend.before)


def test_trends_survive_export_and_coarse_overviews(tmp_path: Path) -> None:
    source = tmp_path / "swell.mp3"
    t = np.arange(RATE * 72) / RATE
    tone = np.sin(2 * np.pi * 90 * t) + 0.1 * np.sin(2 * np.pi * 1000 * t)
    gain = 10 ** (-1.6 + 1.25 * np.clip((t - 12) / 42, 0, 1))
    sf.write(source, gain * tone, RATE)
    track = analyze(source, bpm=120)
    coarse = analyze(source, bpm=120, interval_s=6)
    assert track.energy.trends == coarse.energy.trends
    source.unlink()
    controls = lighting(track)
    for saved in (
        Track.from_json(track.to_json()),
        LightingTrack.model_validate_json(controls.model_dump_json()),
    ):
        (trend,) = saved.energy.trends
        assert trend.direction == "up"
        assert saved.trend_at(trend.start_s) == trend
        assert saved.trend_at(trend.end_s) is None
        assert saved.trend_at(0) is None
        assert saved.trend_at(35) == trend
        with pytest.raises(ValueError):
            saved.trend_at(-1)
    assert isinstance(controls.energy.trends[0].before, int)
