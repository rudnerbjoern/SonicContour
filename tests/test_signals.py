# SPDX-License-Identifier: GPL-3.0-only
"""Test tempo, intensity and key detection with synthetic signals."""

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from numpy.typing import NDArray

from examples.generate_demo import bass_break
from soniccontour import Change, Settings, analyze
from soniccontour.audio import RATE, rhythm_features
from soniccontour.energy import detect_changes
from soniccontour.tempo import tempo, tempo_sections


def _contour(length: int, height: float = 2, **settings: float) -> tuple[Change, ...]:
    """Introduce a known level excursion into a contour sampled at 100 Hz."""
    signal = np.concatenate((np.full(800, 4.0), np.full(length, 4.0 + height), np.full(1000, 4.0)))
    return detect_changes(
        signal, signal, np.full(len(signal), 50.0), len(signal) / 100, Settings(**settings)
    )


def test_ramp_rate_keeps_numpy_rounding() -> None:
    """Check NumPy rounding when the ramp rate falls halfway between decimals."""
    level = np.concatenate(
        (np.full(800, 5.242), np.linspace(5.242, 2.734, 159), np.full(1000, 2.734))
    )
    (change,) = detect_changes(
        level, level, np.full(len(level), 50.0), len(level) / 100, Settings()
    )
    assert change.kind == "ramp"
    assert change.duration_s == 1.6
    assert change.delta == -2.508
    assert change.rate_per_s == -1.568


def test_energy_thresholds() -> None:
    assert not _contour(50)
    assert not _contour(99)
    assert not _contour(100, 0.99)
    assert _contour(100, 1)[0].delta == 1
    assert not _contour(100)[0].persistent
    assert not _contour(399)[0].persistent
    assert _contour(400)[0].persistent
    assert not _contour(100, min_beats=3)
    assert _contour(100, persistent_beats=2)[0].persistent
    assert not _contour(100, min_change=2.1)
    with pytest.raises(ValueError):
        Settings(min_beats=3, persistent_beats=2)


def test_small_reversal_limits_effect_without_becoming_an_event() -> None:
    level = np.r_[np.full(800, 4.0), np.full(200, 5.1), np.full(1000, 4.2)]
    frames = np.full(len(level), 50.0)
    (rise,) = detect_changes(level, level, frames, 20.0, Settings())
    assert rise.time == 8.0
    assert rise.effect_s == 2.0
    assert not rise.persistent
    first, second = detect_changes(level, level, frames, 20.0, Settings(min_change=0.8))
    assert first == rise
    assert second.time == 10.0


def test_last_hold_uses_decoded_duration() -> None:
    level = np.r_[np.full(800, 4.0), np.full(100, 6.0)]
    frames = np.full(len(level), 50.0)
    assert not detect_changes(level, level, frames, 8.999, Settings())
    (rise,) = detect_changes(level, level, frames, 9.0, Settings())
    assert rise.effect_s == 1.0


def _click_train(length: int) -> NDArray[np.float32]:
    """Switch from 120 to 126 BPM for the specified number of seconds."""
    duration = 24 + length
    audio = np.zeros(duration * RATE, dtype=np.float32)
    t = np.arange(900) / RATE
    click = 0.8 * np.sin(2 * np.pi * 120 * t) * np.exp(-t * 40)
    for start, stop, bpm in [(0, 12, 120), (12, 12 + length, 126), (12 + length, duration, 120)]:
        for pos in np.arange(start, stop - 0.01, 60 / bpm):
            i = round(pos * RATE)
            audio[i : i + len(click)] += click[: len(audio) - i]
    return audio


@pytest.mark.parametrize("length", [7, 8])
def test_tempo_change(length: int) -> None:
    _, onset = rhythm_features(_click_train(length))
    automatic = tempo(onset, 24 + length, Settings())[0]
    assert len(automatic.changes) == 3
    measured = tempo(onset, 24 + length, Settings(tempo_seconds=8, tempo_percent=5))[0]
    if length == 7:
        assert measured.changes == ()
        assert measured.average == pytest.approx(120, abs=0.25)
    else:
        assert [(s.start_s, s.end_s, s.bpm) for s in measured.changes] == [
            (0, 12, 120),
            (12, 20, 126),
            (20, 32, 120),
        ]
        assert measured.average == 121.5


def test_tempo_octaves_and_thresholds() -> None:
    times = np.arange(0, 24, 0.25)
    for rate in [121.0, 119.0, 60.0, 240.0]:
        rates = np.where(times < 12, 120.0, rate)
        assert not tempo_sections(times, rates, 24, Settings())
    rates = np.where(times < 18, 120.0, 124.0)
    assert len(tempo_sections(times, rates, 24, Settings(tempo_seconds=6, tempo_percent=3))) == 2


