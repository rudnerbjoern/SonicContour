# SPDX-License-Identifier: GPL-3.0-only
"""Source-time energy contours and multi-scale change detection."""

from dataclasses import dataclass, replace
from math import isfinite

import numpy as np
from scipy import ndimage, signal

from .audio import CHROMA_FPS, FPS, AudioArray, FeatureArray
from .contours import energy_trends
from .models import Change, Energy, FlowPoint, Settings, relative
from .tempo import WindowMode

# A transition is represented by two frame indices and two absolute levels.
# Preserve NumPy peak indices through the ramp duration calculation. Python
# and NumPy round decimal half-ties differently in the reported rate.
type _Frame = int | np.intp
type _Transition = tuple[_Frame, _Frame, float, float]
type _Plateaus = tuple[slice, slice]

# Favor changes on short scales without losing context on longer ones.
_CONTRAST_WEIGHTS = ((1, 0.32), (4, 0.30), (8, 0.19), (16, 0.12), (32, 0.07))
_FAST_WINDOW_S = 0.08
# Allow only accumulated floating-point error when comparing beat counts.
_BEAT_EPSILON = 1e-8
_MIN_PLATEAU_FRACTION = 0.64
_MIN_RELATIVE_SPAN = 3.0
_GLOBAL_PERCENTILE = 60
# Limit a single second's influence to 0.6 levels while retaining short drops.
_PEAK_SECONDS = 15
# Fixed across sessions and batches so the sorting score is comparable between files.
_REFERENCE_LUFS = -8.742
_COMPENSATION = 0.35


def _window(x: FeatureArray, frames: FeatureArray) -> FeatureArray:
    """Variable-width moving average, with partial windows at file boundaries."""
    pos = np.arange(len(x))
    half = np.maximum(1, np.rint(frames / 2).astype(int))
    left, right = np.maximum(0, pos - half), np.minimum(len(x), pos + half + 1)
    integral = np.cumsum(x, axis=0, dtype=float)
    integral = np.concatenate((np.zeros_like(integral[:1]), integral))
    count = right - left
    return (integral[right] - integral[left]) / (count if x.ndim == 1 else count[:, None])


def feature_columns(power: AudioArray, onset: FeatureArray, chroma: FeatureArray) -> FeatureArray:
    """Collect per-frame terms before averaging over the local acoustic windows."""
    # Fixed dB reference for inter-track comparisons. Compress sub-band ratios
    # to avoid magnifying a near-zero noise floor during quiet passages.
    full = power.sum(axis=1)
    low = power[:, :2].sum(axis=1)
    kick = np.maximum(0, np.diff(np.log1p(150 * low), prepend=0))
    entropy = np.asarray(
        -(chroma * np.log2(np.maximum(1e-8, chroma))).sum(axis=1) / np.log2(12), dtype=np.float64
    )
    density = np.interp(np.arange(len(power)) / FPS, np.arange(len(chroma)) / CHROMA_FPS, entropy)
    return np.asarray(
        np.column_stack(
            (
                full,
                power[:, 0],
                low,
                power[:, 5:].sum(axis=1),
                np.minimum(kick, 1),
                onset,
                density,
                np.sqrt(full),
            )
        ),
        dtype=np.float64,
    )


@dataclass(frozen=True, slots=True, eq=False)
class WindowTerms:
    """Separate the weighted terms so a comparison can reuse the same measurements."""

    loud_db: FeatureArray
    sub: FeatureArray
    bass: FeatureArray
    high: FeatureArray
    dynamics: FeatureArray
    harmony: FeatureArray
    onset: FeatureArray
    kick: FeatureArray

    def with_gain(self, gain_db: float) -> "WindowTerms":
        """Offset the absolute term before clipping, leaving the power floor silent."""
        if gain_db == 0:
            return self
        db = self.loud_db
        return replace(self, loud_db=np.where(db <= -100, db, db + gain_db))

    def activity(self) -> FeatureArray:
        return np.clip((self.onset + self.kick) * 100, 0, 100)

    def score(self) -> tuple[FeatureArray, FeatureArray]:
        activity = self.activity()
        level = (
            5.8
            + 0.25 * (self.loud_db + 13)
            + self.sub
            + self.bass
            + self.high
            + self.dynamics
            + self.harmony
            + 0.018 * activity
        )
        # Leave headroom for exceptionally dense tracks. The same affine
        # scaling applies to quiet and loud recordings, including transitions.
        return np.clip(1 + 0.81 * (level - 1), 1, 10), activity


