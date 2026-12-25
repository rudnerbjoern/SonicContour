# SPDX-License-Identifier: GPL-3.0-only
"""Independent phase schedules for automatic pulse and tempo-change selection."""

import numpy as np
import pytest
from numpy.typing import NDArray

from soniccontour import Settings
from soniccontour.audio import FPS, RATE, rhythm_features
from soniccontour.contours import tempo_contour
from soniccontour.models import Tempo
from soniccontour.tempo import tempo


def _track(samples: NDArray[np.float32], settings: Settings | None = None) -> Tempo:
    settings = settings or Settings()
    power, onset = rhythm_features(samples)
    duration = len(samples) / RATE
    measured, _, _ = tempo(onset, duration, settings, power=power)
    return tempo_contour(onset, measured, duration, settings)


def _clicks(bpm: float, seconds: int) -> NDArray[np.float32]:
    samples = np.zeros(seconds * RATE, dtype=np.float32)
    positions = np.arange(0, len(samples) - 1, RATE * 60 / bpm)
    samples[np.rint(positions).astype(int)] = 1
    return samples


@pytest.mark.parametrize("bpm", [47.3, 58.2, 205.5, 237.8, 262.3])
def test_isolated_pulses_outside_the_autocorrelation_prior(bpm: float) -> None:
    samples = _clicks(bpm, 41)
    result = _track(samples)
    assert result.main == pytest.approx(bpm, abs=0.15)
    assert not result.changes and not result.ramps
    samples[12 * RATE : 19 * RATE] = 0
    assert _track(samples).main == pytest.approx(bpm, abs=0.15)


@pytest.mark.parametrize("bpm", [110, 144, 164, 180])
@pytest.mark.parametrize("gain", [0.05, 0.15, 0.20])
def test_quiet_offbeats_do_not_create_octave_steps(bpm: int, gain: float) -> None:
    samples = _clicks(bpm, 44)
    odd = np.flatnonzero(samples)[1::2]
    samples[odd[odd > 26 * RATE]] *= gain
    assert not _track(samples).changes


@pytest.mark.parametrize(
    ("a", "b", "preferred"), [(90, 210, (178, 182)), (140, 56, (65, 85)), (90, 180, (178, 182))]
)
def test_preference_cannot_rescale_an_incompatible_clock(
    a: int, b: int, preferred: tuple[int, int]
) -> None:
    # Invert the continuous phase on either side of an arbitrary cut.
    times = np.arange(44 * RATE) / RATE
    phase = (a * np.minimum(times, 26) + b * np.maximum(times - 26, 0)) / 60
    result = _track(
        np.diff(np.floor(phase), prepend=-1).astype(np.float32), Settings(bpm_range=preferred)
    )
    assert [s.bpm for s in result.changes] == pytest.approx([a, b], abs=0.2)
    assert result.main == pytest.approx(a, abs=0.2)
    assert result.main not in result.alternatives
    assert any(preferred[0] <= v <= preferred[1] for v in result.alternatives)


def test_automatic_short_excursion_and_explicit_limits() -> None:
    samples = np.concatenate((_clicks(120, 14), _clicks(124, 5), _clicks(120, 12)))
    result = _track(samples)
    assert [s.bpm for s in result.changes] == pytest.approx([120, 124, 120], abs=0.3)
    assert result.main == pytest.approx(120, abs=0.2)
    assert result.average == pytest.approx((26 * 120 + 5 * 124) / 31, abs=0.2)
    for settings in (Settings(tempo_seconds=7), Settings(tempo_percent=4)):
        assert not _track(samples, settings).changes


def test_recover_periodic_midrange_without_assigning_bass_drift() -> None:
    power = np.zeros((24 * FPS, 7), dtype=np.float32)
    onset = np.zeros(len(power))
    power[::50, 0] = 1
    assert tempo(onset, 24, Settings(), power=power)[0].average is None
    power[::50, 3] = 1
    assert tempo(onset, 24, Settings(), power=power)[0].average == pytest.approx(120, abs=0.1)
    rng = np.random.default_rng(864)
    noise = rng.standard_normal(32 * RATE, dtype=np.float32)
    drift = np.cumsum(noise)
    for signal in (noise * 0.017, drift / np.max(abs(drift)), np.zeros_like(noise)):
        assert _track(signal).main is None


def test_short_nonlinear_motion_has_supported_endpoints() -> None:
    t = np.arange(29 * RATE) / RATE
    bpm = 103 + 36 * np.clip((t - 7) / 14, 0, 1) ** 1.5
    phase = np.cumsum(bpm / (60 * RATE))
    samples = np.diff(np.floor(phase), prepend=-1).astype(np.float32)
    result = _track(samples)
    (ramp,) = result.ramps
    assert (ramp.start_s, ramp.end_s) == pytest.approx((7, 21), abs=2)
    assert result.at(14) == pytest.approx(103 + 36 * 0.5**1.5, abs=1)
    assert not _track(samples, Settings(tempo_seconds=21)).ramps
