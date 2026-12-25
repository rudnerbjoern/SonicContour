# SPDX-License-Identifier: GPL-3.0-only
"""Periodicity in the positive spectral flux and sustained tempo regions."""

from typing import Literal

import numpy as np
from numpy.typing import NDArray
from scipy import ndimage, signal

from ._device import Compute
from .audio import FPS, AudioArray, FeatureArray
from .models import Settings, Tempo, TempoSection

type WindowMode = Literal["beats", "seconds", "mixed"]

# Each lag weight corresponds to the next integer multiple of a beat.
_LAG_WEIGHTS = (1.0, 0.85, 0.42, 0.65, 0.22, 0.30, 0.18, 0.42)
_PULSE_SPANS = (1, 2, 4, 8, 16, 32, 64)
# Autocorrelation establishes the primary pulse. Faster counts are eligible
# as double time only with spectral support from the recording.
_PRIMARY_MAX = 195
_DOUBLE_MAX = 250
_OBSERVATION_SECONDS = 0.25
_MIN_GLOBAL_QUALITY = 0.13
_MIN_LOCAL_QUALITY = 0.15
# Allow numerical noise at exact duration and percentage thresholds.
_THRESHOLD_EPSILON = 1e-8


# All local windows test the same candidates and harmonic distances.
_TEMPI = np.arange(65.0, _PRIMARY_MAX + 1, 0.1)
_LAGS = 60 * FPS / _TEMPI
_DISTANCES = tuple(_LAGS * i for i in range(1, len(_LAG_WEIGHTS) + 1))
_PRIOR = np.exp(-0.5 * (np.log2(_TEMPI / 120) / 0.77) ** 2)


