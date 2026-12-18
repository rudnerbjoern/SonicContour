# SPDX-License-Identifier: GPL-3.0-only
"""Compare offline candidates against the detector, held controls and listener marks."""

from bisect import bisect_left, bisect_right
from math import ceil
from statistics import median
from typing import TypedDict

from soniccontour import Change, LightingTrack, Track, lighting

# Error tolerances mirror compareMarks in the listening room.
_LIMIT_S = {"step": 0.25, "ramp": 1.0}
_EPSILON = 1e-8
_MAX_SHIFT_S = 1.0
_REVERSAL_S = 0.25


def passage_level(track: Track, start: float, end: float) -> float:
    """Return median detailed energy over [start, end) at 10 ms from the passage start."""
    if not 0 <= start < end <= track.file.duration_s:
        raise ValueError("A passage must be a nonempty interval in source seconds.")
    # Account for decimal boundaries such as 0.8 - 0.7 just above 100 ms.
    count = max(1, ceil((end - start) * 100 - _EPSILON))
    return median(track.at(start + i / 100).level for i in range(count))


def _nearest(candidates: list[tuple[float, int, int]]) -> dict[int, int]:
    """Pair closest times first, using each reference and observation at most once."""
    pairs: dict[int, int] = {}
    used: set[int] = set()
    for _, i, j in sorted(candidates):
        if i not in pairs and j not in used:
            pairs[i] = j
            used.add(j)
    return pairs


class StageSummary(TypedDict):
    """Time at the top two levels, switches and reversals within 250 ms."""

    start_level: int
    switches: int
    rapid_reversals_s: list[float]
    level_9_s: float
    level_10_s: float
    level_9_pct: float
    level_10_pct: float


class Crossing(TypedDict):
    """The midpoint between adjacent stages identifies a boundary in either direction."""

    time_s: float
    threshold: float
    direction: str


class Shift(Crossing):
    """A positive shift means the challenger crossed later."""

    control_s: float
    shift_s: float


class _CrossingDiff(TypedDict):
    lost: list[Crossing]
    added: list[Crossing]
    shifted: list[Shift]


class Comparison(_CrossingDiff):
    """Detector, visible event and control timeline diagnostics in source seconds."""

    control: StageSummary
    candidate: StageSummary
    detector_identical: bool
    lighting_identical: bool
    trends_changed: bool
    lost_visible_s: list[float]
    added_visible_s: list[float]
    reversed_visible_s: list[float]
    reversed_events: list[float]
    collapsed_events: list[float]


def _stages(lights: LightingTrack) -> tuple[StageSummary, list[Crossing]]:
    """Integrate held intervals, expanding a multi-level jump into each crossed boundary."""
    duration = lights.file.duration_s
    flow = lights.energy.flow
    level = flow[0].level
    since = 0.0
    seconds = [0.0] * 11
    crossings: list[Crossing] = []
    reversals: list[float] = []
    previous_direction = 0
    switches = 0
    for point in flow[1:]:
        if point.level == level:
            continue
        held = point.time - since
        seconds[level] += held
        direction = 1 if point.level > level else -1
        if previous_direction == -direction and held <= _REVERSAL_S + _EPSILON:
            reversals.append(point.time)
        for stage in range(level, point.level, direction):
            crossings.append(
                {
                    "time_s": point.time,
                    "threshold": stage + 0.5 * direction,
                    "direction": "up" if direction > 0 else "down",
                }
            )
        switches += 1
        level, since, previous_direction = point.level, point.time, direction
    seconds[level] += duration - since
    return {
        "start_level": flow[0].level,
        "switches": switches,
        "rapid_reversals_s": reversals,
        "level_9_s": seconds[9],
        "level_10_s": seconds[10],
        "level_9_pct": 100 * seconds[9] / duration,
        "level_10_pct": 100 * seconds[10] / duration,
    }, crossings


def _crossing_diff(control: list[Crossing], candidate: list[Crossing]) -> _CrossingDiff:
    """Within one second, match crossings of the same threshold in the same direction."""
    times = [c["time_s"] for c in candidate]
    choices: list[tuple[float, int, int]] = []
    for i, point in enumerate(control):
        left = bisect_left(times, point["time_s"] - _MAX_SHIFT_S - _EPSILON)
        right = bisect_right(times, point["time_s"] + _MAX_SHIFT_S + _EPSILON)
        for j in range(left, right):
            if (
                point["threshold"] == candidate[j]["threshold"]
                and point["direction"] == candidate[j]["direction"]
            ):
                choices.append((abs(times[j] - point["time_s"]), i, j))
    pairs = _nearest(choices)
    used = set(pairs.values())
    return {
        "lost": [p for i, p in enumerate(control) if i not in pairs],
        "added": [p for j, p in enumerate(candidate) if j not in used],
        "shifted": [
            {
                **candidate[j],
                "control_s": control[i]["time_s"],
                "shift_s": times[j] - control[i]["time_s"],
            }
            for i, j in sorted(pairs.items())
            if times[j] != control[i]["time_s"]
        ],
    }


def _identity(event: Change) -> tuple[object, ...]:
    return (
        event.kind,
        event.direction,
        event.time,
        event.start_s,
        event.end_s,
        event.duration_s,
        event.effect_s,
        event.persistent,
    )


def _visible(lights: LightingTrack) -> set[tuple[str, float, float]]:
    return {(e.kind, e.start_s, e.end_s) for e in lights.energy.changes}


