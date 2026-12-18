# SPDX-License-Identifier: GPL-3.0-only
"""Controlled window arithmetic and MP3 regressions for opt-in energy trials."""

from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf
from numpy.typing import NDArray

from soniccontour import Settings, Track, lighting, prepare
from soniccontour._experiment import FRACTIONS, Variant, _adjust, score
from soniccontour.audio import RATE
from soniccontour.energy import WindowTerms, _calibrate


def _window() -> WindowTerms:
    """Three calibrated windows with ordinary, near-ceiling and saturated attacks."""
    zero = np.zeros(3)
    return WindowTerms(
        np.full(3, -9.0),
        np.full(3, 0.1),
        np.full(3, -0.02),
        zero,
        zero,
        zero,
        np.array([0.3, 0.65, 1.0]),
        np.array([0.1, 0.3, 0.5]),
    )


@pytest.mark.parametrize("direction", [-1, 1])
def test_constant_lufs_change(direction: int) -> None:
    variant = Variant(target_lufs=-14, fraction=0.30)
    for missing in (None, float("inf"), float("nan")):
        assert variant.gain_db(missing) == 0
    gain = variant.gain_db(-14 - direction * 5)
    assert gain == direction * 1.5
    terms = _window()
    before = float(terms.score()[0][0])
    after = float(_adjust(terms, variant, gain).score()[0][0])
    assert after - before == pytest.approx(direction * 0.30375)
    assert _calibrate(after) - _calibrate(before) == pytest.approx(direction * 0.516375)
    quiet = replace(terms, loud_db=np.full(3, -100.0))
    assert np.all(_adjust(quiet, variant, 120).score()[0] == 1)


def test_separate_rhythm_and_bass_weights() -> None:
    original = _window()
    onset = _adjust(original, Variant(target_lufs=-14, onset=True), 0)
    kick = _adjust(original, Variant(target_lufs=-14, kick=True), 0)
    bass = _adjust(original, Variant(target_lufs=-14, bass=True), 0)
    assert onset.activity() == pytest.approx([43, 100, 100])
    assert kick.activity() == pytest.approx([41, 98, 100])
    assert bass.activity() == pytest.approx([40, 95, 100])
    assert bass.score()[0] - original.score()[0] == pytest.approx(
        np.full(3, 0.81 * 0.1 * (0.1 - 0.02))
    )
    assert original.activity() == pytest.approx([40, 95, 100])
    with pytest.raises(ValueError):
        Variant(target_lufs=-14, fraction=0.15)
    for target in (float("nan"), -100.01, 10.01, 1e308):
        with pytest.raises(ValueError):
            Variant(target_lufs=target)


def _track() -> NDArray[np.float64]:
    """A quiet intro, a step at 8.17 s, then a six-second downward ramp at 16 s."""
    t = np.arange(28 * RATE) / RATE
    bass = 0.74 * np.sin(2 * np.pi * 74 * t)
    tone = 0.05 * np.sin(2 * np.pi * 440 * t)
    pulse = 0.16 * np.exp(-30 * (t % 0.5)) * np.sin(2 * np.pi * 1500 * t)
    gain = np.where(t < 8.17, 0.1, 10 ** (-np.clip((t - 16) / 6, 0, 1)))
    return (bass + tone + pulse) * gain


def test_reuse_and_transition_timing(tmp_path: Path) -> None:
    path = tmp_path / "input.mp3"
    sf.write(path, _track(), RATE)
    prepared = prepare(path)
    path.unlink()
    settings = Settings(bpm=120, interval_s=0.37)
    original = prepared.analyze(settings)
    step, ramp = original.energy.changes
    assert (step.kind, ramp.kind) == ("step", "ramp")
    assert step.time == pytest.approx(8.17, abs=0.25)
    assert ramp.start_s == pytest.approx(16, abs=1)
    assert ramp.end_s == pytest.approx(22, abs=1)
    assert original.file.integrated_lufs is not None
    target = original.file.integrated_lufs - 5
    with patch("soniccontour.analyzer.CacheEntry.locate", side_effect=AssertionError):
        control, _ = score(prepared, settings, Variant(target_lufs=target))
        assert control.to_json() == original.to_json()
        assert lighting(control) == lighting(original)
        candidate = Variant(target_lufs=target, fraction=0.30, onset=True, kick=True, bass=True)
        changed, metrics = score(prepared, settings, candidate)
        assert score(prepared, settings, candidate) == (changed, metrics)
    assert metrics["gain_db"] == pytest.approx(-1.5)
    assert all(0 <= n <= 1 for k, n in metrics.items() if k.startswith(("short_", "long_")))
    assert (changed.file, changed.key, changed.bpm) == (original.file, original.key, original.bpm)
    assert changed.energy.global_level < original.energy.global_level
    for before, after in zip(original.energy.flow, changed.energy.flow, strict=True):
        assert (after.time, after.relative, after.activity) == (
            before.time,
            before.relative,
            before.activity,
        )
    for old, new in zip(original.energy.changes, changed.energy.changes, strict=True):
        values = {"before", "after", "delta", "rate_per_s"}
        assert old.model_dump(exclude=values) == new.model_dump(exclude=values)
        assert new.delta == round(new.after - new.before, 3)
        assert new.rate_per_s == (round(new.delta / new.duration_s, 3) if new.duration_s else None)
        assert changed.at(new.time).relative == original.at(old.time).relative
    assert Track.from_json(changed.to_json()) == changed
    assert prepared.analyze(settings) == original


