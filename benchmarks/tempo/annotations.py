# SPDX-License-Identifier: GPL-3.0-only
"""Versioned reference timelines in decoded source seconds."""

from itertools import pairwise
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

type Label = Annotated[str, Field(pattern=r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")]
type Seconds = Annotated[float, Field(ge=0)]
type Positive = Annotated[float, Field(gt=0)]
type Status = Literal["clear", "ambiguous", "unmetered", "unannotated"]
type Split = Literal["synthetic", "pilot", "tuning", "holdout"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, frozen=True)


class Point(Record):
    time: Seconds
    bpm: Positive


class Span(Record):
    """A step starts a constant hold. Its incoming rate is the preceding endpoint."""

    kind: Literal["stable", "step", "ramp", "gap"]
    start_s: Seconds
    end_s: Positive
    bpm: Positive | None = None
    end_bpm: Positive | None = None
    points: tuple[Point, ...] = ()
    exhaustive: bool = False

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.end_s <= self.start_s or (self.kind == "gap") != (self.bpm is None):
            raise ValueError("Invalid span or missing rate")
        if self.kind != "ramp":
            if self.points or self.end_bpm is not None:
                raise ValueError("Only ramps take rate knots")
        else:
            if self.bpm is None or self.end_bpm is None or self.bpm == self.end_bpm:
                raise ValueError("A ramp needs two distinct endpoint rates")
            for a, b in pairwise(self.knots()):
                if a.time >= b.time or (b.bpm - a.bpm) * (self.end_bpm - self.bpm) < 0:
                    raise ValueError("Ramp knots must follow time and direction")
        return self

    def knots(self) -> tuple[Point, ...]:
        if self.bpm is None:
            return ()
        return (
            Point(time=self.start_s, bpm=self.bpm),
            *self.points,
            Point(time=self.end_s, bpm=self.end_bpm or self.bpm),
        )

    def at(self, time: float) -> float | None:
        if not self.start_s <= time < self.end_s:
            return None
        if self.kind != "ramp":
            return self.bpm
        for a, b in pairwise(self.knots()):
            if time < b.time:
                return a.bpm + (b.bpm - a.bpm) * (time - a.time) / (b.time - a.time)
        raise ValueError("Incomplete ramp")


class Reference(Record):
    item: Label
    family: Label
    split: Split
    genre: Label
    source: Literal["generated", "recording", "excerpt"]
    provenance: Label
    method: Label
    duration_s: Positive
    origin_s: Literal[0] = 0
    status: Status
    stability: Literal["steady", "changing", "unknown"]
    primary: Positive | None = None
    acceptable: tuple[Positive, ...] = ()
    beats: tuple[Seconds, ...] = ()
    spans: tuple[Span, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self) -> Self:
        if (self.source == "generated") != (self.split == "synthetic"):
            raise ValueError("Generated and annotated inputs must be separate")
        if self.spans[0].start_s != 0 or self.spans[-1].end_s != self.duration_s:
            raise ValueError("Explicitly mark gaps through the entire recording")
        if any(a >= b for a, b in pairwise(self.beats)) or (
            self.beats and self.beats[-1] >= self.duration_s
        ):
            raise ValueError("Beats must increase within the recording")
        if len(set(self.acceptable)) != len(self.acceptable) or self.primary in self.acceptable:
            raise ValueError("Duplicate count")
        if self.status in ("unmetered", "unannotated"):
            if (
                self.primary
                or self.acceptable
                or self.beats
                or self.stability != "unknown"
                or any(s.bpm for s in self.spans)
            ):
                raise ValueError("No rate labels allowed")
        if self.status == "ambiguous" and (self.primary or len(self.acceptable) < 2):
            raise ValueError("Give at least two unranked counts")
        if (
            self.status == "clear"
            and self.primary is None
            and (
                self.stability == "steady"
                or (not any(s.bpm for s in self.spans) and len(self.beats) < 2)
            )
        ):
            raise ValueError("Missing clear reference")
        if self.spans[0].kind == "step":
            raise ValueError("Missing incoming tempo")
        for a, b in pairwise(self.spans):
            if a.end_s != b.start_s:
                raise ValueError("Overlapping spans or implicit gap")
            previous = a.end_bpm or a.bpm
            if b.kind == "step":
                if previous is None or previous == b.bpm:
                    raise ValueError("Step needs a known change")
            elif b.bpm and previous and b.bpm != previous:
                raise ValueError("Unmarked discontinuity")
        for s in self.spans:
            if s.kind == "gap" and s.exhaustive and self.status != "unmetered":
                raise ValueError("Unknown coverage cannot be exhaustive")
            if self.stability != "changing" and s.kind in ("step", "ramp"):
                raise ValueError("Conflicting stability")
            allowed = (self.primary,) if self.primary else self.acceptable
            if self.stability == "steady" and s.bpm and s.bpm not in allowed:
                raise ValueError("Conflicting steady rate")
        if self.stability == "changing" and all(s.kind == "stable" for s in self.spans):
            raise ValueError("Missing tempo change or gap")
        return self

    def average(self) -> float | None:
        if any(s.kind == "gap" for s in self.spans):
            return None
        return (
            sum(
                (b.time - a.time) * (a.bpm + b.bpm) / 2
                for s in self.spans
                for a, b in pairwise(s.knots())
            )
            / self.duration_s
        )


class Manifest(Record):
    version: Literal[1]
    items: tuple[Reference, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self) -> Self:
        families: dict[str, Split] = {}
        if len({r.item for r in self.items}) != len(self.items):
            raise ValueError("Duplicate item")
        for r in self.items:
            if families.setdefault(r.family, r.split) != r.split:
                raise ValueError("Recording family crosses splits")
        return self