def compare(control: Track, candidate: Track, hysteresis: float = 0.2) -> Comparison:
    """Compare two analyses of one recording with an identical lighting margin."""
    if control.file.duration_s != candidate.file.duration_s:
        raise ValueError("Both analyses must cover the same recording.")
    first = lighting(control, hysteresis=hysteresis)
    second = lighting(candidate, hysteresis=hysteresis)
    a, left = _stages(first)
    b, right = _stages(second)
    original, proposed = _visible(first), _visible(second)
    changes = candidate.energy.changes
    return {
        "control": a,
        "candidate": b,
        "detector_identical": [_identity(c) for c in control.energy.changes]
        == [_identity(c) for c in changes],
        "lighting_identical": a["start_level"] == b["start_level"] and left == right,
        "lost_visible_s": sorted(s for _, s, _ in original - proposed),
        "added_visible_s": sorted(s for _, s, _ in proposed - original),
        "reversed_visible_s": [
            c.start_s for c in second.energy.changes if (c.delta > 0) != (c.direction == "up")
        ],
        "trends_changed": control.energy.trends != candidate.energy.trends,
        "reversed_events": [
            c.start_s for c in changes if c.delta and (c.delta > 0) != (c.direction == "up")
        ],
        "collapsed_events": [c.start_s for c in changes if c.delta == 0],
        **_crossing_diff(left, right),
    }


type _Mark = tuple[str, float, float]


def lost_at_marks(lost: list[Crossing], marks: list[_Mark]) -> list[Crossing]:
    """Flag each lost boundary once, including switches within a marked ramp."""
    return [
        crossing
        for crossing in lost
        if any(
            start - _LIMIT_S[kind] - _EPSILON
            <= crossing["time_s"]
            <= end + _LIMIT_S[kind] + _EPSILON
            for kind, start, end in marks
        )
    ]


class Errors(TypedDict):
    """Signed errors in seconds. Empty sets have no summary."""

    errors_s: list[float]
    median_abs_s: float | None
    worst_abs_s: float | None


class Pair(TypedDict):
    kind: str
    mark_s: float
    event_s: float
    start_error_s: float
    end_error_s: float
    on_target: bool


class Timing(TypedDict):
    """Visible event counts and errors inside completely annotated regions."""

    evaluable: bool
    matched: int
    off_target: int
    missed: int
    extra: int
    missed_s: list[float]
    extra_s: list[float]
    pairs: list[Pair]
    step: Errors
    ramp_start: Errors
    ramp_end: Errors


def _regions(regions: list[tuple[float, float]], duration: float) -> list[tuple[float, float]]:
    """Merge touching regions so an event can contribute only once."""
    merged: list[tuple[float, float]] = []
    for start, end in sorted(regions):
        if not 0 <= start < end <= duration:
            raise ValueError("Invalid annotation region.")
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def summarize_errors(values: list[float]) -> Errors:
    """Summarize signed error samples in seconds from one or more tracks."""
    absolute = [abs(error) for error in values]
    return {
        "errors_s": values,
        "median_abs_s": median(absolute) if absolute else None,
        "worst_abs_s": max(absolute, default=None),
    }


def timing(
    track: Track, hysteresis: float, marks: list[_Mark], regions: list[tuple[float, float]]
) -> Timing:
    """Match visible events against (shape, start_s, end_s) marks in complete regions.

    Count only events and marks fully inside one annotated interval. Positive
    signed errors mean the light change was late. With no complete regions the
    counts carry no evidence and evaluable is false.
    """
    intervals = _regions(regions, track.file.duration_s)
    changes = lighting(track, hysteresis=hysteresis).energy.changes if intervals else ()
    errors: dict[str, list[float]] = {"step": [], "ramp_start": [], "ramp_end": []}
    missed: list[float] = []
    extra: list[float] = []
    pairs: list[Pair] = []
    off_target = 0
    for start, end in intervals:
        refs = [m for m in marks if start <= m[1] <= m[2] <= end]
        events = [e for e in changes if start <= e.start_s <= e.end_s <= end]
        choices: list[tuple[float, int, int]] = []
        for i, (kind, lo, hi) in enumerate(refs):
            for j, event in enumerate(events):
                if kind != event.kind:
                    continue
                error = max(abs(event.start_s - lo), abs(event.end_s - hi))
                if error <= 2 * _LIMIT_S[kind] + _EPSILON:
                    choices.append((error, i, j))
        matched = _nearest(choices)
        used = set(matched.values())
        extra.extend(e.start_s for j, e in enumerate(events) if j not in used)
        for i, (kind, lo, hi) in enumerate(refs):
            if i not in matched:
                missed.append(lo)
                continue
            event = events[matched[i]]
            first, last = event.start_s - lo, event.end_s - hi
            if kind == "step":
                errors["step"].append(first)
            else:
                errors["ramp_start"].append(first)
                errors["ramp_end"].append(last)
            ok = max(abs(first), abs(last)) <= _LIMIT_S[kind] + _EPSILON
            off_target += int(not ok)
            pairs.append(
                {
                    "kind": kind,
                    "mark_s": lo,
                    "event_s": event.start_s,
                    "start_error_s": first,
                    "end_error_s": last,
                    "on_target": ok,
                }
            )
    return {
        "evaluable": bool(intervals),
        "matched": len(pairs),
        "off_target": off_target,
        "missed": len(missed),
        "extra": len(extra),
        "missed_s": missed,
        "extra_s": extra,
        "pairs": pairs,
        "step": summarize_errors(errors["step"]),
        "ramp_start": summarize_errors(errors["ramp_start"]),
        "ramp_end": summarize_errors(errors["ramp_end"]),
    }