def test_uniform_gain_offsets_preserve_order(tmp_path: Path) -> None:
    path = tmp_path / "sweep.mp3"
    settings = Settings(bpm=120)
    scores: dict[float, list[float]] = {f: [] for f in FRACTIONS}
    for db in (0, -3, -6):
        sf.write(path, _track() * 10 ** (db / 20), RATE)
        prepared = prepare(path, settings)
        control = prepared.analyze()
        for f in FRACTIONS:
            result, _ = score(prepared, settings, Variant(target_lufs=-14, fraction=f))
            if f == 0:
                assert result == control
            scores[f].append(result.at(12).level)
    spread = [x[0] - x[-1] for x in scores.values()]
    assert spread[0] > spread[1] > spread[2] > spread[3] > 0


@pytest.mark.parametrize("size", [RATE // 10, RATE])
def test_silence_with_no_lufs(tmp_path: Path, size: int) -> None:
    path = tmp_path / "silence.mp3"
    sf.write(path, np.zeros((size, 2)), RATE)
    prepared = prepare(path)
    result, diagnostics = score(prepared, Settings(), Variant(target_lufs=-14, fraction=0.35))
    assert result.file.integrated_lufs is None
    assert diagnostics["gain_db"] == 0
    assert result.energy.maximum == result.energy.minimum == 1
    assert result == prepared.analyze()


def test_stereo_four_beat_burst_survives_projection(tmp_path: Path) -> None:
    """A two-second passage at 120 BPM with deliberately inverted stereo channels."""
    t = np.arange(18 * RATE) / RATE
    gain = np.where((t >= 8) & (t < 10), 0.85, 0.02)
    wave = gain * np.sin(2 * np.pi * 90 * t)
    path = tmp_path / "stereo.mp3"
    sf.write(path, np.column_stack((wave, -wave)), RATE)
    options = Settings(bpm=120)
    source = prepare(path, options)
    control = source.analyze()
    assert [e.start_s for e in control.energy.changes] == pytest.approx([8, 10], abs=0.25)
    assert not control.energy.changes[0].persistent
    result, info = score(source, options, Variant(target_lufs=-100, fraction=0.35))
    assert tuple(e.start_s for e in result.energy.changes) == tuple(
        e.start_s for e in control.energy.changes
    )
    assert info["short_score_floor"] > 0
    assert info["collapsed_events"] == sum(e.delta == 0 for e in result.energy.changes)
    assert info["reversed_events"] == 0


def test_clipping_preserves_detector_events(tmp_path: Path) -> None:
    """Project both plateaus to 10 and retain exact original timings and directions."""
    path = tmp_path / "clip.mp3"
    sf.write(path, _track(), RATE)
    options = Settings(bpm=120)
    prepared = prepare(path, options)
    control = prepared.analyze()

    def saturate(terms: WindowTerms, variant: Variant, gain_db: float) -> WindowTerms:
        return replace(terms, loud_db=np.full_like(terms.loud_db, 60.0))

    with patch("soniccontour._experiment._adjust", side_effect=saturate):
        result, diagnostics = score(prepared, options, Variant(target_lufs=10, fraction=0.35))
    assert result.energy.minimum == result.energy.maximum == 10
    assert len(result.energy.changes) == diagnostics["collapsed_events"] == 2
    assert diagnostics["short_score_ceiling"] == diagnostics["long_score_ceiling"] == 1
    assert not lighting(result).energy.changes
    for old, new in zip(control.energy.changes, result.energy.changes, strict=True):
        assert (new.direction, new.start_s, new.end_s) == (old.direction, old.start_s, old.end_s)
        assert new.before == new.after == 10
        assert new.delta == 0
        assert new.rate_per_s == (0 if new.duration_s else None)
