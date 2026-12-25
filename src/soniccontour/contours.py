# SPDX-License-Identifier: GPL-3.0-only
"""Long-term movement in one-second energy and rhythmic observations."""

from collections.abc import Iterator

import numpy as np
from scipy import ndimage

from .audio import FPS, FeatureArray
from .models import EnergyTrend, Settings, Tempo, TempoPoint, TempoRamp, TempoSection

# A moving comparison spanning four seconds rejects single-frame jitter.
_RADIUS = 2
# Bridge a brief pause in the slope, never a reversal lasting several seconds.
_GAP = 3


def _runs(values: FeatureArray, slope: float, minimum: float) -> Iterator[tuple[int, int]]:
    """Locate distributed movement, rejecting isolated jumps and brief bumps."""
    diff = values[2 * _RADIUS :] - values[: -2 * _RADIUS]
    runs: list[tuple[int, int]] = []
    for sign in (-1, 1):
        active = np.flatnonzero(sign * diff > slope) + _RADIUS
        for group in np.split(active, np.flatnonzero(np.diff(active) > _GAP + 1) + 1):
            if len(group) < 2:
                continue
            start, end = int(group[0]), int(group[-1])
            if end - start < minimum or len(group) < 0.65 * (end - start):
                continue
            # Progress must be spread across the interval, not concentrated
            # in one strong step surrounded by a nearly flat plateau.
            segment = sign * values[start : end + 1]
            gain = segment[-1] - segment[0]
            if gain <= 0 or np.abs(np.diff(segment)).sum() > 1.45 * gain:
                continue
            cuts = np.linspace(0, len(segment) - 1, 4, dtype=int)
            if np.min(np.diff(segment[cuts])) < 0.08 * gain:
                continue
            if np.max(np.diff(segment)) > 0.30 * gain:
                continue
            runs.append((start, end))
    last = -1
    for start, end in sorted(runs):
        if start >= last:
            yield start, end
            last = end


def energy_trends(level: FeatureArray) -> tuple[EnergyTrend, ...]:
    """Summarize gradual intensity movement independently of display spacing.

    Parameters
    ----------
    level : ndarray
        Calibrated energy on the full rhythm grid.

    Returns
    -------
    tuple of EnergyTrend
        Rises and falls spanning at least 20 seconds and two energy levels.
    """
    count = len(level) // FPS
    if count < 20:
        return ()
    seconds = np.median(level[: count * FPS].reshape(count, FPS), axis=1)
    smooth = ndimage.median_filter(seconds, 7, mode="nearest")
    # Require a change of 0.07 levels across a four-second neighborhood.
    result: list[EnergyTrend] = []
    for a, b in _runs(smooth, 0.07, 20):
        before, after = round(float(smooth[a]), 3), round(float(smooth[b]), 3)
        delta = round(after - before, 3)
        if abs(delta) >= 2:
            result.append(
                EnergyTrend(
                    kind="trend",
                    start_s=a + 0.5,
                    end_s=b + 0.5,
                    duration_s=b - a,
                    before=before,
                    after=after,
                    delta=delta,
                    direction="up" if delta > 0 else "down",
                )
            )
    return tuple(result)


def _spectra(onset: FeatureArray) -> FeatureArray:
    """One spectrum per second, centered on seconds 3, 4, ..."""
    # Six-second Hann windows. Zero-pad to a one-cycle-per-minute grid.
    width = 6 * FPS
    window = np.hanning(width)
    rows: list[FeatureArray] = []
    for start in range(0, len(onset) - width + 1, FPS):
        data = onset[start : start + width]
        rows.append(np.abs(np.fft.rfft((data - data.mean()) * window, n=60 * FPS)))
    return np.vstack(rows)


def _follow(spectra: FeatureArray, anchor: int, bpm: float) -> tuple[FeatureArray, FeatureArray]:
    """Follow a recurring subdivision forward and backward from a stable beat."""
    local = np.median(spectra[max(0, anchor - 8) : anchor + 9], axis=0)
    # Choose the clearest of the beat, eighths or sixteenths.
    multiple = max((1, 2, 4), key=lambda m: float(local[round(bpm * m)]))
    rates = np.zeros(len(spectra))
    support = np.zeros(len(spectra))
    for direction in (-1, 1):
        previous = bpm * multiple
        stop = -1 if direction < 0 else len(spectra)
        for i in range(anchor, stop, direction):
            row = spectra[i]
            # Limit instantaneous motion to 4% per second. Reinforce a weak
            # fundamental with the second and third harmonics.
            lo = max(round(previous * 0.96), 24 * multiple)
            hi = min(round(previous * 1.04), 240 * multiple)
            bins = np.arange(lo, hi + 1)
            scores = row[bins] + 0.55 * row[2 * bins] + 0.5 * row[3 * bins]
            index = int(scores.argmax())
            previous = float(bins[index])
            # Fit a parabola only to interior peaks. The boundary bins
            # lack a neighbor inside the allowed motion range.
            if 0 < index < len(scores) - 1:
                left, center, right = scores[index - 1 : index + 2]
                previous += float(0.5 * (right - left) / max(1e-12, 2 * center - left - right))
            rates[i] = previous / multiple
            support[i] = scores[index] / max(1e-8, float(row[24:960].max()))
    return ndimage.median_filter(rates, 5, mode="nearest"), support


