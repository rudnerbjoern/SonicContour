# SPDX-License-Identifier: GPL-3.0-only
"""Meter disambiguation using reproducible, independently timed attack trains."""

import numpy as np
import pytest
from numpy.typing import NDArray

from soniccontour import Settings
from soniccontour.audio import FPS
from soniccontour.tempo import _meter, tempo, tempo_sections, window_beats


def _attacks(
    bpm: float,
    seconds: int = 36,
    pattern: tuple[float, ...] = (1, 0.5, 0.9, 0.42, 0.3, 0.85, 0.85, 0.45),
) -> NDArray[np.float64]:
    """Place eight eighth notes per bar with a syncopated second kick."""
    onset = np.zeros(seconds * FPS)
    eighth = 30 * FPS / bpm
    times = np.arange(0, len(onset) - 1, eighth)
    onset[np.rint(times).astype(int)] = np.resize(pattern, len(times))
    return onset


@pytest.mark.parametrize("bpm", [87, 116, 140, 172, 174])
def test_meter_distinguishes_slow_and_fast_music(bpm: int) -> None:
    result, periods, _ = tempo(_attacks(bpm), 36, Settings())
    assert result.average == pytest.approx(bpm, abs=0.25)
    assert not result.changes
    assert np.median(periods) == pytest.approx(60 / bpm, abs=0.003)
    assert result.average not in result.alternatives
    if bpm >= 172:
        assert any(abs(v - bpm / 2) < 0.25 for v in result.alternatives)


def test_fixed_tempo_is_not_measured_evidence() -> None:
    result, periods, mode = tempo(np.zeros(1200), 12, Settings(bpm=210))
    assert result.average == 210
    assert result.quality == 0
    assert result.alternatives == ()
    assert not result.changes
    assert mode == "beats"
    np.testing.assert_array_equal(periods, np.full(1200, 60 / 210))


@pytest.mark.parametrize("pattern", [(1.0, 0.0), (1.0, 0.3, 0.7, 0.6)])
def test_preferred_meter_selects_existing_octave(pattern: tuple[float, ...]) -> None:
    onset = _attacks(87, pattern=pattern)
    fast, _, _ = tempo(onset, 36, Settings(bpm_range=(165, 185)))
    assert fast.average == pytest.approx(174, abs=0.25)
    assert any(abs(v - 87) < 0.25 for v in fast.alternatives)
    assert not fast.changes


def test_preference_does_not_invent_a_pulse() -> None:
    hint = Settings(bpm_range=(165, 185))
    unknown, _, mode = tempo(np.zeros(1200), 12, hint)
    assert unknown.average is None
    assert mode == "seconds"
    incompatible, _, _ = tempo(_attacks(116), 36, hint)
    assert incompatible.average == pytest.approx(116, abs=0.25)


@pytest.mark.parametrize("slower", [116, 135])
def test_syncopated_bridge_survives_alias_filtering(slower: int) -> None:
    onset = np.concatenate((_attacks(174, 32), _attacks(slower, 22), _attacks(174, 32)))
    result, periods, _ = tempo(onset, 86, Settings())
    first, middle, last = result.changes
    assert first.bpm == pytest.approx(174, abs=0.5)
    assert middle.bpm == pytest.approx(slower, abs=0.5)
    assert last.bpm == pytest.approx(174, abs=0.5)
    assert middle.start_s == pytest.approx(32, abs=1.5)
    assert middle.end_s == pytest.approx(54, abs=1.5)
    assert periods[42 * FPS] == pytest.approx(60 / slower, abs=0.003)
    assert result.average == pytest.approx((174 * 64 + slower * 22) / 86, abs=1.5)


def test_accent_cycle_distinguishes_half_time() -> None:
    # Both recordings carry identical fast subdivisions. Change only the
    # recurrence of drum accents in the separate frequency bands.
    onset = _attacks(174)
    for beats, expected in [(4, 174), (8, 87)]:
        power = np.zeros((len(onset), 7), dtype=np.float32)
        pulse = np.arange(0, len(onset) - 1, 60 * FPS / 174)
        for band in range(6):
            times = np.rint(pulse[band % beats :: beats]).astype(int)
            power[times, band] = 1.0
            if beats == 4:
                power[np.rint(pulse[(band + 2) % beats :: beats]).astype(int), band] = 0.6
        result, _, _ = tempo(onset, 36, Settings(), power=power)
        assert result.average == pytest.approx(expected, abs=0.25)
        assert not result.changes
        forced, _, _ = tempo(onset, 36, Settings(bpm_range=(160, 190)), power=power)
        assert forced.average == pytest.approx(174, abs=0.25)


@pytest.mark.parametrize("intro", [4, 8])
def test_initial_tempo_requires_a_stable_region(intro: int) -> None:
    times = np.arange(0, 30, 0.25)
    rates = np.where(times < intro, 120.0, 90.0)
    sections = tempo_sections(times, rates, 30, Settings())
    if intro == 4:
        assert not sections
    else:
        assert [(s.start_s, s.bpm) for s in sections] == [(0, 120), (8, 90)]