def test_metered_passage_followed_by_silence() -> None:
    onset = np.zeros(3000)
    onset[5:2000:50] = 1.0
    pulse, periods, mode = tempo(onset, 30, Settings())
    assert pulse.average == pytest.approx(120, abs=0.25)
    assert mode == "mixed"
    assert periods[-1] == 0.5
    assert not pulse.changes


@pytest.mark.parametrize("beats", [1, 2, 4, 8])
def test_pauses_and_intervals(tmp_path: Path, beats: int) -> None:
    path = tmp_path / "dropout.mp3"
    sf.write(path, bass_break(beats), RATE)
    track = analyze(path, interval_s=0.05)
    assert track.bpm.average == pytest.approx(120, abs=0.3)
    assert track.at(8.17 + beats * 0.25).level < track.at(7).level
    if beats == 1:
        assert not track.energy.changes
        return
    down, up = track.energy.changes
    assert (down.direction, up.direction) == ("down", "up")
    assert down.kind == "step"
    assert down.rate_per_s is None
    assert down.persistent == (beats >= 8)
    assert down.time == pytest.approx(8.17, abs=0.25)
    assert up.time == pytest.approx(8.17 + beats * 0.5, abs=0.25)
    assert down.effect_s == pytest.approx(beats * 0.5, abs=0.1)
    if beats == 4:
        coarse = analyze(path, interval_s=3)
        assert len(coarse.energy.flow) < len(track.energy.flow)
        assert coarse.energy.changes == track.energy.changes
        filtered = analyze(path, min_change=9, interval_s=0.05)
        assert not filtered.energy.changes
        assert filtered.energy.flow == track.energy.flow


@pytest.mark.parametrize("duration", [0.5, 8.0])
def test_ramps_at_same_tempo(tmp_path: Path, duration: float) -> None:
    path = tmp_path / "rise.mp3"
    t = np.arange(RATE * 30) / RATE
    music = (
        0.12 * np.sin(2 * np.pi * 440 * t)
        + 0.28 * np.sin(2 * np.pi * 75 * t)
        + 0.18 * np.exp(-30 * (t % 0.5)) * np.sin(2 * np.pi * 1000 * t)
    )
    sf.write(path, music * 10 ** (-1 + 0.95 * np.clip((t - 8) / duration, 0, 1)), RATE)
    track = analyze(path)
    assert track.bpm.average == pytest.approx(120, abs=0.25)
    assert not track.bpm.changes
    (event,) = track.energy.changes
    assert event.kind == "ramp"
    assert event.start_s == pytest.approx(8, abs=1)
    assert event.end_s == pytest.approx(8 + duration, abs=1)
    assert event.duration_s == pytest.approx(duration, abs=0.9)
    assert event.time == pytest.approx((event.start_s + event.end_s) / 2, abs=1e-8)
    assert event.rate_per_s == pytest.approx(event.delta / event.duration_s, abs=0.0005)
    assert track.at(event.time).level == pytest.approx((event.before + event.after) / 2, abs=0.001)


def test_single_hit_and_stability(tmp_path: Path) -> None:
    path = tmp_path / "steady.mp3"
    t = np.arange(20 * RATE) / RATE
    tone = 0.18 * np.sin(2 * np.pi * 90 * t) * (1 + 0.005 * np.sin(t))
    sf.write(path, tone, RATE)
    track = analyze(path)
    assert not track.energy.changes
    assert np.ptp([p.relative for p in track.energy.flow]) < 20
    tone[10 * RATE : 10 * RATE + 1200] *= 4
    sf.write(path, tone, RATE)
    assert not any(c.persistent for c in analyze(path).energy.changes)


@pytest.mark.parametrize("modulate", [False, True])
def test_keys_and_modulation(tmp_path: Path, modulate: bool) -> None:
    path = tmp_path / "chords.mp3"
    notes = [[60, 64, 67], [65, 69, 72], [67, 71, 74], [60, 64, 67]]
    t = np.arange(2 * RATE) / RATE
    music = []
    for i in range(32):
        shift = 6 if modulate and i >= 16 else 0
        music.append(
            sum(
                0.12 * np.sin(2 * np.pi * 440 * 2 ** ((m - 69 + shift) / 12) * t)
                for m in notes[i % 4]
            )
        )
    sf.write(path, np.concatenate(music), RATE)
    track = analyze(path)
    if modulate:
        assert [s.camelot for s in track.key.changes] == ["8B", "2B"]
        assert track.key.changes[1].start_s == pytest.approx(32, abs=4)
        assert track.at(48).key == "F# major"
    else:
        assert track.key.name == "C major"
        assert track.key.camelot == "8B"
        assert track.key.alternatives
        assert not track.key.changes
