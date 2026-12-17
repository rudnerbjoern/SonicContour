# SPDX-License-Identifier: GPL-3.0-only
"""Source-time energy contours and multi-scale change detection."""

from dataclasses import dataclass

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

# Favor changes on short scales without losing context on longer ones.
_CONTRAST_WEIGHTS = ((1, 0.32), (4, 0.30), (8, 0.19), (16, 0.12), (32, 0.07))
_FAST_WINDOW_S = 0.08
# Allow only accumulated floating-point error when comparing beat counts.
_BEAT_EPSILON = 1e-8
_MIN_PLATEAU_FRACTION = 0.64
_MIN_RELATIVE_SPAN = 3.0
_GLOBAL_PERCENTILE = 60


def _window(x: FeatureArray, frames: FeatureArray) -> FeatureArray:
    """Variable-width moving average, with partial windows at file boundaries."""
    pos = np.arange(len(x))
    half = np.maximum(1, np.rint(frames / 2).astype(int))
    left, right = np.maximum(0, pos - half), np.minimum(len(x), pos + half + 1)
    integral = np.cumsum(x, axis=0, dtype=float)
    integral = np.concatenate((np.zeros_like(integral[:1]), integral))
    count = right - left
    return (integral[right] - integral[left]) / (count if x.ndim == 1 else count[:, None])