def test_changing_accents_keep_the_same_count() -> None:
    # Each excerpt has an attack every 150 ms. In the middle, similar
    # accents let a three-attack grouping compete with the four-attack beat.
    outer = _attacks(200, 24)
    middle = _attacks(200, 20, pattern=(1, 0.8, 0.9, 0.8))
    onset = np.concatenate((outer, middle, outer))
    auto, _, _ = tempo(onset, 68, Settings())
    fast, _, _ = tempo(onset, 68, Settings(bpm_range=(195, 205)))
    assert auto.average == pytest.approx(100, abs=0.1)
    assert fast.average == pytest.approx(200, abs=0.2)
    assert fast.average in auto.alternatives
    assert auto.average in fast.alternatives
    assert auto.changes == fast.changes == ()


def test_real_three_to_four_change_is_retained() -> None:
    outer = _attacks(200, 32)
    onset = np.concatenate((outer, _attacks(400 / 3, 22), outer))
    result, _, _ = tempo(onset, 86, Settings())
    first, middle, last = result.changes
    assert first.bpm == last.bpm == pytest.approx(100, abs=0.3)
    assert middle.bpm == pytest.approx(400 / 3, abs=0.3)
    assert middle.start_s == pytest.approx(32, abs=1.5)
    assert middle.end_s == pytest.approx(54, abs=1.5)


def test_half_time_hint_preserves_fast_acoustic_window() -> None:
    onset = _attacks(174)
    power = np.zeros((len(onset), 7), dtype=np.float32)
    settings = Settings(bpm=87)
    result, _, _ = tempo(onset, 36, settings)
    assert result.average == 87
    assert window_beats(onset, power, settings, result) == 0.5


def test_common_subdivision_does_not_override_an_octave() -> None:
    # Both a 90 BPM sixteenth and a 180 BPM eighth give 360 attacks/minute.
    onset = _attacks(180, pattern=(1, 0.3, 0.85, 0.25))
    for bpm, alternative in ((90, 180), (180, 90)):
        chosen, others, grid = _meter(onset, bpm, None, None)
        assert grid == pytest.approx(180, abs=0.1)
        assert chosen == bpm
        assert alternative in others
    assert _meter(onset, 90, (175, 185), None)[0] == 180


@pytest.mark.parametrize("bpm", [168, 180, 186])
def test_band_power_recovers_beat_when_flux_accents_are_flat(bpm: int) -> None:
    # Every second onset is stronger before compression. Without those
    # accents the pulse could just as well span three attacks.
    onset = _attacks(bpm, pattern=(1,))
    power = np.zeros((len(onset), 7), dtype=np.float32)
    power[onset > 0, 0] = np.resize([1.0, 0.75], np.count_nonzero(onset))
    triple = bpm * 2 / 3
    chosen, others, _ = _meter(onset, triple, None, power)
    assert chosen == pytest.approx(bpm, abs=0.1)
    assert triple in others
    power[onset > 0, 0] = 1
    assert _meter(onset, triple, None, power)[0] == triple


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("boundary", "preferred"), [(1800, None), (1800, (75, 85)), (2400, (155, 165))]
)
def test_isolated_attacks_retain_octave_steps(
    reverse: bool, boundary: int, preferred: tuple[float, float] | None
) -> None:
    # The interval across the edit belongs to neither clock.
    onset = np.zeros(36 * FPS)
    onset[20:boundary:75] = 1
    positions = np.arange(boundary + 8, len(onset), 37.5)
    onset[np.rint(positions).astype(int)] = 1
    settings = Settings(bpm_range=preferred)
    result, periods, _ = tempo(onset[::-1] if reverse else onset, 36, settings)
    first, last = result.changes
    expected = (len(onset) - boundary if reverse else boundary) / FPS
    assert last.start_s == pytest.approx(expected, abs=0.5)
    assert first.bpm == pytest.approx(160 if reverse else 80, abs=0.1)
    assert last.bpm == pytest.approx(80 if reverse else 160, abs=0.1)
    assert periods[10 * FPS] == pytest.approx(0.375 if reverse else 0.75, abs=0.001)
    onset[58] = 0.15
    incidental, _, _ = tempo(onset[::-1] if reverse else onset, 36, settings)
    assert incidental.changes == result.changes
    # Quiet intervening attacks imply a change of accents at the same rate.
    onset[np.rint(np.arange(57.5, boundary, 75)).astype(int)] = 0.25
    accented, _, _ = tempo(onset[::-1] if reverse else onset, 36, settings)
    assert not accented.changes


def test_preferred_count_scales_non_octave_change() -> None:
    onset = np.zeros(36 * FPS)
    onset[20:2400:75] = 1
    onset[2420::60] = 1
    result, _, _ = tempo(onset, 36, Settings(bpm_range=(155, 165)))
    assert [s.bpm for s in result.changes] == [160, 200]