def window_terms(features: FeatureArray, width: FeatureArray) -> WindowTerms:
    """Measure absolute dB, weighted spectral shares and unclipped activity terms."""
    total, sub, bass, high, attacks, flux, harmony, amp = _window(features, width).T
    total = np.maximum(total, 1e-10)

    def band(value: FeatureArray) -> FeatureArray:
        return 10 * np.log10(np.clip(value / total, 0.002, 1))

    # Fixed calibration relative to -13 dB total, -6 dB sub, -3 dB bass
    # and -10 dB high-frequency share. The remaining terms are unitless.
    return WindowTerms(
        10 * np.log10(total),
        0.09 * (band(sub) + 6),
        0.085 * (band(bass) + 3),
        0.05 * (band(high) + 10),
        0.7 * np.clip(1 - amp / np.sqrt(total), 0, 1),
        0.35 * (harmony - 0.5),
        flux * 1.35,
        attacks * 2.5,
    )


def _track_level(levels: FeatureArray) -> float:
    return round(_calibrate(float(np.percentile(levels, _GLOBAL_PERCENTILE))), 2)


def _features(
    power: AudioArray,
    onset: FeatureArray,
    chroma: FeatureArray,
    frames: FeatureArray,
    integrated_lufs: float | None,
) -> tuple[FeatureArray, FeatureArray, FeatureArray, FeatureArray, float]:
    """Share long-window measurements between the original and sorting scores."""
    features = feature_columns(power, onset, chroma)
    one, activity = window_terms(features, frames).score()
    long = window_terms(features, frames * 4)
    four, smooth_activity = long.score()
    normalized = four
    if integrated_lufs is not None and isfinite(integrated_lufs):
        gain_db = _COMPENSATION * (_REFERENCE_LUFS - integrated_lufs)
        normalized, _ = long.with_gain(gain_db).score()
    fast, _ = window_terms(features, np.full(len(frames), FPS * _FAST_WINDOW_S)).score()
    return one, four, fast, 0.55 * activity + 0.45 * smooth_activity, _track_level(normalized)


def _contrast(y: FeatureArray, frames: FeatureArray) -> FeatureArray:
    """Right minus left mean at every possible transition, with local tempo."""
    running = np.r_[0.0, np.cumsum(y)]
    k = np.arange(len(y))
    width = np.maximum(1, np.rint(frames).astype(int))
    left = np.maximum(0, k - width)
    right = np.minimum(len(y), k + width)
    return (running[right] - running[k]) / (right - k) - (running[k] - running[left]) / np.maximum(
        1, k - left
    )


def _short_ramp(
    fast: FeatureArray, lo: _Frame, hi: _Frame, center: int, beat: float, sign: int, diff: float
) -> tuple[int, int] | None:
    """Check the 80 ms contour for a short fade obscured by beat averaging."""
    segment = np.diff(fast[lo : hi + 1])
    start = max(0, center - 2 * beat)
    end = min(len(segment), center + 2 * beat)
    samples = ndimage.median_filter(segment[int(start) : int(end)], 7)
    if len(samples) < 30:
        return None
    before, after = np.median(samples[:8]), np.median(samples[-8:])
    if (after - before) * sign < 0.65 * abs(diff):
        return None
    shape = (samples - before) / (after - before)
    crossings = np.flatnonzero(shape >= 0.5)
    if not len(crossings):
        return None
    mid = int(crossings[0])
    pre = np.flatnonzero(shape[:mid] <= 0.1)
    post = np.flatnonzero(shape[mid:] >= 0.9)
    if not len(pre) or not len(post):
        return None
    left, right = int(pre[-1]), mid + int(post[0])
    length = right - left
    expected = np.clip(0.1 + 0.8 * (np.arange(len(samples)) - left) / length, 0, 1)
    if length < 0.18 * FPS or np.mean(abs(expected - shape)) >= 0.10:
        return None
    extension = round(length / 8)
    return int(lo + start + max(0, left - extension)), int(
        lo + start + min(len(samples) - 1, right + extension)
    )