def _pulse(
    onset: FeatureArray, correlation: FeatureArray | None = None
) -> tuple[float | None, float]:
    """Estimate dominant BPM and normalized periodicity evidence."""
    if len(onset) < FPS * 2 or np.max(onset) < 0.12:
        return None, 0.0
    if len(signal.find_peaks(onset, height=0.15, distance=FPS // 5)[0]) < 4:
        return None, 0.0
    # Autocorrelation at multiple beat distances helps reject subdivisions.
    if correlation is not None:
        ac = correlation
    else:
        centered = onset - onset.mean()
        ac = signal.correlate(centered, centered, method="fft")[len(onset) - 1 :]
    if ac[0] < 1e-6:
        return None, 0.0
    ac = ndimage.gaussian_filter1d(ac / ac[0], 1)
    lag = _LAGS
    score = np.zeros_like(lag)
    positions = np.arange(len(ac), dtype=np.float64)
    for distance, weight in zip(_DISTANCES, _LAG_WEIGHTS, strict=True):
        score += weight * np.interp(distance, positions, ac, right=0)
    # Favor tempos close to 120 BPM with a width of .77 octaves.
    score *= _PRIOR
    best = score.argmax()
    strength = float(score[best] / sum(_LAG_WEIGHTS))
    if strength < 0.045:
        return None, 0.0
    # Refine the period over longer spans, while retaining the local maximum.
    anchors: list[tuple[float, int, float]] = []
    for i in _PULSE_SPANS:
        center = lag[best] * i
        half = max(3, round(center * 0.006))
        if center + half >= min(len(ac) * 0.75, len(ac) - 2):
            break
        lo = round(center) - half
        k = lo + int(ac[lo : round(center) + half + 1].argmax())
        if ac[k] > 0.025:
            offset = 0.5 * (ac[k - 1] - ac[k + 1]) / max(1e-9, 2 * ac[k] - ac[k - 1] - ac[k + 1])
            anchors.append((float(k + np.clip(offset, -0.5, 0.5)), i, float(ac[k])))
    period = lag[best]
    if anchors:
        distance, count, value = np.asarray(anchors).T
        period = np.average(distance / count, weights=value * count)
    bpm = round(float(FPS * 60 / period), 2)
    return bpm, round(min(1.0, strength * 2.5), 3)


def _consistent(value: float, reference: float) -> float:
    """Treat exact octave shifts as subdivisions of the current tempo."""
    if abs(value * 2 / reference - 1) < 0.04:
        return value * 2
    if abs(value / (2 * reference) - 1) < 0.04:
        return value / 2
    return value


def tempo_sections(
    times: FeatureArray,
    rates: FeatureArray,
    duration: float,
    settings: Settings,
    *,
    direct_intervals: bool = False,
) -> tuple[TempoSection, ...]:
    """Backdate each confirmed change to its first changed observation.

    Parameters
    ----------
    times, rates : ndarray
        Paired observations in source seconds and beats per minute.
    duration : float
        Decoded duration in seconds.
    settings : Settings
        Required tempo change in percent and minimum hold in seconds.
    direct_intervals : bool
        Preserve octave changes verified by spacing between isolated attacks.

    Returns
    -------
    tuple of TempoSection
        All stable sections, or an empty tuple if no change was confirmed.
    """
    if not len(rates):
        return ()
    minimum = settings.tempo_seconds or 8.0
    threshold = settings.tempo_percent or 5.0
    first = np.median(rates[times < times[0] + min(4, minimum / 2)])
    starts = [0.0]
    values = [[float(first)]]
    candidate: list[tuple[float, float]] = []
    for t, value in zip(times, rates, strict=True):
        ref = float(np.median(values[-1][-32:]))
        current = float(value) if direct_intervals else _consistent(float(value), ref)
        # A return to a confirmed baseline closes the excursion symmetrically
        # (120 -> 126 -> 120 is +5 %, then -4.76 %).
        returning = len(values) > 1 and abs(current - np.median(values[-2])) < 0.5
        if abs(current - ref) * 100 + _THRESHOLD_EPSILON < threshold * ref and not returning:
            candidate.clear()
            values[-1].append(current)
            continue
        if candidate and (
            (current - ref) * (candidate[0][1] - ref) < 0 or t - candidate[-1][0] > 1.5
        ):
            candidate.clear()
        candidate.append((float(t), current))
        if (
            min(duration, t + _OBSERVATION_SECONDS) - candidate[0][0]
            >= minimum - _THRESHOLD_EPSILON
        ):
            # A brief opening pattern can suggest another beat division. Require
            # enough source time to establish the initial region as well.
            if candidate[0][0] - starts[-1] < minimum - _THRESHOLD_EPSILON:
                values[-1] = [v for _, v in candidate]
                candidate.clear()
                continue
            starts.append(candidate[0][0])
            values.append([v for _, v in candidate])
            candidate.clear()
    if len(starts) == 1:
        return ()
    return tuple(
        TempoSection(
            start_s=a, end_s=b, bpm=round(float(np.median(v)), 2), kind="step" if a else "stable"
        )
        for a, b, v in zip(starts, starts[1:] + [duration], values, strict=True)
    )


def _band_flux(power: AudioArray) -> FeatureArray:
    """Positive log-power increments, retaining a silent first frame."""
    compressed = np.log1p(5000 * power)
    return np.maximum(0, np.diff(compressed, prepend=compressed[:1], axis=0)).sum(
        axis=1, dtype=np.float64
    )


def _interrupted_pulse(onset: FeatureArray, power: AudioArray) -> float | None:
    """Recover a repeating isolated beat across omitted attacks and breaks."""
    peaks, _ = signal.find_peaks(onset, height=0.24 * onset.max(), distance=round(FPS * 0.12))
    if len(peaks) < 10:
        return None
    gaps = np.diff(peaks)
    period = float(np.median(gaps))
    if (
        gaps.max() < 1.5 * period
        or period < 0.2 * FPS
        or period > 2 * FPS
        or np.mean(abs(gaps - period) < 2) < 0.75
    ):
        return None
    # Require level consistency to avoid doubling an accented subdivision.
    energy = np.convolve(power.sum(axis=1), np.ones(7), mode="same")[peaks]
    low, high = np.percentile(energy, [10, 90])
    if high <= 0 or low < 0.85 * high:
        return None
    # Fit the missing beats as integer multiples of the typical spacing.
    # Require phase agreement across the gap, not just similar local rates.
    single = gaps[abs(gaps - period) < 2]
    beats = np.cumsum(np.rint(gaps / single.mean()))
    fitted = float(beats @ (peaks[1:] - peaks[0]) / (beats @ beats))
    if (
        not 0.2 * FPS <= fitted <= 2 * FPS
        or np.max(abs(peaks[1:] - peaks[0] - fitted * beats)) > 1.5
    ):
        return None
    return round(60 * FPS / fitted, 2)


def _pulse_quality(onset: FeatureArray, bpm: float, strength: float, coherence: float) -> float:
    """Discount inconsistent evidence and competing half-beat attacks."""
    lag = round(30 * FPS / bpm)
    centered = onset - onset.mean()
    # Correlation at half the selected period indicates a viable faster
    # reading. A one-frame tolerance covers quantized attack locations.
    norm = max(1e-8, float(np.sum(centered**2)))
    overlap = (
        max(float(np.sum(centered[i:] * centered[:-i])) for i in range(lag - 1, lag + 2)) / norm
    )
    return round(strength * (0.5 + 0.5 * coherence) * (1 - 0.30 * max(0.0, overlap)), 3)


def _octave_jump(rates: FeatureArray) -> bool:
    ratios = rates[1:] / rates[:-1]
    return bool(np.any(abs(np.maximum(ratios, 1 / ratios) / 2 - 1) < 0.04))


def _clock(
    onset: FeatureArray, power: AudioArray | None, duration: float, broadband: FeatureArray
) -> tuple[FeatureArray, FeatureArray, bool] | None:
    """Fit straight lines to attack times against beat index, in frames."""
    peak = float(np.max(onset))
    positions, _ = signal.find_peaks(onset, height=peak * 0.24, distance=round(FPS * 0.12))
    if len(positions) < 7 or positions[0] > 2 * FPS or positions[-1] < (duration - 2) * FPS:
        return None
    gaps = np.diff(positions)
    # Allow one frame of jitter near the 300 BPM (20 frame) limit.
    # One shorter interval can bridge two clocks at a phase reset.
    if np.count_nonzero(gaps < 0.19 * FPS) > 1 or gaps.max() > 2 * FPS:
        return None
    weak, _ = signal.find_peaks(onset, height=peak * 0.10, distance=round(FPS * 0.12))
    if len(weak) > len(positions) + 1:
        return None
    # Similar attack energy is important when departing from the meter prior.
    # Integrate across the leading edge and the short decay (70 ms).
    if power is not None:
        energy = np.convolve(power.sum(axis=1), np.ones(7), mode="same")[positions]
    else:
        energy = onset[positions] ** 2
    low, high = np.percentile(energy, [10, 90])
    if (low < 0.85 * high and np.median(energy) < 0.90 * high) or high <= 0:
        return None
    return _fit_clock(positions, broadband, duration)


def _fit_clock(
    positions: NDArray[np.intp], broadband: FeatureArray, duration: float
) -> tuple[FeatureArray, FeatureArray, bool] | None:
    """Split when no period can explain all beats to within 12.5 ms."""
    gaps = np.diff(positions)
    # A true constant period lies in the intersection of all cumulative
    # timing intervals, allowing a frame of quantization at either end.
    starts = [0.0]
    estimates: list[float] = []
    first = 0
    while first < len(positions) - 1:
        lower, upper = 0.0, float(2 * FPS)
        last = first
        for i in range(first + 1, len(positions)):
            distance = int(positions[i] - positions[first])
            lower = max(lower, (distance - 1.25) / (i - first))
            upper = min(upper, (distance + 1.25) / (i - first))
            if lower > upper:
                break
            last = i
        if last - first < 4:
            return None
        # A partial beat just inside the timing corridor biases the fit.
        # Compare it to the period estimated without that last interval.
        if last < len(positions) - 1 and last - first > 4:
            preceding = (positions[last - 1] - positions[first]) / (last - first - 1)
            if abs(gaps[last - 1] - preceding) > 1.5:
                last -= 1
        ticks = positions[first : last + 1]
        index = np.arange(len(ticks)) - (len(ticks) - 1) / 2
        period = float(index @ ticks / (index @ index))
        rate = 60 * FPS / period
        if not 30 <= rate <= 300:
            return None
        estimates.append(round(rate) if abs(rate - round(rate)) < 0.1 else round(rate, 2))
        if last == len(positions) - 1:
            break
        # The interval straddling a cut need not fit either pulse train.
        first = last + 1
        # A truncated interval shorter than both neighbors suggests a
        # phase reset at the following attack. Compensate a frame of flux lead.
        reset = first < len(gaps) and gaps[last] < 0.94 * min(period, gaps[first])
        boundary = positions[first if reset else last] + 1
        starts.append(round(boundary / FPS / _OBSERVATION_SECONDS) * _OBSERVATION_SECONDS)
    # A bass dropout or changing accents can mimic an octave jump. Check
    # quieter attacks in the full spectrum before accepting that reading.
    if _octave_jump(np.asarray(estimates)):
        quiet, _ = signal.find_peaks(
            broadband, height=0.03 * broadband.max(), distance=round(FPS * 0.12)
        )
        if len(quiet) > len(positions) + 1:
            return None
    if len(starts) != len(estimates):
        return None
    times = np.arange(0, duration, _OBSERVATION_SECONDS)
    return times, np.asarray(estimates)[np.searchsorted(starts[1:], times, side="right")], True


def _steady_pulses(
    onset: FeatureArray, duration: float
) -> tuple[FeatureArray, FeatureArray, bool] | None:
    # A sparse, clean click/kick train permits finer boundary estimates than
    # a sliding autocorrelation. Use it only with strong inter-onset agreement.
    peaks, _ = signal.find_peaks(onset, height=np.max(onset) * 0.48, distance=round(FPS * 0.27))
    if len(peaks) < 8 or peaks[0] > FPS or peaks[-1] < (duration - 1) * FPS:
        return None
    intervals = np.diff(peaks) / FPS
    periods = ndimage.median_filter(intervals, 5, mode="nearest")
    if np.mean((abs(intervals - periods) < 0.025) & (periods > 0.30) & (periods < 0.94)) < 0.94:
        return None
    # A weaker intermediate attack can disappear at the strong-peak threshold.
    # Trust octave jumps only when lowering the threshold confirms the same
    # isolated pulses, including any subdivisions at least 120 ms apart.
    weak, _ = signal.find_peaks(onset, height=np.max(onset) * 0.10, distance=round(FPS * 0.12))
    # A single extra transient cannot establish a recurring offbeat.
    isolated = np.array_equal(peaks, weak) or (
        len(weak) == len(peaks) + 1 and set(peaks).issubset(weak)
    )
    if isolated:
        # A change between attacks can leave a single interval straddling
        # two stable clocks. Exclude that interval from both rate estimates.
        jumps = np.flatnonzero(abs(np.diff(periods)) > 0.014)
        for left, right in zip(jumps, jumps[1:], strict=False):
            if right != left + 1:
                continue
            ratio = periods[left] / periods[right + 1]
            if abs(max(ratio, 1 / ratio) / 2 - 1) < 0.04:
                periods[right] = periods[right + 1]
                intervals[right] = np.nan
    # Average across intervals in the same tempo run to reduce 10 ms quantization.
    bounds = [0, *(np.flatnonzero(abs(np.diff(periods)) > 0.014) + 1), len(periods)]
    rates = np.zeros(len(periods))
    for a, b in zip(bounds, bounds[1:], strict=False):
        if b - a < 3:
            return None
        valid = intervals[a:b][abs(intervals[a:b] - periods[a:b]) <= 0.015]
        if not len(valid):
            return None
        estimate = 60 / valid.mean()
        rates[a:b] = round(estimate) if abs(estimate - round(estimate)) < 0.18 else estimate
    times = np.arange(0, duration, _OBSERVATION_SECONDS)
    indices = np.searchsorted(peaks[1:-1] / FPS, times + 0.05)
    return times, rates[indices], isolated


def _long_pattern(power: AudioArray, fast: float) -> bool:
    """Check whether drum accents repeat more clearly over a slower bar."""
    # Compare like instruments across bars. A regular high-frequency pulse
    # can mask a slower bass or snare pattern in the combined onset signal.
    lags = np.array([2, 4, 8, 16]) * (60 * FPS / fast)
    if len(power) < 3 * lags[-1]:
        return False
    # Compress power above about -37 dB, then keep attacks in each band.
    attacks = np.maximum(0, np.diff(np.log1p(5000 * power), axis=0))
    evidence = np.zeros(4)
    count = 0
    for band in attacks.T:
        centered: FeatureArray = np.asarray(band - band.mean(), dtype=np.float64)
        ac = signal.correlate(centered, centered, method="fft")[len(band) - 1 :]
        if ac[0] < 1e-6:
            continue
        # Smooth over 12 ms to accommodate frame rounding and drum timing.
        regularity = ndimage.gaussian_filter1d(ac / ac[0], 1.2)
        evidence += np.interp(lags, np.arange(len(ac)), regularity)
        count += 1
    two, four, eight, sixteen = evidence / max(count, 1)
    # Require a clear, repeatable accent pattern. Prefer the slower reading
    # if one or two slow bars beat a fast bar by 15%, or if the apparent
    # fast backbeat is particularly weak compared with the full bar.
    return bool(max(eight, sixteen) > max(0.10, 1.15 * four) or (four > 0.1 and two < 0.4 * four))


def _meter_spectrum(onset: FeatureArray) -> FeatureArray:
    """Measure recurring accents at one bin per BPM across overlapping excerpts."""
    # One whole-track FFT can erase a stable beat after edits that shift its phase.
    # A 24-second excerpt contains at least 26 beats even at the low bound.
    length = min(len(onset), 24 * FPS)
    count = 1 + int(np.ceil((len(onset) - length) / (length / 2)))
    size = 60 * FPS
    magnitudes = np.zeros((count, 2 * _DOUBLE_MAX + 2))
    window = np.hanning(length)
    for i, start in enumerate(np.linspace(0, len(onset) - length, count, dtype=int)):
        excerpt = onset[start : start + length]
        magnitudes[i] = np.abs(np.fft.rfft((excerpt - excerpt.mean()) * window, n=size))[
            : magnitudes.shape[1]
        ]
    return np.median(magnitudes, axis=0)


def _meter(
    onset: FeatureArray,
    reference: float,
    preferred: tuple[float, float] | None,
    power: AudioArray | None,
) -> tuple[float, tuple[float, ...], float | None]:
    """Resolve competing interpretations of the same regular subdivision.

    Autocorrelation can favor every third or fourth attack in a syncopated
    pattern. Look for an independent peak at the faster beat and its eighth
    notes. A strong subdivision by itself is insufficient to double the BPM.
    """
    low, high = 65, 2 * _DOUBLE_MAX
    amplitude = _meter_spectrum(onset)

    def peak(rate: float, spectrum: FeatureArray = amplitude) -> float:
        # Allow one natural frequency bin for leakage and clock variation.
        radius = round(60 * FPS / min(len(onset), 24 * FPS))
        i = round(rate)
        return float(spectrum[max(0, i - radius) : i + radius + 1].max())

    # Interpolate around the peak to avoid quantizing to whole FFT bins.
    index = low + int(amplitude[low : high + 1].argmax())
    left, center, right = amplitude[index - 1 : index + 2]
    offset = 0.5 * (right - left) / max(1e-12, 2 * center - left - right)
    strongest = float(index + np.clip(offset, -0.5, 0.5))
    fast = strongest / 2
    # A pulse above the primary range can be counted in half time. The
    # subdivision still matters when rejecting spurious local triplet rates.
    common_grid = 130 <= fast <= _DOUBLE_MAX and any(
        abs(reference / (fast * ratio) - 1) < 0.02 for ratio in (0.5, 2 / 3, 1)
    )

    def supports_beat(spectrum: FeatureArray) -> bool:
        # A 15% lead and a 10% amplitude floor reject near-ties and weak overtones.
        faster = peak(fast, spectrum)
        alias = max(peak(fast / 2, spectrum), peak(fast * 2 / 3, spectrum))
        return faster > 1.15 * alias and faster >= 0.10 * peak(strongest, spectrum)

    grid = fast if common_grid else None
    selected = reference
    # A binary subdivision supports both octaves. Refine the fast pulse
    # when already selected, but do not switch octaves on that evidence.
    if common_grid and abs(reference / fast - 1) < 0.02:
        if fast <= _PRIMARY_MAX and supports_beat(amplitude):
            selected = round(fast, 2)
    elif common_grid and abs(reference / (fast * 2 / 3) - 1) < 0.02:
        supported = supports_beat(amplitude)
        if not supported and power is not None:
            # Compression can hide alternating strong and weak attacks.
            # Require the same subdivision in uncompressed power as well.
            accents = _meter_spectrum(np.sum(power, axis=1, dtype=np.float64))
            dominant = peak(strongest, accents) >= np.max(accents[low : high + 1])
            supported = bool(dominant) and supports_beat(accents)
        if supported:
            slow = fast > _PRIMARY_MAX or (power is not None and _long_pattern(power, fast))
            selected = round(fast / 2 if slow else fast, 2)

    candidates: list[float] = []
    for value in (selected, reference, selected / 2, selected * 2, grid or selected):
        if not 30 <= value <= 300:
            continue
        if value > _PRIMARY_MAX and peak(value) < 0.10 * peak(strongest):
            continue
        if all(abs(value / other - 1) > 0.02 for other in candidates):
            candidates.append(round(value, 2))
    if preferred:
        lo, hi = preferred
        selected = next((v for v in candidates if lo <= v <= hi), selected)
    return selected, tuple(v for v in candidates if v != selected), grid


def window_beats(
    onset: FeatureArray, power: AudioArray, settings: Settings, measured: Tempo
) -> float:
    """Choose a stable measurement span for equivalent counting rates.

    Parameters
    ----------
    onset, power : ndarray
        Broadband attack strengths and separate band powers on the rhythm grid.
    settings : Settings
        Optional tempo hints or fixed source tempo.
    measured : Tempo
        Reported pulse, including any confirmed sections.

    Returns
    -------
    float
        Number of reported beats per energy window. A fixed tempo remains
        exact. Only a factor of two can change its measurement span.
    """
    bpm = measured.average
    if bpm is None or measured.changes:
        return 1.0
    if bpm > _PRIMARY_MAX:
        return 2.0
    if settings.bpm is None and settings.bpm_range is None:
        return 1.0
    # With a supplied counting rate, recover the same octave that automatic
    # analysis would use. Do not copy its absolute rate or local changes.
    base, quality = _pulse(onset)
    if base is not None and quality >= _MIN_GLOBAL_QUALITY:
        natural, _, _ = _meter(onset, base, None, power)
        if abs(bpm / natural - 2) < 0.04:
            return 2.0
        if abs(2 * bpm / natural - 1) < 0.02:
            return 0.5
    return 1.0


def _local_pulse(
    onset: FeatureArray, reference: float, grid: float | None, ac: FeatureArray | None = None
) -> float:
    """Reject third-attack aliases only where the local grid supports them."""
    rate, quality = _pulse(onset, ac)
    if rate is None or quality <= _MIN_LOCAL_QUALITY:
        return np.nan
    # Retain the global octave during moderate speed changes. Allow a
    # wider band here than for collapsing consecutive stable sections.
    if abs(rate * 2 / reference - 1) < 0.15:
        rate *= 2
    elif abs(rate / (2 * reference) - 1) < 0.15:
        rate /= 2
    if grid is None or abs(rate / reference - 1) < 0.04:
        return rate
    # Map a different division of the same rhythmic grid back to the
    # chosen beat. A genuine tempo change can still leave this grid.
    factors = (0.75, 4 / 3, 1.5, 2 / 3)
    factor = min(factors, key=lambda x: abs(rate * x - reference))
    if abs(rate * factor / reference - 1) >= 0.025:
        return rate
    t = np.arange(len(onset)) / (60 * FPS)
    windowed = (onset - onset.mean()) * np.hanning(len(onset))

    def evidence(bpm: float) -> float:
        return float(abs(np.sum(windowed * np.exp(-2j * np.pi * bpm * t))))

    if evidence(2 * grid) > 1.25 * max(evidence(rate), evidence(2 * rate)):
        return rate * factor
    return rate


def _correlations(
    segments: list[FeatureArray], width: int, compute: Compute | None
) -> list[FeatureArray | None]:
    # Edge windows have different lengths and keep the CPU path.
    result: list[FeatureArray | None] = [None] * len(segments)
    if compute is not None:
        full = [i for i, segment in enumerate(segments) if len(segment) == width]
        for start in range(0, len(full), 1024):
            indices = full[start : start + 1024]
            windows = np.stack([segments[i] for i in indices])
            ac = compute(windows - windows.mean(axis=1, keepdims=True), 0, 0.0)
            assert isinstance(ac, np.ndarray)
            for i, row in zip(indices, ac, strict=True):
                result[i] = row
    return result


def tempo(
    onset: FeatureArray,
    duration: float,
    settings: Settings,
    *,
    power: AudioArray | None = None,
    compute: Compute | None = None,
) -> tuple[Tempo, FeatureArray, WindowMode]:
    """Estimate global tempo, local beat periods and fallback usage.

    Parameters
    ----------
    onset : ndarray
        One onset strength per rhythm frame.
    duration : float
        Track length in seconds.
    settings : Settings
        Controls for sustained changes and optional preferred range or fixed BPM.
        A fixed rate has zero measured quality and no sections.
    power : ndarray, optional
        Band powers on the onset grid for comparing accent patterns.
    compute : callable, optional
        Device operation for groups of full-length tempo windows.

    Returns
    -------
    Tempo
        Overall BPM, evidence and any detected tempo sections.
    ndarray
        Seconds per beat for every rhythm frame. The fallback is 0.5 s.
    str
        Window mode for downstream energy measurements.
    """
    if settings.bpm is not None:
        manual = Tempo(average=settings.bpm, quality=0.0, changes=())
        return manual, np.full(len(onset), 60 / settings.bpm), "beats"
    base, quality = _pulse(onset)
    fallback = base is None or quality < _MIN_GLOBAL_QUALITY
    # Require at least ten seconds before accepting a second search on
    # positive band-energy changes. Keep the same global periodicity floor.
    if fallback and power is not None and duration >= 10:
        # Omit the lowest two bands here. Slow drift can dominate the
        # energy of integrated noise and create spurious low-band pulses.
        onset = _band_flux(power[:, 2:])
        base, quality = _pulse(onset)
    if base is None or quality < _MIN_GLOBAL_QUALITY:
        return Tempo(average=None, quality=0, changes=()), np.full(len(onset), 0.5), "seconds"
    if fallback:
        base, alternatives, _ = _meter(onset, base, settings.bpm_range, power)
        # Skip local step fitting on this substitute onset curve.
        return (
            Tempo(average=base, quality=quality, changes=(), alternatives=alternatives),
            np.full(len(onset), 60 / base),
            "beats",
        )
    pulses = _clock(onset, power, duration, onset)
    if pulses is None and power is not None:
        bass = _band_flux(power[:, :3])
        pulses = _clock(bass, power[:, :3], duration, onset)
    interrupted = _interrupted_pulse(onset, power) if pulses is None and power is not None else None
    if pulses is not None:
        # A phase fit across several consecutive beats needs less evidence
        # than overlapping autocorrelation windows. Explicit limits always win.
        settings = settings.model_copy(
            update={
                "tempo_seconds": settings.tempo_seconds or 3.0,
                "tempo_percent": settings.tempo_percent or 2.5,
            }
        )
    elif interrupted is None:
        pulses = _steady_pulses(onset, duration)
    direct_intervals = False
    if pulses is not None:
        times, rates, direct_intervals = pulses
        measured = round(float(np.median(rates)), 2)
        base, alternatives, _ = _meter(onset, measured, settings.bpm_range, power)
        # A preferred octave changes the catalog choice for a steady clock.
        # Applying it to both sides of an isolated octave jump could turn
        # 80 -> 160 into 160 -> 320. Keep the measured intervals in that case.
        scale = base / measured
        if direct_intervals and scale != 1.0:
            if _octave_jump(rates) or rates.min() * scale < 30 or rates.max() * scale > 300:
                alternatives = (base, *(v for v in alternatives if v != measured))
                base = measured
                scale = 1.0
        rates = rates * scale
        valid = np.ones(len(times), dtype=bool)
    else:
        base = interrupted or base
        base, alternatives, grid = _meter(onset, base, settings.bpm_range, power)
        times = np.arange(0, duration, _OBSERVATION_SECONDS)
        # Re-evaluate the pulse once per half second and carry each estimate forward.
        segments: list[FeatureArray] = []
        radius = round(min(3.0, max(1.5, (settings.tempo_seconds or 8.0) * 0.35)) * FPS)
        for t in times[::2]:
            center = round(t * FPS)
            segment = onset[max(0, center - radius) : center + radius]
            segments.append(segment)
        correlations = _correlations(segments, 2 * radius, compute)
        local = [
            _local_pulse(segment, base, grid, ac)
            for segment, ac in zip(segments, correlations, strict=True)
        ]
        rates = np.repeat(local, 2)[: len(times)]
        valid = np.isfinite(rates)
        if valid.any():
            rates = np.interp(times, times[valid], rates[valid])
            rates = ndimage.median_filter(rates, size=7, mode="nearest")
            # Avoid accumulating tempo changes across protracted unmetered passages.
            valid = ndimage.maximum_filter1d(valid, 5)
    sections = tempo_sections(
        times[valid], rates[valid], duration, settings, direct_intervals=direct_intervals
    )
    periods = np.full(len(onset), 60 / base)
    if sections:
        contributions: list[float] = []
        for section in sections:
            if section.bpm is None:
                raise ValueError("A detected tempo section must have a BPM estimate.")
            contributions.append(section.bpm * (section.end_s - section.start_s))
            periods[round(section.start_s * FPS) : round(section.end_s * FPS)] = 60 / section.bpm
        base = round(sum(contributions) / duration, 2)
    coherence = float(np.mean(valid & (abs(rates / base - 1) <= 0.04)))
    quality = _pulse_quality(onset, base, quality, coherence)
    mode: WindowMode = "beats"
    if not valid.all():
        bad = np.repeat(~valid, FPS // 4)
        periods[: min(len(bad), len(periods))][bad[: len(periods)]] = 0.5
        mode = "mixed" if valid.any() else "seconds"
    return (
        Tempo(average=base, quality=quality, changes=sections, alternatives=alternatives),
        periods,
        mode,
    )
