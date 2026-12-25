# SPDX-License-Identifier: GPL-3.0-only
"""Controlled changes in output seconds and paired, within-method residuals."""

from bisect import bisect_right
from collections.abc import Callable
from decimal import Decimal
from math import ceil
from statistics import median

import numpy as np
from numpy.typing import NDArray
from scipy.signal import resample_poly

from soniccontour import PCMSource
from soniccontour.models import Tempo

from .agreement import outside
from .annotations import Record
from .baseline import GRID, Method, Prediction, capabilities
from .events import Event, assign, detected, seconds_delta
from .metrics import Errors, errors, ratio


class Clock(Record):
    name: str
    offset: float = 0
    factor: float = 1
    start: float = 0
    end: float = 0
    ramp: bool = False
    gain_db: float = 0

    def speed(self, t: float) -> float:
        if not self.end:
            return self.factor
        if self.ramp:
            return 1 + (self.factor - 1) * min(
                1, max(0, (t - self.start) / (self.end - self.start))
            )
        return self.factor if self.start <= t < self.end else 1

    def source(self, t: float) -> float:
        if not self.end:
            return self.offset + t * self.factor
        width = self.end - self.start
        elapsed = min(width, max(0, t - self.start))
        area = elapsed**2 / (2 * width) + max(0, t - self.end) if self.ramp else elapsed
        return t + (self.factor - 1) * area

    def positions(self, t: NDArray[np.float64]) -> NDArray[np.float64]:
        if not self.end:
            return t * self.factor + self.offset
        width = self.end - self.start
        elapsed = np.clip(t - self.start, 0, width)
        area = elapsed**2 / (2 * width) + np.maximum(0, t - self.end) if self.ramp else elapsed
        return t + (self.factor - 1) * area

    def events(self) -> list[Event]:
        if not self.end:
            return []
        if self.ramp:
            return [Event(kind="ramp", start=self.start, end=self.end, before=1, after=self.factor)]
        return [
            Event(kind="step", start=self.start, before=1, after=self.factor),
            Event(kind="step", start=self.end, before=self.factor, after=1),
        ]