def _transition(
    y: FeatureArray, fast: FeatureArray, lo: _Frame, k: _Frame, hi: _Frame, beat: float, sign: int
) -> tuple[_Transition, _Plateaus] | None:
    """Fit either a ramp or a sharp edge between neighboring plateaus."""
    # Fit the middle of the rise/fall using the local plateaus. With a clear
    # short edge, use the fast signal for timing instead of the beat average.
    # Retain exact source intervals for projecting scores after detection.
    left = slice(lo, lo + max(1, int(0.65 * int(k - lo))))
    right = slice(hi - max(1, int(0.65 * int(hi - k))), hi)
    before = np.median(y[left])
    after = np.median(y[right])
    diff = after - before
    if diff * sign < 0.05:
        return None
    curve = (y[lo:hi] - before) / diff
    smooth = ndimage.gaussian_filter1d(curve, max(1, beat * 0.12))
    crossings = np.flatnonzero((smooth[1:] >= 0.5) & (smooth[:-1] < 0.5)) + 1
    if not len(crossings):
        return None
    center = int(crossings[np.argmin(abs(crossings + lo - k))])
    low = np.flatnonzero(smooth[:center] <= 0.10)
    high = np.flatnonzero(smooth[center:] >= 0.90)
    a = int(low[-1]) if len(low) else 0
    b = center + int(high[0]) if len(high) else hi - lo - 1
    if b - a > beat * 1.45:
        # Extend the 10–90 % crossing interval to estimate the full ramp.
        extension = round((b - a) / 8)
        start = lo + max(0, a - extension)
        end = lo + min(hi - lo - 1, b + extension)
        error = np.mean(
            abs(
                np.clip(smooth, -0.25, 1.25)
                - np.clip((np.arange(lo, hi) - start) / (end - start), 0, 1)
            )
        )
        if error > 0.22:
            return None
    else:
        pos = lo + center
        radius = max(3, round(beat * 0.7))
        indices = np.arange(max(radius, pos - radius), min(len(y) - radius, pos + radius + 1))
        if not len(indices):
            return None

        def step_score(h: int) -> FeatureArray:
            return (fast[indices + h] - 2 * fast[indices] + fast[indices - h]) / h

        jump = sign * (step_score(radius) + step_score(max(1, radius // 3)))
        start = end = int(indices[np.argmax(jump)])
        ramp = _short_ramp(fast, lo, hi, center, beat, sign, float(diff))
        if ramp is not None:
            start, end = ramp
    return (start, end, round(float(before), 3), round(float(after), 3)), (left, right)


def _refine_edge(edge: int, sign: int, power: AudioArray) -> int:
    """Locate a sharp cut on unsmoothed band power, before dB compression."""
    i = np.arange(max(3, edge - 9), min(len(power) - 3, edge + 10))
    if not len(i):
        return edge
    # Compare 60 ms across each proposed cut. Use full and bass power so a
    # bass dropout is visible even under a continuing vocal.
    bands = power[i + 3] - power[i - 3]
    score = sign * (bands.sum(axis=1) + bands[:, :2].sum(axis=1))
    if score.max() <= 0:
        return edge
    best = i[score >= 0.95 * score.max()]
    return int(round(np.median(best)))


def _bass_cut(power: AudioArray, a: int, b: int, sign: int) -> int | None:
    """Resolve a strong instantaneous bass cut hidden by the beat average."""
    i = np.arange(max(a - 10, 20), min(b + 11, len(power) - 20))
    if not len(i):
        return None
    bass = power[i[0] - 20 : i[-1] + 21, :2].sum(axis=1)
    db = 10 * np.log10(1e-8 + ndimage.uniform_filter1d(bass, 7))
    k = np.arange(20, len(db) - 20)
    jump = sign * (db[k + 4] - db[k - 4])
    idx = jump.argmax()
    if jump[idx] < 12:
        return None
    pos = k[idx]
    distance = sign * (np.median(db[pos + 4 : pos + 20]) - np.median(db[pos - 20 : pos - 4]))
    if distance >= 10 and abs(db[pos + 4] - db[pos - 4]) >= 0.75 * distance:
        return int(i[idx])
    return None


def _peak_positions(y: FeatureArray, frames: FeatureArray) -> list[tuple[np.intp, int]]:
    """Find rises and falls independently so short reversals survive."""
    signed = np.zeros_like(y)
    for beats, weight in _CONTRAST_WEIGHTS:
        signed = signed + weight * _contrast(y, frames * beats)
    signed[: round(frames[0] * 0.6)] = 0
    signed[-round(frames[-1] * 0.6) :] = 0
    peaks: list[tuple[np.intp, int]] = []
    for sign in (-1, 1):
        ids, _ = signal.find_peaks(sign * signed, prominence=0.12, height=0.15)
        for k in ids:
            if peaks and k - peaks[-1][0] < frames[k] * 1.6 and peaks[-1][1] == sign:
                if abs(signed[k]) > abs(signed[peaks[-1][0]]):
                    peaks[-1] = (k, sign)
            else:
                peaks.append((k, sign))
    return sorted(peaks)


def _candidates(
    y: FeatureArray,
    fast_level: FeatureArray,
    frames: FeatureArray,
    power: AudioArray | None,
) -> list[tuple[_Transition, _Plateaus]]:
    """Keep smaller reversals for measuring the duration of larger changes."""
    peaks = _peak_positions(y, frames)
    integral = np.r_[0.0, np.cumsum(fast_level)]
    candidates: list[tuple[_Transition, _Plateaus]] = []
    for i, (k, sign) in enumerate(peaks):
        beat = frames[k]
        reach = round(beat * 14)
        lo = max(0, k - reach, (peaks[i - 1][0] + k) // 2 if i else 0)
        hi = min(len(y), k + reach, (peaks[i + 1][0] + k) // 2 if i + 1 < len(peaks) else len(y))
        if min(k - lo, hi - k) < beat * 0.42:
            continue
        fit = _transition(y, integral, lo, k, hi, beat, sign)
        if fit is not None:
            change, plateaus = fit
            if power is not None:
                a, b, before, after = change
                edge = a if a == b else None
                if 0 < b - a <= 3 * beat and abs(after - before) >= 2:
                    edge = _bass_cut(power, int(a), int(b), sign)
                if edge is not None:
                    edge = _refine_edge(int(edge), sign, power)
                    change = (edge, edge, before, after)
            candidates.append((change, plateaus))

    return candidates


def detect_changes(
    level: FeatureArray,
    fast_level: FeatureArray,
    frames: FeatureArray,
    duration: float,
    settings: Settings,
    power: AudioArray | None = None,
    *,
    beat_frames: FeatureArray | None = None,
) -> tuple[Change, ...]:
    """Locate and classify level changes independently of the output grid.

    Parameters
    ----------
    level, fast_level : ndarray
        One-beat and short-window level contours on the rhythm grid.
    frames : ndarray
        Local frames per analysis window, one value per rhythm frame.
    duration : float
        Decoded duration in seconds.
    settings : Settings
        Effect duration, persistence and magnitude thresholds.
    power : ndarray, optional
        Unsmoothed band powers for the final edge refinement.
    beat_frames : ndarray, optional
        Frames per reported beat for duration and persistence checks.
        Defaults to one beat per analysis window.

    Returns
    -------
    tuple of Change
        Transitions in source seconds ordered by start time.
    """
    return tuple(
        event
        for event, _ in _detect(level, fast_level, frames, duration, settings, power, beat_frames)
    )


def _detect(
    level: FeatureArray,
    fast_level: FeatureArray,
    frames: FeatureArray,
    duration: float,
    settings: Settings,
    power: AudioArray | None,
    beat_frames: FeatureArray | None,
) -> tuple[tuple[Change, _Plateaus], ...]:
    """Keep accepted measurements with the regions used to estimate their endpoints."""
    if len(level) < FPS // 2:
        return ()
    y = ndimage.gaussian_filter1d(level, 3)
    candidates = _candidates(y, fast_level, frames, power)
    events: list[tuple[Change, _Plateaus]] = []
    # Measure how long a change survives until a reversal. Reject BOTH edges
    # of a transient shorter than the minimum duration.
    # Search for stable plateaus on the acoustic window grid. Apply explicit
    # duration thresholds on the reported beat grid, including double time.
    window_clock = np.asarray(np.r_[0.0, np.cumsum(1 / frames)], dtype=np.float64)
    if beat_frames is None:
        beat_frames = frames
        beat_clock = window_clock
    else:
        beat_clock = np.asarray(np.r_[0.0, np.cumsum(1 / beat_frames)], dtype=np.float64)
    # The final frame can cover a fraction of a beat up to the decoded end.
    final_beat = beat_clock[-2] + (duration * FPS - (len(y) - 1)) / beat_frames[-1]
    for i, ((a, b, before, after), plateaus) in enumerate(candidates):
        if abs(after - before) < settings.min_change - 1e-8:
            continue
        if events and events[-1][0].end_s > a / FPS:
            continue
        delta = round(after - before, 3)
        sign = np.sign(delta)
        midpoint = (before + after) / 2
        # A nearby reverse edge defines the effective hold more accurately than
        # threshold crossings on the smoothed curve.
        end = len(y)
        for (c, _, prev, nxt), _ in candidates[i + 1 :]:
            if (nxt - midpoint) * sign <= 0 and (nxt - prev) * sign < 0:
                end = c
                break
        if i:
            (_, last_end, prev, nxt), _ = candidates[i - 1]
            if (
                (nxt - prev) * sign < 0
                and (prev - midpoint) * sign >= 0
                and beat_clock[a] - beat_clock[last_end] < settings.min_beats - _BEAT_EPSILON
            ):
                continue
        # Check the curve too, in case no return edge was resolved.
        anchor = int(window_clock.searchsorted(float(window_clock[b]) + settings.min_beats))
        # Ignore the margins where the one-beat window still mixes both sides.
        margin = min(round(frames[b] * 0.3), (min(end, anchor) - b) // 4)
        after_window = y[b + margin : min(end, anchor) - margin]
        if (
            not len(after_window)
            or np.mean((after_window - midpoint) * sign > 0) < _MIN_PLATEAU_FRACTION
        ):
            continue
        # An isolated impulse can have only one detectable edge. Require a
        # preceding plateau too, otherwise its recovery looks like a new level.
        prior = int(window_clock.searchsorted(float(window_clock[a]) - settings.min_beats))
        margin = min(round(frames[a] * 0.3), (a - prior) // 4)
        before_window = y[prior + margin : a - margin]
        if (
            not len(before_window)
            or np.mean((before_window - midpoint) * sign < 0) < _MIN_PLATEAU_FRACTION
        ):
            continue
        end_beat = final_beat if end == len(y) else beat_clock[end]
        end_s = duration if end == len(y) else end / FPS
        held = end_beat - beat_clock[b]
        if held < settings.min_beats - _BEAT_EPSILON:
            continue
        width = (b - a) / FPS
        event = Change(
            time=(a + b) / (2 * FPS),
            start_s=a / FPS,
            end_s=b / FPS,
            duration_s=width,
            effect_s=round(end_s - b / FPS, 3),
            before=before,
            after=after,
            delta=delta,
            direction="up" if delta > 0 else "down",
            kind="ramp" if width else "step",
            persistent=bool(held >= settings.persistent_beats - _BEAT_EPSILON),
            rate_per_s=round(delta / width, 3) if width else None,
        )
        events.append((event, plateaus))
    return tuple(events)


def _calibrate(level: float) -> float:
    # Preserve the shared detector scale through level 6. The upper segment
    # maps 8 to 9.4 and reaches 10 near 8.35, without normalizing per track.
    return min(10.0, level + 0.7 * max(0.0, level - 6.0))


def _project_change(
    event: Change, center: float, span: float, plateaus: _Plateaus, adjusted: FeatureArray | None
) -> Change:
    before, after = event.before, event.after
    if adjusted is not None:
        before = round(float(np.median(adjusted[plateaus[0]])), 3)
        after = round(float(np.median(adjusted[plateaus[1]])), 3)
    before = round(_calibrate(before), 3)
    after = round(_calibrate(after), 3)
    delta = round(after - before, 3)
    # Preserve the direction and time of a detected change even if both
    # endpoints reach the ceiling. Lighting filters out zero-stage changes.
    return event.model_copy(
        update={
            "before": before,
            "after": after,
            "relative_before": relative(event.before, center, span),
            "relative_after": relative(event.after, center, span),
            "delta": delta,
            "rate_per_s": round(delta / event.duration_s, 3) if event.duration_s else None,
        }
    )


def energy(
    power: AudioArray,
    onset: FeatureArray,
    chroma: FeatureArray,
    periods: FeatureArray,
    mode: WindowMode,
    duration: float,
    settings: Settings,
    *,
    window_beats: float = 1.0,
) -> Energy:
    """Summarize an energy contour and detect transitions before sampling it.

    Parameters
    ----------
    power, onset : ndarray
        Band power and attack strength at the rhythm frame rate.
    chroma : ndarray
        Pitch-class distributions at the tonal frame rate.
    periods : ndarray
        Seconds per beat at each rhythm frame.
    mode : str
        Source of the local periods, including fallback usage.
    duration : float
        Track length in seconds.
    settings : Settings
        Display interval and event thresholds.
    window_beats : float, default 1
        Number of reported beats per measurement window.

    Returns
    -------
    Energy
        Absolute levels in 1–10, relative intensity and activity in 0–100,
        and transitions with original file times in seconds.
    """
    windows = energy_windows(power, onset, chroma, periods, mode, window_beats)
    return summarize(power, windows, duration, settings)


@dataclass(frozen=True, slots=True, eq=False)
class EnergyWindows:
    """Beat-dependent measurements shared by threshold and spacing changes."""

    frames: FeatureArray
    beat_frames: FeatureArray | None
    mode: WindowMode
    beats: float
    one: FeatureArray
    four: FeatureArray
    fast: FeatureArray
    activity: FeatureArray
    normalized_level: float


def energy_windows(
    power: AudioArray,
    onset: FeatureArray,
    chroma: FeatureArray,
    periods: FeatureArray,
    mode: WindowMode,
    window_beats: float,
    *,
    integrated_lufs: float | None = None,
) -> EnergyWindows:
    """Measure all energy scales once for the current meter and local tempo."""
    beat_frames = periods * FPS
    frames = beat_frames
    if window_beats != 1.0:
        frames = beat_frames * window_beats
        # The fallback already represents half a second, independent of meter.
        if mode != "beats":
            frames[periods == 0.5] = FPS / 2
    return EnergyWindows(
        frames,
        None if frames is beat_frames else beat_frames,
        mode,
        window_beats,
        *_features(power, onset, chroma, frames, integrated_lufs),
    )


def _peak_passage(levels: FeatureArray, duration: float) -> tuple[float, float, float]:
    """Find the earliest strongest sustained passage on the calibrated 10 ms grid."""
    width = _PEAK_SECONDS * FPS
    if duration <= _PEAK_SECONDS:
        # A centered frame can land exactly at the exclusive end of the file.
        count = int(np.ceil(duration * FPS - 1e-8))
        return round(float(np.mean(levels[: max(1, count)])), 3), 0.0, duration

    # Only complete half-open windows fit. Prefix sums keep this linear in track length.
    count = int(duration * FPS + 1e-8)
    prefix = np.r_[0.0, np.cumsum(levels[:count])]
    means = (prefix[width:] - prefix[:-width]) / width
    # Ignore tiny accumulation errors when two passages have the same intensity.
    best = float(means.max())
    start = int(np.argmax(means >= best - 1e-9))
    return round(best, 3), start / FPS, min(duration, (start + width) / FPS)


def summarize(
    power: AudioArray,
    windows: EnergyWindows,
    duration: float,
    settings: Settings,
    *,
    scores: tuple[FeatureArray, FeatureArray] | None = None,
) -> Energy:
    """Detect changes and sample an overview from preserved full-resolution windows."""
    one, four, fast, activity = windows.one, windows.four, windows.fast, windows.activity
    frames, mode, window_beats = windows.frames, windows.mode, windows.beats
    level = 0.78 * one + 0.22 * four
    changes = _detect(
        one,
        fast,
        frames,
        duration,
        settings,
        power,
        beat_frames=windows.beat_frames,
    )
    times = np.arange(len(level)) / FPS
    low, high = np.percentile(level, (5, 95))
    center = round(float((high + low) / 2), 3)
    span = round(max(_MIN_RELATIVE_SPAN, float(high - low)), 3)
    # The control drives timing, activity and the relative scale. Only absolute
    # scores and their trends use the alternative window levels.
    adjusted = None
    original = level
    if scores is not None:
        one, four = scores
        level = 0.78 * one + 0.22 * four
        adjusted = ndimage.gaussian_filter1d(one, 3)
    grid = np.arange(0.0, duration, settings.interval_s)
    samples = np.interp(grid, times, level)
    reference = samples if scores is None else np.interp(grid, times, original)
    activity_samples = np.interp(grid, times, activity)
    flow = tuple(
        FlowPoint(
            time=round(float(t), 6),
            level=round(_calibrate(float(v)), 3),
            relative=relative(round(float(r), 3), center, span),
            activity=round(float(h), 2),
        )
        for t, v, r, h in zip(grid, samples, reference, activity_samples, strict=True)
    )
    calibrated = np.minimum(10.0, level + 0.7 * np.maximum(0.0, level - 6.0))
    peak, start, end = _peak_passage(calibrated, duration)
    return Energy(
        global_level=_track_level(four),
        peak_level=peak,
        peak_start_s=start,
        peak_end_s=end,
        normalized_level=windows.normalized_level,
        minimum=round(_calibrate(float(level.min())), 3),
        maximum=round(_calibrate(float(level.max())), 3),
        relative_center=center,
        relative_span=span,
        window_mode=mode,
        trends=energy_trends(calibrated),
        window_beats=window_beats,
        flow=flow,
        changes=tuple(
            _project_change(c, center, span, regions, adjusted) for c, regions in changes
        ),
    )