def _anchor(spectra: FeatureArray, stable: TempoSection, bpm: float) -> int:
    """Choose a supported beat inside a section that may include a ramp."""
    # The step detector can include a long buildup in its main section.
    # Prefer 13 consecutive seconds with strong recurring accents at the
    # section rate or one of its binary subdivisions.
    left = max(0, round(stable.start_s) - 3)
    right = min(len(spectra), round(stable.end_s) - 3)
    if right - left < 13:
        return min(len(spectra) - 1, max(0, (left + right) // 2))
    candidates = spectra[left:right]
    bins = [round(bpm * m) for m in (1, 2, 4)]
    strength = np.sum(candidates[:, bins], axis=1)
    score = ndimage.uniform_filter1d(strength, 13, mode="constant")
    return left + int(score.argmax())


def _ramps(onset: FeatureArray, tempo: Tempo, settings: Settings) -> tuple[TempoRamp, ...]:
    """Require coherent motion across several independent spectral windows."""
    if len(onset) < 20 * FPS or tempo.average is None or settings.bpm is not None:
        return ()
    if tempo.changes:
        stable = max(tempo.changes, key=lambda s: s.end_s - s.start_s)
        bpm = stable.bpm
    else:
        stable = None
        bpm = tempo.average
    if bpm is None or not 30 <= bpm <= 240:
        return ()
    spectra = _spectra(onset)
    anchor = _anchor(spectra, stable, bpm) if stable else len(spectra) // 2
    rates, support = _follow(spectra, anchor, bpm)
    ramps: list[TempoRamp] = []
    # Logarithmic differences put all rates on the same percent scale.
    minimum = max(10, settings.tempo_seconds or 8.0)
    for a, b in _runs(np.log(rates), 0.008, minimum):
        if abs(rates[b] / rates[a] - 1) * 100 < (settings.tempo_percent or 5.0):
            continue
        if np.mean(support[a : b + 1] >= 0.70) < 0.80:
            continue
        confirmed = a, b
        # Treat differences below 0.12 BPM as interpolation jitter.
        # Extend to the actual edge when the centered difference missed
        # part of a gradual onset. Keep disjoint intervals at reversals.
        direction = np.sign(rates[b] - rates[a])
        limit = int(ramps[-1].end_s) - 3 if ramps else 0
        a = max(a, limit)
        begin = max(limit, a - _RADIUS)
        while a > begin and direction * (rates[a] - rates[a - 1]) > 0.12:
            a -= 1
        finish = min(len(rates) - 1, b + _RADIUS)
        while b < finish and direction * (rates[b + 1] - rates[b]) > 0.12:
            b += 1
        # A centered slope also responds on the flat side of a boundary.
        # Remove that padding without moving the endpoint rates or shortening
        # a confirmed ramp below the configured duration.
        if b - a - 1 >= minimum and abs(rates[b - 1] - rates[b]) < 0.12:
            b -= 1
        # A one-second plateau can also be the quantized start of a slow
        # curve. Trim only if the next two observations move consecutively.
        if (
            b - a - 1 >= minimum
            and abs(rates[a + 1] - rates[a]) < 0.12
            and direction * (rates[a + 2] - rates[a + 1]) > 0
            and direction * (rates[a + 3] - rates[a + 2]) > 0
        ):
            a += 1
        # Both endpoints count towards support. Removing well-supported
        # plateau samples can expose too many weak observations inside.
        if np.mean(support[a : b + 1] >= 0.70) < 0.80:
            a, b = confirmed
            if a < limit:
                continue
        # Harmonic reinforcement can exceed unity. For short runs require
        # a strong ridge and small variation in the one-second increments.
        motion = np.diff(rates[a : b + 1])
        strong = np.mean(support[a : b + 1]) >= 1.1
        if b - a < 15 and (not strong or np.std(motion) > 0.60 * abs(motion.mean())):
            continue
        left_rate, right_rate = rates[a], rates[b]
        # Compare the first third with linear progress (one third). A
        # slow onset can fall below the slope gate. Extend only when motion
        # is visible above sub-bin jitter in the two preceding seconds.
        if strong and b - a >= minimum + 2:
            slope = abs(right_rate - left_rate) / (b - a)
            curved = abs(rates[a + (b - a) // 3] - rates[a]) < 0.21 * abs(right_rate - left_rate)
            if (
                curved
                and a >= limit + 2
                and 0.08 < direction * (rates[a] - rates[a - 2]) < slope
                and abs(rates[a + 2] - rates[a]) < slope
            ):
                a -= 2
                left_rate = rates[a]
            elif abs(rates[a + 1] - rates[a]) < slope * 0.35:
                a += 1
            if (
                abs(rates[b] - rates[b - 1]) < slope * 0.5
                or curved
                and abs(rates[b - 1] - rates[b - 2]) > slope
            ):
                b -= 1
            if np.mean(support[a : b + 1] >= 0.70) < 0.80:
                a, b = confirmed
                left_rate, right_rate = rates[a], rates[b]
        if (
            b - a < minimum
            or a < limit
            or abs(round(float(right_rate), 2) / round(float(left_rate), 2) - 1) * 100
            < (settings.tempo_percent or 5.0)
        ):
            continue
        points = tuple(
            TempoPoint(
                time=i + 3,
                bpm=round(float(left_rate if i == a else right_rate if i == b else rates[i]), 2),
            )
            for i in range(a, b + 1)
        )
        ramps.append(
            TempoRamp(
                kind="ramp",
                start_s=a + 3,
                end_s=b + 3,
                points=points,
                direction="up" if right_rate > left_rate else "down",
            )
        )
    return tuple(ramps)


def _alternatives(tempo: Tempo, main: float | None) -> tuple[float, ...]:
    """Exclude the final catalog rate, including sub-bin refinements."""
    return tuple(
        value for value in tempo.alternatives if main is None or abs(value / main - 1) > 0.02
    )


def tempo_contour(onset: FeatureArray, tempo: Tempo, duration: float, settings: Settings) -> Tempo:
    """Refine the public tempo timeline without feeding it back into energy.

    Parameters
    ----------
    onset : ndarray
        Rhythmic attack strengths on the rhythm grid.
    tempo : Tempo
        Original pulse and candidate step sections.
    duration : float
        Recording length in seconds.
    settings : Settings
        Fixed tempo override and change thresholds.

    Returns
    -------
    Tempo
        Stable sections, any retained steps and sampled tempo ramps.
    """
    # Without a section anchor, weak periodicity can lock onto a spurious ridge.
    ramps = _ramps(onset, tempo, settings) if tempo.quality >= 0.16 or tempo.changes else ()
    if not ramps:
        main = (
            max(tempo.changes, key=lambda section: section.end_s - section.start_s).bpm
            if tempo.changes
            else tempo.average
        )
        return tempo.model_copy(
            update={"ramps": (), "main": main, "alternatives": _alternatives(tempo, main)}
        )
    sections: list[TempoSection] = []
    total = 0.0
    for ramp in ramps:
        for x, y in zip(ramp.points, ramp.points[1:], strict=False):
            total += (y.time - x.time) * (x.bpm + y.bpm) / 2
    for i in range(len(ramps) + 1):
        left = ramps[i - 1] if i else None
        right = ramps[i] if i < len(ramps) else None
        start = left.end_s if left else 0.0
        end = right.start_s if right else duration
        if end <= start:
            continue
        # Hold the adjacent ramp endpoint across a quiet intro or tail.
        # Keep independently confirmed steps inside the stable region.
        reference = left.points[-1].bpm if left else ramps[0].points[0].bpm
        cuts = [start]
        for section in tempo.changes[1:]:
            if section.start_s - cuts[-1] >= (
                settings.tempo_seconds or 8.0
            ) and end - section.start_s >= (settings.tempo_seconds or 8.0):
                cuts.append(section.start_s)
        cuts.append(end)
        for a, b in zip(cuts, cuts[1:], strict=False):
            rate = reference
            if len(cuts) > 2:
                mid = (a + b) / 2
                for section in tempo.changes:
                    if section.start_s <= mid < section.end_s and section.bpm:
                        rate = section.bpm
                        break
                if left and a == start:
                    rate = left.points[-1].bpm
                if right and b == end:
                    rate = right.points[0].bpm
            sections.append(
                TempoSection(start_s=a, end_s=b, bpm=rate, kind="stable" if a == start else "step")
            )
            total += (b - a) * rate
    main = max(sections, key=lambda s: s.end_s - s.start_s).bpm if sections else tempo.average
    return Tempo(
        average=round(total / duration, 2),
        quality=tempo.quality,
        changes=tuple(sections),
        alternatives=_alternatives(tempo, main),
        ramps=ramps,
        main=main,
    )
