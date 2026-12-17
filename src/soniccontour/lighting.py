# SPDX-License-Identifier: GPL-3.0-only
"""Precompute whole-number controls on the timeline of a saved analysis."""

from bisect import bisect_right
from math import floor, isfinite, nextafter
from typing import Annotated, Literal

from pydantic import Field

from .models import AudioFile, Key, Model, Seconds, Settings, Tempo, Track

type Stage = Annotated[int, Field(ge=1, le=10)]
type Percentage = Annotated[int, Field(ge=0, le=100)]


class LightingPoint(Model):
    """Hold the energy level from this source time until the next point."""

    time: Seconds
    level: Stage
    relative: Percentage
    activity: Percentage


class LightingState(LightingPoint):
    """Integer controls with the local tempo and key of the recording."""

    bpm: float | None
    key: str | None
    camelot: str | None


class LightingChange(Model):
    """Detected event with integer endpoints and unchanged source timing."""

    time: Seconds
    start_s: Seconds
    end_s: Seconds
    duration_s: Seconds
    effect_s: Seconds
    before: Stage
    after: Stage
    delta: int
    direction: Literal["up", "down"]
    kind: Literal["step", "ramp"]
    persistent: bool
    rate_per_s: float | None


class LightingTrend(Model):
    """Long-term movement of the energy envelope in whole levels."""

    kind: Literal["trend"] = "trend"
    start_s: Seconds
    end_s: Seconds
    duration_s: Seconds
    before: Stage
    after: Stage
    delta: int
    direction: Literal["up", "down"]


class LightingEnergy(Model):
    """Integer levels with a chronological control timeline and detected events."""

    global_level: Stage
    minimum: Stage
    maximum: Stage
    flow: tuple[LightingPoint, ...] = Field(min_length=1)
    changes: tuple[LightingChange, ...]
    trends: tuple[LightingTrend, ...] = ()


class LightingTrack(Model):
    """Saved lighting controls. Load an export with LightingTrack.model_validate_json."""

    format: Literal["soniccontour-lighting-v1"] = "soniccontour-lighting-v1"
    hysteresis: float = Field(ge=0, lt=0.5)
    file: AudioFile
    settings: Settings
    bpm: Tempo
    key: Key
    energy: LightingEnergy

    def _check(self, time_s: float) -> None:
        if not 0 <= time_s <= self.file.duration_s:
            raise ValueError("Position is outside the recording.")

    def at(self, time_s: float) -> LightingState:
        """Read the precomputed level at a position, independent of playback history.

        Parameters
        ----------
        time_s : float
            Source time in seconds, from zero through the recording duration.

        Returns
        -------
        LightingState
            Held level (1–10), rounded percentages (0–100), tempo and key.

        Raises
        ------
        ValueError
            For an invalid position.
        """
        self._check(time_s)
        points = self.energy.flow
        i = bisect_right(points, time_s, key=lambda p: p.time)
        a, b = points[max(0, i - 1)], points[min(i, len(points) - 1)]
        fraction = (time_s - a.time) / (b.time - a.time) if b.time > a.time else 0.0
        key = bisect_right(self.key.changes, time_s, key=lambda s: s.start_s)
        tone = self.key.changes[key - 1] if key else self.key
        return LightingState(
            time=time_s,
            level=a.level,
            relative=_round(a.relative + (b.relative - a.relative) * fraction),
            activity=_round(a.activity + (b.activity - a.activity) * fraction),
            bpm=self.bpm.at(time_s),
            key=tone.name,
            camelot=tone.camelot,
        )

    def trend_at(self, time_s: float) -> LightingTrend | None:
        """Find the active long-term trend at a source position.

        Parameters
        ----------
        time_s : float
            Source time in seconds, from zero to the recording duration.

        Returns
        -------
        LightingTrend or None
            The trend whose half-open interval contains the position.

        Raises
        ------
        ValueError
            For a position outside the recording.
        """
        self._check(time_s)
        trends = self.energy.trends
        i = bisect_right(trends, time_s, key=lambda t: t.start_s)
        return trends[i - 1] if i and time_s < trends[i - 1].end_s else None

    def upcoming_changes(self, time_s: float, lookahead_s: float) -> tuple[LightingChange, ...]:
        """Return lighting events starting in (time_s, time_s + lookahead_s].

        Parameters
        ----------
        time_s, lookahead_s : float
            Source position and nonnegative preview length in seconds.

        Raises
        ------
        ValueError
            For an invalid position or preview length.
        """
        self._check(time_s)
        if not isfinite(lookahead_s) or lookahead_s < 0:
            raise ValueError("Invalid preview duration.")
        events = self.energy.changes
        left = bisect_right(events, time_s, key=lambda e: e.start_s)
        right = bisect_right(events, time_s + lookahead_s, key=lambda e: e.start_s)
        return events[left:right]


def _round(value: float) -> int:
    """Round positive half ties upward, including the initial energy level."""
    return floor(value + 0.5)


