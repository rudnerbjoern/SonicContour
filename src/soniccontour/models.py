# SPDX-License-Identifier: GPL-3.0-only
"""Portable analysis results and stateless queries in source seconds."""

from bisect import bisect_right
from math import isfinite
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

SearchBpm = Annotated[float, Field(ge=65, le=250)]
Seconds = Annotated[float, Field(ge=0)]
Level = Annotated[float, Field(ge=1, le=10)]
Percent = Annotated[float, Field(ge=0, le=100)]
Quality = Annotated[float, Field(ge=0, le=1)]


class Model(BaseModel):
    """Immutable record that rejects unknown fields and non-finite numbers."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class Settings(Model):
    """Configure the overview and the tempo and energy change filters.

    Parameters
    ----------
    interval_s : float
        Time between flow points in seconds, at least 0.01.
    min_change : float
        Required absolute difference in energy levels in (0, 9].
    min_beats : float
        Minimum positive effect duration in local beats.
    persistent_beats : float
        Persistence threshold in beats, at least min_beats.
    tempo_percent : float or None
        Positive minimum deviation in percent, or None for automatic selection.
    tempo_seconds : float or None
        Positive minimum hold in seconds, or None for automatic selection.
    bpm : float or None
        Fixed tempo in beats per minute, from 30 to 300.
    bpm_range : tuple of float or None
        Preferred search range within 65–250 BPM. Incompatible with bpm.

    Raises
    ------
    ValueError
        If limits are invalid or the persistence threshold is too small.

    Examples
    --------
    >>> Settings(interval_s=0.5).interval_s
    0.5
    """

    interval_s: float = Field(1.0, ge=0.01, description="Flow spacing in seconds")
    min_change: float = Field(
        1.0, gt=0, le=9, description="Minimum change before output calibration"
    )
    min_beats: float = Field(2.0, gt=0, description="Minimum effect duration in beats")
    persistent_beats: float = Field(8.0, gt=0, description="Persistent effect threshold in beats")
    tempo_percent: float | None = Field(
        None, gt=0, description="Minimum tempo deviation in percent"
    )
    tempo_seconds: float | None = Field(
        None, gt=0, description="Minimum new tempo duration in seconds"
    )

    bpm: float | None = Field(None, ge=30, le=300, description="Fixed tempo in BPM")
    bpm_range: tuple[SearchBpm, SearchBpm] | None = Field(None, description="Preferred BPM range")

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.persistent_beats < self.min_beats:
            raise ValueError("persistent_beats must be at least min_beats")
        if self.bpm_range is not None:
            if self.bpm is not None:
                raise ValueError("Choose either bpm or bpm_range")
            if self.bpm_range[0] >= self.bpm_range[1]:
                raise ValueError("bpm_range must be in ascending order")
        return self


type AudioFormat = Literal["MP3", "WAV", "FLAC", "AIFF", "OGG"]


class AudioFile(Model):
    """Source measurements before downmixing and optional identifying tags."""

    name: str
    title: str | None
    artist: str | None
    duration_s: Seconds
    sample_rate_hz: int
    bitrate_kbps: float | None
    format: AudioFormat | None = None
    codec: str | None = None
    bit_depth: int | None = Field(default=None, gt=0)
    channels: int
    rms_dbfs: float | None
    peak_dbfs: float | None
    integrated_lufs: float | None


class TempoPoint(Model):
    """One local tempo estimate in source seconds."""

    time: Seconds
    bpm: float = Field(gt=0)


class TempoRamp(Model):
    """A continuous tempo change with ordered, nonuniform rate estimates."""

    kind: Literal["ramp"] = "ramp"
    start_s: Seconds
    end_s: Seconds
    direction: Literal["up", "down"]
    points: tuple[TempoPoint, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.points[0].time != self.start_s or self.points[-1].time != self.end_s:
            raise ValueError("Tempo points must cover both ramp boundaries")
        if any(b.time <= a.time for a, b in zip(self.points, self.points[1:], strict=False)):
            raise ValueError("Tempo points must be strictly increasing in time")
        return self


class TempoSection(Model):
    """One stable tempo region in source seconds."""

    start_s: Seconds
    end_s: Seconds
    bpm: float | None
    kind: Literal["stable", "step"] = "stable"


class Tempo(Model):
    """Track BPM and uncalibrated pulse quality from zero to one."""

    average: float | None
    quality: Quality
    changes: tuple[TempoSection, ...]
    alternatives: tuple[Annotated[float, Field(gt=0)], ...] = ()

    ramps: tuple[TempoRamp, ...] = ()
    main: float | None = Field(default=None, gt=0)

    def at(self, time_s: float) -> float | None:
        """Read a local tempo, interpolating consecutive ramp measurements.

        Parameters
        ----------
        time_s : float
            Position in seconds, already checked by the track.

        Returns
        -------
        float or None
            Local BPM or None when no tempo was detected.
        """
        i = bisect_right(self.ramps, time_s, key=lambda r: r.start_s)
        if i and time_s <= self.ramps[i - 1].end_s:
            points = self.ramps[i - 1].points
            j = bisect_right(points, time_s, key=lambda p: p.time)
            a, b = points[j - 1], points[min(j, len(points) - 1)]
            return round(_interpolate(time_s, a.time, b.time, a.bpm, b.bpm), 2)
        section = _current(self.changes, time_s)
        return section.bpm if section else self.average


class Tonality(Model):
    """A musical key, Camelot code and uncalibrated profile agreement."""

    name: str
    camelot: str
    quality: Quality


class KeySection(Tonality):
    """A sustained key and its time span in source seconds."""

    start_s: Seconds
    end_s: Seconds


class Key(Model):
    """Global tonality, possible alternatives and sustained local keys."""

    name: str | None
    camelot: str | None
    quality: Quality
    alternatives: tuple[Tonality, ...]
    changes: tuple[KeySection, ...]


class FlowPoint(Model):
    """An overview sample with energy (1–10), relative level and activity (0–100)."""

    time: Seconds
    level: Level
    relative: Percent
    activity: Percent


class Change(Model):
    """An intensity transition and its estimated effect.

    Attributes
    ----------
    time, start_s, end_s : float
        Step time or ramp midpoint and both boundaries, in source seconds.
    duration_s, effect_s : float
        Width of the transition and subsequent effect duration in seconds.
    before, after, delta : float
        Levels on the 1–10 scale and signed difference (after minus before).
    direction, kind : str
        Direction (up or down) and transition shape (step or ramp).
    persistent : bool
        Whether the effect reaches the configured beat threshold.
    rate_per_s : float or None
        Signed levels per second during a ramp. Undefined for a step.
    """

    time: Seconds
    start_s: Seconds
    end_s: Seconds
    duration_s: Seconds
    effect_s: Seconds
    before: Level
    after: Level
    delta: float
    direction: Literal["up", "down"]
    kind: Literal["step", "ramp"]
    persistent: bool
    rate_per_s: float | None
    relative_before: Percent | None = None
    relative_after: Percent | None = None


class EnergyTrend(Model):
    """Long rise or fall in the smoothed energy contour, in source seconds."""

    kind: Literal["trend"] = "trend"
    start_s: Seconds
    end_s: Seconds
    duration_s: Seconds
    before: Level
    after: Level
    delta: float
    direction: Literal["up", "down"]


class Energy(Model):
    """Global level, fine-resolution extrema, relative scale, overview and events."""

    global_level: Level
    normalized_level: Level | None = Field(
        default=None,
        description="Loudness-compensated track energy for sorting (1–10). Older analyses may omit it.",
    )
    peak_level: Level | None = Field(
        default=None,
        description="Highest mean local energy over 15 seconds or the full shorter track (1–10).",
    )
    peak_start_s: Seconds | None = Field(
        default=None, description="Start of the strongest passage in source seconds."
    )
    peak_end_s: Seconds | None = Field(
        default=None, description="Exclusive end of the strongest passage in source seconds."
    )
    minimum: Level
    maximum: Level
    relative_center: Level
    relative_span: float = Field(gt=0)
    window_mode: Literal["beats", "seconds", "mixed"]
    window_beats: float = Field(1.0, gt=0, description="Reported beats per energy window")
    flow: tuple[FlowPoint, ...] = Field(min_length=1)
    changes: tuple[Change, ...]
    trends: tuple[EnergyTrend, ...] = ()


class State(FlowPoint):
    """Interpolated energy and musical context at one playback position.

    Attributes
    ----------
    time : float
        Position in the original audio, in seconds.
    level, relative, activity : float
        Absolute energy (1–10), relative energy and rhythmic activity (0–100).
    bpm : float or None
        Local tempo of the recording in beats per minute when known.
    key, camelot : str or None
        Local key and corresponding Camelot code when known.
    """

    bpm: float | None
    key: str | None
    camelot: str | None


def relative(level: float, center: float, span: float) -> float:
    """Map a level onto the track-relative scale using the stored positive span."""
    return round(max(0.0, min(100.0, 50 + 100 * (level - center) / span)), 2)


def _interpolate(t: float, a: float, b: float, x: float, y: float) -> float:
    if b <= a:
        return x
    return x + (y - x) * min(1.0, max(0.0, (t - a) / (b - a)))


def _current[T: (TempoSection, KeySection)](sections: tuple[T, ...], t: float) -> T | None:
    if not sections:
        return None
    index = bisect_right(sections, t, key=lambda section: section.start_s)
    return sections[max(0, index - 1)]


IssueCode = Literal[
    "invalid_mpeg_header",
    "truncated_mp3_frame",
    "mp3_frame_count_mismatch",
    "truncated_wav_data",
    "truncated_aiff_data",
    "container_size_mismatch",
    "flac_sample_count_mismatch",
    "truncated_ogg_page",
    "missing_ogg_eos",
    "partial_decode",
]
Severity = Literal["low", "medium", "high"]


class IntegrityIssue(Model):
    """A source problem detected in a recording with usable samples.

    Attributes
    ----------
    time_s : float
        Approximate time in seconds from preceding frames or decoded duration.
    byte_offset : int or None
        Zero-based file position when known.
    skipped_bytes : int
        Bytes skipped to regain frame sync, zero for end-of-stream problems.
    recovered : bool
        True when the scanner found a new sequence of frames after a gap.
    severity : str
        Low for structural warnings, medium for recovered gaps, high for
        incomplete data or a shorter recording than declared.
    missing_bytes : int or None
        Number of absent bytes when a frame or chunk declares its size.
    """

    code: IssueCode
    time_s: Seconds
    byte_offset: int | None = Field(ge=0)
    skipped_bytes: int = Field(ge=0)
    recovered: bool
    severity: Severity
    missing_bytes: int | None = Field(default=None, gt=0, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _check_recovery(self) -> Self:
        gap = self.code == "invalid_mpeg_header"
        if self.recovered != gap or (self.skipped_bytes > 0) != gap:
            raise ValueError("Only recovered MPEG gaps can skip bytes.")
        if gap and (self.byte_offset is None or self.missing_bytes is not None):
            raise ValueError("A recovered gap requires an offset and no missing byte count.")
        return self


class Integrity(Model):
    """Nonfatal source warnings attached to a usable analysis.

    Examples
    --------
    >>> if track.integrity:
    ...     for issue in track.integrity.issues:
    ...         print(issue.code, issue.time_s)
    """

    status: Literal["warning"]
    issues: tuple[IntegrityIssue, ...] = Field(min_length=1)


OptionalIntegrity = Annotated[Integrity | None, Field(exclude_if=lambda value: value is None)]


class TrackSummary(Model):
    """Compact catalog entry with main BPM, key, energy, duration and loudness.

    Energy values use the original 1–10 scale. Duration is in seconds and
    integrated loudness in LUFS. Missing estimates are represented by None.
    """

    bpm: float | None
    key: str | None
    camelot: str | None
    energy: Level
    normalized_energy: Level | None
    peak_energy: Level | None
    duration_s: Seconds
    lufs: float | None
    integrity: OptionalIntegrity = None


class Track(Model):
    """Self-contained, immutable analysis in source seconds.

    Attributes
    ----------
    schema_version : str
        Version of the JSON format, independent of the package version.
    integrity : Integrity or None
        Source warnings, if detected. Absence does not certify the source.
    file : AudioFile
        Descriptive metadata and original audio measurements.
    settings : Settings
        Parameters used for this analysis.
    bpm : Tempo
        Overall tempo and stable sections.
    key : Key
        Overall tonality, alternatives and sustained local changes.
    energy : Energy
        Absolute and relative intensity, flow and transitions.
    """

    schema_version: Literal["1.0"]
    integrity: OptionalIntegrity = None
    file: AudioFile
    settings: Settings
    bpm: Tempo
    key: Key
    energy: Energy

    @model_validator(mode="after")
    def _check_peak(self) -> Self:
        level = self.energy.peak_level
        start, end = self.energy.peak_start_s, self.energy.peak_end_s
        if level is None and start is None and end is None:
            return self
        if level is None or start is None or end is None:
            raise ValueError("A peak passage requires a level and both time boundaries.")
        if not start < end <= self.file.duration_s:
            raise ValueError("Peak passage must be within the recording.")
        return self

    def summary(self) -> TrackSummary:
        """Read the catalog fields without reopening the audio file.

        Returns
        -------
        TrackSummary
            Main BPM (average if absent), musical and Camelot keys, energy
            scores from 1 to 10, duration in seconds and loudness in LUFS.

        Examples
        --------
        >>> entry = track.summary()
        >>> print(entry.bpm, entry.key, entry.energy)
        """
        return TrackSummary(
            integrity=self.integrity,
            bpm=self.bpm.main if self.bpm.main is not None else self.bpm.average,
            key=self.key.name,
            camelot=self.key.camelot,
            energy=self.energy.global_level,
            normalized_energy=self.energy.normalized_level,
            peak_energy=self.energy.peak_level,
            duration_s=self.file.duration_s,
            lufs=self.file.integrated_lufs,
        )

    def to_json(self, *, indent: int | None = None) -> str:
        """Serialize this analysis.

        Parameters
        ----------
        indent : int or None
            Spaces per indentation level. The default produces compact JSON.

        Returns
        -------
        str
            All fields needed to query the track without the recording.

        Examples
        --------
        >>> payload = track.to_json(indent=2)
        """
        # Preserve omitted optional fields in older saved analyses.
        return self.model_dump_json(indent=indent, exclude_unset=True)

    @classmethod
    def from_json(cls, data: str | bytes) -> Self:
        """Load a saved version 1.0 analysis.

        Parameters
        ----------
        data : str or bytes
            JSON text or UTF-8 bytes.

        Returns
        -------
        Track
            Validated analysis ready for playback queries.

        Raises
        ------
        ValueError
            For malformed JSON or data incompatible with the model.

        Examples
        --------
        >>> saved = Track.from_json(track.to_json())
        """
        return cls.model_validate_json(data)

    def _check(self, time_s: float) -> None:
        if not isfinite(time_s) or not 0 <= time_s <= self.file.duration_s:
            raise ValueError("Position is outside the recording.")

    def trend_at(self, time_s: float) -> EnergyTrend | None:
        """Find the active long-term trend at a source position.

        Parameters
        ----------
        time_s : float
            Source time in seconds, from zero to the recording duration.

        Returns
        -------
        EnergyTrend or None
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

    def upcoming_changes(self, time_s: float, lookahead_s: float) -> tuple[Change, ...]:
        """Find transitions starting in (time_s, time_s + lookahead_s].

        Parameters
        ----------
        time_s : float
            Source position in seconds from zero through the file duration.
        lookahead_s : float
            Nonnegative preview width in source seconds.

        Returns
        -------
        tuple of Change
            Transitions sorted by start time, excluding an ongoing ramp.

        Raises
        ------
        ValueError
            For non-finite values, an invalid position or a negative preview.

        Examples
        --------
        >>> events = track.upcoming_changes(0.0, 10.0)
        """
        self._check(time_s)
        if not isfinite(lookahead_s) or lookahead_s < 0:
            raise ValueError("Invalid preview duration.")
        events = self.energy.changes
        left = bisect_right(events, time_s, key=lambda event: event.start_s)
        right = bisect_right(events, time_s + lookahead_s, key=lambda event: event.start_s)
        return events[left:right]

    def _level(
        self, t: float, a: FlowPoint, b: FlowPoint, at_tail: bool, *, percentage: bool = False
    ) -> float:
        """Use exact transition edges as extra anchors between overview samples."""

        def edge(change: Change, *, after: bool) -> float:
            value = change.after if after else change.before
            if not percentage:
                return value
            anchor = change.relative_after if after else change.relative_before
            if anchor is None:
                return relative(value, self.energy.relative_center, self.energy.relative_span)
            return anchor

        start, end = a.time, b.time
        x, y = (a.relative, b.relative) if percentage else (a.level, b.level)
        events = self.energy.changes
        index = bisect_right(events, t, key=lambda event: event.start_s)
        prev = events[index - 1] if index else None
        if prev and t <= prev.end_s:
            if prev.kind == "step":
                return edge(prev, after=True)
            return _interpolate(
                t, prev.start_s, prev.end_s, edge(prev, after=False), edge(prev, after=True)
            )
        if prev and prev.end_s >= start:
            start, x = prev.end_s, edge(prev, after=True)
        if index < len(events) and (events[index].start_s <= end or at_tail):
            end, y = events[index].start_s, edge(events[index], after=False)
        return _interpolate(t, start, end, x, y)

    def at(self, time_s: float) -> State:
        """Interpolate playback state, taking a step immediately at its boundary.

        Parameters
        ----------
        time_s : float
            Source position in seconds, including both endpoints of the file.

        Returns
        -------
        State
            Energy, rhythmic activity, tempo and key at this position.

        Raises
        ------
        ValueError
            For a non-finite position or one outside the recording.

        Examples
        --------
        >>> start = track.at(0.0)
        """
        self._check(time_s)
        flow = self.energy.flow
        i = bisect_right(flow, time_s, key=lambda point: point.time)
        a, b = flow[max(0, i - 1)], flow[min(i, len(flow) - 1)]
        activity = _interpolate(time_s, a.time, b.time, a.activity, b.activity)
        level = self._level(time_s, a, b, i == len(flow))
        # Saturated levels cannot recover the original relative intensity.
        if not self.energy.changes or self.energy.changes[0].relative_before is not None:
            percent = round(self._level(time_s, a, b, i == len(flow), percentage=True), 2)
        else:
            percent = relative(level, self.energy.relative_center, self.energy.relative_span)
        tone = _current(self.key.changes, time_s) or self.key
        return State(
            time=time_s,
            level=round(level, 3),
            activity=round(activity, 2),
            relative=percent,
            bpm=self.bpm.at(time_s),
            key=tone.name,
            camelot=tone.camelot,
        )