def _features(
    power: AudioArray, onset: FeatureArray, chroma: FeatureArray, frames: FeatureArray
) -> tuple[FeatureArray, FeatureArray, FeatureArray, FeatureArray]:
    """Estimate one-beat, four-beat and fast energy, plus rhythmic activity."""
    # Fixed dB reference for inter-track comparisons. Compress sub-band ratios
    # to avoid magnifying a near-zero noise floor during quiet passages.
    full = power.sum(axis=1)
    low = power[:, :2].sum(axis=1)
    kick = np.maximum(0, np.diff(np.log1p(150 * low), prepend=0))
    entropy = np.asarray(
        -(chroma * np.log2(np.maximum(1e-8, chroma))).sum(axis=1) / np.log2(12), dtype=np.float64
    )
    density = np.interp(np.arange(len(power)) / FPS, np.arange(len(chroma)) / CHROMA_FPS, entropy)
    features = np.asarray(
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

    def measure(width: FeatureArray) -> tuple[FeatureArray, FeatureArray]:
        total, sub, bass, high, attacks, flux, harmony, amp = _window(features, width).T
        total = np.maximum(total, 1e-10)
        loud = 10 * np.log10(total)

        def band(value: FeatureArray) -> FeatureArray:
            return 10 * np.log10(np.clip(value / total, 0.002, 1))

        dynamics = np.clip(1 - amp / np.sqrt(total), 0, 1)
        activity = np.clip((flux * 1.35 + attacks * 2.5) * 100, 0, 100)
        # Fixed calibration relative to -13 dB total, -6 dB sub, -3 dB bass
        # and -10 dB high-frequency share. The remaining terms are unitless.
        level = (
            5.8
            + 0.25 * (loud + 13)
            + 0.09 * (band(sub) + 6)
            + 0.085 * (band(bass) + 3)
            + 0.05 * (band(high) + 10)
            + 0.7 * dynamics
            + 0.35 * (harmony - 0.5)
            + 0.018 * activity
        )
        # Leave headroom for exceptionally dense tracks. The same affine
        # scaling applies to quiet and loud recordings, including transitions.
        return np.clip(1 + 0.81 * (level - 1), 1, 10), activity

    one, activity = measure(frames)
    four, smooth_activity = measure(frames * 4)
    fast, _ = measure(np.full(len(frames), FPS * _FAST_WINDOW_S))
    return one, four, fast, 0.55 * activity + 0.45 * smooth_activity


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
) -> _Transition | None:
    """Fit either a ramp or a sharp edge between neighboring plateaus."""
    # Fit the middle of the rise/fall using the local plateaus. With a clear
    # short edge, use the fast signal for timing instead of the beat average.
    left = y[lo:k]
    right = y[k:hi]
    before = np.median(left[: max(1, int(0.65 * len(left)))])
    after = np.median(right[-max(1, int(0.65 * len(right))) :])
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
    return start, end, round(float(before), 3), round(float(after), 3)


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
) -> list[_Transition]:
    """Keep smaller reversals for measuring the duration of larger changes."""
    peaks = _peak_positions(y, frames)
    integral = np.r_[0.0, np.cumsum(fast_level)]
    candidates: list[_Transition] = []
    for i, (k, sign) in enumerate(peaks):
        beat = frames[k]
        reach = round(beat * 14)
        lo = max(0, k - reach, (peaks[i - 1][0] + k) // 2 if i else 0)
        hi = min(len(y), k + reach, (peaks[i + 1][0] + k) // 2 if i + 1 < len(peaks) else len(y))
        if min(k - lo, hi - k) < beat * 0.42:
            continue
        change = _transition(y, integral, lo, k, hi, beat, sign)
        if change is not None:
            if power is not None:
                a, b, before, after = change
                edge = a if a == b else None
                if 0 < b - a <= 3 * beat and abs(after - before) >= 2:
                    edge = _bass_cut(power, int(a), int(b), sign)
                if edge is not None:
                    edge = _refine_edge(int(edge), sign, power)
                    change = (edge, edge, before, after)
            candidates.append(change)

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
    if len(level) < FPS // 2:
        return ()
    y = ndimage.gaussian_filter1d(level, 3)
    candidates = _candidates(y, fast_level, frames, power)
    events: list[Change] = []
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
    for i, (a, b, before, after) in enumerate(candidates):
        if abs(after - before) < settings.min_change - 1e-8:
            continue
        if events and events[-1].end_s > a / FPS:
            continue
        delta = round(after - before, 3)
        sign = np.sign(delta)
        midpoint = (before + after) / 2
        # A nearby reverse edge defines the effective hold more accurately than
        # threshold crossings on the smoothed curve.
        end = len(y)
        for c, _, prev, nxt in candidates[i + 1 :]:
            if (nxt - midpoint) * sign <= 0 and (nxt - prev) * sign < 0:
                end = c
                break
        if i:
            _, last_end, prev, nxt = candidates[i - 1]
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
        events.append(
            Change(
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
        )
    return tuple(events)


def _calibrate(level: float) -> float:
    # Preserve the shared detector scale through level 6. The upper segment
    # maps 8 to 9.4 and reaches 10 near 8.35, without normalizing per track.
    return min(10.0, level + 0.7 * max(0.0, level - 6.0))


def _project_change(event: Change, center: float, span: float) -> Change:
    before = round(_calibrate(event.before), 3)
    after = round(_calibrate(event.after), 3)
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


def energy_windows(
    power: AudioArray,
    onset: FeatureArray,
    chroma: FeatureArray,
    periods: FeatureArray,
    mode: WindowMode,
    window_beats: float,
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
        *_features(power, onset, chroma, frames),
    )


def summarize(
    power: AudioArray, windows: EnergyWindows, duration: float, settings: Settings
) -> Energy:
    """Detect changes and sample an overview from preserved full-resolution windows."""
    one, four, fast, activity = windows.one, windows.four, windows.fast, windows.activity
    frames, mode, window_beats = windows.frames, windows.mode, windows.beats
    level = 0.78 * one + 0.22 * four
    changes = detect_changes(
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
    grid = np.arange(0.0, duration, settings.interval_s)
    samples = np.interp(grid, times, level)
    activity_samples = np.interp(grid, times, activity)
    flow = tuple(
        FlowPoint(
            time=round(float(t), 6),
            level=round(_calibrate(float(v)), 3),
            relative=relative(round(float(v), 3), center, span),
            activity=round(float(h), 2),
        )
        for t, v, h in zip(grid, samples, activity_samples, strict=True)
    )
    return Energy(
        global_level=round(_calibrate(float(np.percentile(four, _GLOBAL_PERCENTILE))), 2),
        minimum=round(_calibrate(float(level.min())), 3),
        maximum=round(_calibrate(float(level.max())), 3),
        relative_center=center,
        relative_span=span,
        window_mode=mode,
        trends=energy_trends(np.minimum(10.0, level + 0.7 * np.maximum(0.0, level - 6.0))),
        window_beats=window_beats,
        flow=flow,
        changes=tuple(_project_change(c, center, span) for c in changes),
    )