def _anchor(track: Track, t: float, margin: float) -> float:
    """Prefer a resolved step over a beat window that straddles the step."""
    state = track.at(t)
    events = track.energy.changes
    if not margin or not events:
        return state.level
    i = bisect_right(events, t, key=lambda event: event.start_s)
    prev = events[i - 1] if i else None
    if prev and t <= prev.end_s:
        return state.level
    # The detector uses a 0.5 s beat when there is no reliable tempo.
    half_beat = 30 * track.energy.window_beats / (state.bpm or 120)
    if i < len(events):
        upcoming = events[i]
        if upcoming.kind == "step" and upcoming.start_s - t < half_beat:
            return upcoming.before
    if prev and prev.kind == "step" and t - prev.end_s < half_beat:
        return prev.after
    return state.level


def _timeline(track: Track, margin: float) -> tuple[dict[float, int], dict[float, int]]:
    """Walk linear segments once. A step has two anchors at the same instant."""
    times = {p.time for p in track.energy.flow}
    times.update((0.0, track.file.duration_s))
    steps: dict[float, float] = {}
    for event in track.energy.changes:
        times.update((event.start_s, event.end_s))
        if event.kind == "step":
            steps[event.start_s] = event.before

    levels: dict[float, int] = {}
    before: dict[float, int] = {}
    last_time = 0.0
    last_value = steps[0.0] if 0.0 in steps else _anchor(track, 0.0, margin)
    level = _round(last_value)
    for t in sorted(times):
        endpoint = _anchor(track, t, margin)
        # Both sides of a step share a timestamp. Intermediate stages at that
        # timestamp overwrite each other, so the final stage applies immediately.
        values = (steps[t], endpoint) if t in steps else (endpoint,)
        for value in values:
            direction = 1 if value > last_value else -1
            while level != _round(value) and value != last_value:
                boundary = level + direction * (0.5 + margin)
                if direction * (value - boundary) < 0:
                    break
                # With zero hysteresis, a half tie belongs to the higher stage.
                if margin == 0 and direction < 0 and value == boundary:
                    break
                ratio = (boundary - last_value) / (value - last_value)
                crossing = round(last_time + (t - last_time) * ratio, 10)
                if margin == 0 and direction < 0:
                    crossing = nextafter(crossing, t)
                level += direction
                levels[min(t, max(last_time, crossing))] = level
            if t in steps and t not in before:
                before[t] = level
            levels[t] = level
            last_time, last_value = t, value
    return levels, before


def lighting(track: Track, *, hysteresis: float = 0.2) -> LightingTrack:
    """Build a seek-safe, whole-number lighting view without decoding the MP3.

    Parameters
    ----------
    track : Track
        Full-precision analysis from analyze or Track.from_json.
    hysteresis : float, optional
        Extra margin in levels around each half-step, in [0, 0.5).
        A margin of 0.2 switches 6 to 7 at 6.7 and 7 to 6 at 6.3.

    Returns
    -------
    LightingTrack
        Precomputed controls and nonzero changes with the source timing.

    Raises
    ------
    ValueError
        If the margin is nonfinite or outside the supported range.

    Examples
    --------
    >>> controls = lighting(track, hysteresis=0.2)
    >>> level = controls.at(5.0).level
    """
    if not 0 <= hysteresis < 0.5:
        raise ValueError("Hysteresis must be at least zero and less than 0.5.")
    levels, step_starts = _timeline(track, hysteresis)
    points: list[LightingPoint] = []
    for t, level in levels.items():
        state = track.at(t)
        points.append(
            LightingPoint(
                time=t,
                level=level,
                relative=_round(state.relative),
                activity=_round(state.activity),
            )
        )
    changes: list[LightingChange] = []
    for event in track.energy.changes:
        before = step_starts.get(event.start_s, levels[event.start_s])
        after = levels[event.end_s]
        delta = after - before
        if not delta:
            continue
        changes.append(
            LightingChange(
                **event.model_dump(
                    exclude={
                        "before",
                        "after",
                        "delta",
                        "rate_per_s",
                        "relative_before",
                        "relative_after",
                    }
                ),
                before=before,
                after=after,
                delta=delta,
                rate_per_s=round(delta / event.duration_s, 3) if event.duration_s else None,
            )
        )
    return LightingTrack(
        file=track.file,
        settings=track.settings,
        bpm=track.bpm,
        key=track.key,
        hysteresis=hysteresis,
        energy=LightingEnergy(
            global_level=_round(track.energy.global_level),
            minimum=min(levels.values()),
            maximum=max(levels.values()),
            flow=tuple(points),
            changes=tuple(changes),
            trends=tuple(
                LightingTrend(
                    kind="trend",
                    start_s=t.start_s,
                    end_s=t.end_s,
                    duration_s=t.duration_s,
                    before=_round(t.before),
                    after=_round(t.after),
                    delta=_round(t.after) - _round(t.before),
                    direction=t.direction,
                )
                for t in track.energy.trends
            ),
        ),
    )