def clocks(source: PCMSource, excerpts_only: bool = False) -> tuple[list[Clock], list[str]]:
    seconds = len(source.samples) / source.sample_rate_hz
    plans: list[Clock] = []
    excluded: list[str] = []
    if not excerpts_only:
        plans.extend(
            [Clock(name="identity"), Clock(name="gain", gain_db=-6), Clock(name="resample")]
        )
        if source.samples.shape[1] == 2:
            plans.append(Clock(name="mono"))
        else:
            excluded.append("already-mono")
    if seconds >= 20:
        plans.extend(
            [
                Clock(name="first"),
                Clock(
                    name="last",
                    offset=(
                        len(source.samples)
                        - min(20 * source.sample_rate_hz, len(source.samples) // 2)
                    )
                    / source.sample_rate_hz,
                ),
            ]
        )
    else:
        excluded.append("short-excerpts")
    if not excerpts_only:
        plans.extend([Clock(name="faster", factor=1.05), Clock(name="slower", factor=0.90)])
        if seconds >= 44:
            plans.extend(
                [
                    Clock(name="step-return", start=10, end=30, factor=1.1),
                    Clock(name="accelerate", start=10, end=30, factor=1.15, ramp=True),
                    Clock(name="decelerate", start=10, end=30, factor=0.85, ramp=True),
                ]
            )
        else:
            excluded.append("short-variable-speed")
    return plans, excluded


def transform(source: PCMSource, clock: Clock) -> PCMSource:
    x, hz = source.samples, source.sample_rate_hz
    match clock.name:
        case "identity":
            return PCMSource(x.copy(), hz)
        case "gain":
            return PCMSource(x * np.float32(10 ** (clock.gain_db / 20)), hz)
        case "mono":
            return PCMSource(x.mean(axis=1, keepdims=True, dtype=np.float32), hz)
        case "resample":
            target = 16000 if hz != 16000 else 24000
            samples = resample_poly(x, target, hz, axis=0)
            return PCMSource(np.ascontiguousarray(samples, dtype=np.float32), target)
        case "first" | "last":
            i = round(clock.offset * hz)
            return PCMSource(x[i : i + min(20 * hz, len(x) // 2)].copy(), hz)
        case _:
            pass
    duration = clock.end + (len(x) / hz - clock.source(clock.end)) / clock.speed(clock.end)
    result = np.empty((max(1, round(duration * hz)), x.shape[1]), dtype=np.float32)
    # Interpolate both channels at identical fractional source frames.
    for i in range(0, len(result), 65536):
        block = result[i : i + 65536]
        u = clock.positions(np.arange(i, i + len(block), dtype=np.float64) / hz) * hz
        u = np.clip(u, 0, len(x) - 1)
        left = u.astype(np.int64)
        weight = (u - left)[:, None]
        block[:] = x[left] * (1 - weight) + x[np.minimum(len(x) - 1, left + 1)] * weight
    return PCMSource(result, hz)


def channel_flags(source: PCMSource) -> tuple[str, ...]:
    x = source.samples
    if x.shape[1] != 2:
        return ()
    power = np.mean(np.square(x, dtype=np.float64), axis=0)
    flags: list[str] = []
    if np.mean(np.square(x.mean(axis=1, dtype=np.float64))) < 0.02 * np.mean(power):
        flags.append("phase-cancellation")
    if max(power) > 4 * min(power):
        flags.append("channel-imbalance")
    return tuple(flags)


class Residual(Record):
    absolute_bpm: float | None = None
    relative: float | None = None
    state: str
    ratio: str | None = None
    crossing: bool = False


def residual(method: Method, before: float | None, after: float | None, factor: float) -> Residual:
    if not before:
        return Residual(state="new" if after else "missing")
    target = float(Decimal(str(before)) * Decimal(str(factor)))
    crossing = outside(method, target) != outside(method, before)
    if not after:
        return Residual(state="lost", crossing=crossing)
    return Residual(
        state="paired",
        absolute_bpm=abs(after - target),
        relative=abs(after - target) / target,
        ratio=ratio(after, target),
        crossing=crossing,
    )


class Grid(Record):
    absolute_bpm: Errors
    relative: Errors
    states: dict[str, int]
    flips: int
    crossings: int


def grid(values: list[Residual]) -> Grid:
    return Grid(
        absolute_bpm=errors([r.absolute_bpm for r in values if r.absolute_bpm is not None]),
        relative=errors([r.relative for r in values if r.relative is not None]),
        states={k: sum(r.state == k for r in values) for k in ("paired", "lost", "new", "missing")},
        flips=sum(r.ratio not in (None, "correct", "other") for r in values),
        crossings=sum(r.crossing for r in values),
    )


def timeline(pred: Prediction, duration: float) -> Callable[[float], float | None]:
    if pred.estimator == "soniccontour":
        return Tempo.model_validate(
            pred.model_dump(include={"changes", "average", "ramps", "quality"})
            | {"quality": pred.quality or 0}
        ).at
    ticks = pred.ticks
    intervals = [b - a for a, b in zip(ticks, ticks[1:], strict=False) if b <= duration]

    def at(t: float) -> float | None:
        i = bisect_right(ticks, t) - 1
        return 60 / median(intervals[max(0, i - 1) : i + 2]) if 0 <= i < len(intervals) else None

    return at


class Shift(Record):
    start_s: float
    end_s: float | None


class Boundaries(Record):
    shifts: tuple[Shift, ...]
    unmatched_original: tuple[Event, ...]
    unmatched_result: tuple[Event, ...]


def boundaries(a: list[Event], b: list[Event]) -> Boundaries:
    matches = assign(a, b, 4)
    return Boundaries(
        shifts=tuple(
            Shift(
                start_s=seconds_delta(b[j].start, a[i].start),
                end_s=seconds_delta(b[j].end or 0, a[i].end or 0) if a[i].end else None,
            )
            for i, j in matches.items()
        ),
        unmatched_original=tuple(v for i, v in enumerate(a) if i not in matches),
        unmatched_result=tuple(v for j, v in enumerate(b) if j not in matches.values()),
    )


class Response(Record):
    identical: bool | None = None
    catalog: Residual | None = None
    local: Grid | None = None
    imposed: Boundaries | None = None
    inconclusive: bool = False
    failure: bool = False


def response(
    a: Prediction, b: Prediction, clock: Clock, original_s: float, output_s: float
) -> Response:
    if a.failure or b.failure:
        return Response(failure=True, inconclusive=True)
    caps = capabilities(a.estimator)
    values: list[Residual] = []
    unstable = bool(detected(a))
    if caps.local or caps.tick_derived:
        at = timeline(a, original_s)
        samples = b.tick_local if caps.tick_derived else b.local
        rates: list[float] = []
        for i in range(ceil(output_s / GRID)):
            t = i * GRID
            u = clock.source(t)
            if u >= original_s:
                continue
            before = at(u)
            if before:
                rates.append(before)
            values.append(
                residual(
                    a.estimator, before, samples[i] if i < len(samples) else None, clock.speed(t)
                )
            )
        unstable |= not rates or len(rates) < 0.8 * len(values) or max(rates) > 1.04 * min(rates)
    return Response(
        identical=a == b if clock.name == "identity" else None,
        catalog=None if clock.end else residual(a.estimator, a.catalog, b.catalog, clock.factor),
        local=grid(values) if caps.local or caps.tick_derived else None,
        imposed=boundaries(clock.events(), detected(b)) if clock.end and caps.steps else None,
        inconclusive=unstable and bool(clock.end or clock.name in ("first", "last")),
    )
