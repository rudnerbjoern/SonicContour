# SPDX-License-Identifier: GPL-3.0-only
"""SonicContour adapter. Only PCM crosses the estimation boundary."""

from itertools import pairwise
from math import ceil
from typing import Literal, Self

from pydantic import Field, model_validator

from soniccontour import PCMSource, analyze_pcm

from .annotations import Point, Positive, Record, Seconds

GRID = 0.5
type External = Literal["percival", "multifeature", "degara"]
type Method = Literal["soniccontour", "ellis"] | External
METHODS: tuple[Method, ...] = ("soniccontour", "percival", "ellis", "multifeature", "degara")


class Capabilities(Record):
    catalog: bool = True
    average: bool = True
    local: bool = True
    steps: bool = True
    ramps: bool = True
    beat_times: bool = False
    tick_derived: bool = False


def capabilities(method: Method) -> Capabilities:
    if method == "soniccontour":
        return Capabilities()
    ticks = method in ("multifeature", "degara")
    return Capabilities(
        average=False, local=False, steps=False, ramps=False, beat_times=ticks, tick_derived=ticks
    )


class Section(Record):
    start_s: Seconds
    end_s: Positive
    kind: Literal["stable", "step"]
    bpm: Positive | None

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.start_s >= self.end_s:
            raise ValueError("Invalid section")
        return self


class Ramp(Record):
    start_s: Seconds
    end_s: Positive
    direction: Literal["up", "down"]
    points: tuple[Point, ...] = Field(min_length=2)

    @model_validator(mode="after")
    def check(self) -> Self:
        if (
            self.start_s != self.points[0].time
            or self.end_s != self.points[-1].time
            or any(a.time >= b.time for a, b in pairwise(self.points))
        ):
            raise ValueError("Invalid ramp boundaries")
        return self


type Failure = Literal[
    "missing-input", "identity", "decode", "duration", "analysis", "invalid-output", "generation"
]


class Prediction(Record):
    estimator: Method = "soniccontour"
    status: Literal["ok", "unknown", "failed"]
    catalog: Positive | None = None
    main: Positive | None = None
    average: Positive | None = None
    quality: float | None = Field(default=None, ge=0, le=1)
    meaning: Literal["uncalibrated periodicity", "tick confidence"] | None = None
    confidence: float | None = None
    ticks: tuple[Seconds, ...] = ()
    tick_local: tuple[Positive | None, ...] = ()
    alternatives: tuple[Positive, ...] = ()
    changes: tuple[Section, ...] = ()
    ramps: tuple[Ramp, ...] = ()
    local: tuple[Positive | None, ...] = ()
    failure: Failure | None = None

    @model_validator(mode="after")
    def check(self) -> Self:
        caps = capabilities(self.estimator)
        if self.meaning != (
            "uncalibrated periodicity"
            if self.quality is not None
            else "tick confidence"
            if self.confidence is not None
            else None
        ):
            raise ValueError("Inconsistent score meaning")
        if self.alternatives and self.estimator not in ("soniccontour", "ellis"):
            raise ValueError("Unexpected alternatives")
        if self.estimator != "soniccontour" and (
            self.main
            or self.average
            or self.changes
            or self.ramps
            or self.local
            or self.quality is not None
        ):
            raise ValueError("Unsupported native output")
        if self.confidence is not None and self.estimator != "multifeature":
            raise ValueError("Only multifeature supplies tick confidence")
        if (self.ticks or self.tick_local) and not caps.beat_times:
            raise ValueError("Unsupported ticks")
        if any(a >= b for a, b in pairwise(self.ticks)):
            raise ValueError("Nonmonotone ticks")
        if self.status == "failed" and (
            self.ticks or self.tick_local or self.confidence is not None
        ):
            raise ValueError("Failed analysis has no beat outputs")
        if (self.status == "ok") != (self.catalog is not None) or (self.status == "failed") != (
            self.failure is not None
        ):
            raise ValueError("Inconsistent outcome")
        if self.status != "ok" and (
            self.main
            or self.average
            or self.changes
            or self.ramps
            or self.alternatives
            or any(self.local)
        ):
            raise ValueError("Missing tempo cannot imply an estimate")
        if self.status == "failed" and (self.local or self.quality is not None):
            raise ValueError("Failed analysis has no outputs")
        return self


def estimate(source: PCMSource, device: Literal["cpu", "cuda"] = "cpu") -> Prediction:
    track = analyze_pcm(source, device=device)
    tempo = track.bpm
    catalog = track.summary().bpm
    duration = len(source.samples) / source.sample_rate_hz
    return Prediction(
        status="unknown" if catalog is None else "ok",
        catalog=catalog,
        main=tempo.main,
        average=tempo.average,
        quality=tempo.quality,
        meaning="uncalibrated periodicity",
        alternatives=tempo.alternatives,
        changes=tuple(Section.model_validate(s.model_dump()) for s in tempo.changes),
        ramps=tuple(Ramp.model_validate(r.model_dump(exclude={"kind"})) for r in tempo.ramps),
        local=tuple(tempo.at(i * GRID) for i in range(ceil(duration / GRID))),
    )
