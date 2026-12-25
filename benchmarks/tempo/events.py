# SPDX-License-Identifier: GPL-3.0-only
"""Assign native detections once, before stratifying by eligibility."""

from decimal import Decimal
from itertools import pairwise
from typing import Literal

import numpy as np
from scipy.optimize import linear_sum_assignment

from .annotations import Positive, Record, Reference, Seconds
from .baseline import Prediction

# Frozen default gates in seconds and percent. Mirror the detector's allowance
# for floating point noise at a threshold, without consulting predictions.
STEP_SECONDS = 8
CHANGE_PERCENT = 5
EPSILON = 1e-8
RAMP_SECONDS = 15
RECORDING_SECONDS = 30

type Kind = Literal["step", "ramp"]
type Eligibility = Literal["eligible", "short", "subthreshold", "short-and-subthreshold"]


class Event(Record):
    kind: Kind
    start: Seconds
    end: Seconds | None = None
    before: Positive
    after: Positive
    eligibility: Eligibility | None = None

    def distance(self, other: "Event", limit: float) -> float | None:
        if self.kind != other.kind or (self.after > self.before) != (other.after > other.before):
            return None
        if self.before == self.after or other.before == other.after:
            return None
        start = abs(seconds_delta(self.start, other.start))
        if start > limit:
            return None
        if self.kind == "step":
            return start
        if self.end is None or other.end is None:
            return None
        end = abs(seconds_delta(self.end, other.end))
        return start + end if end <= limit else None


def seconds_delta(a: float, b: float) -> float:
    return float(Decimal(str(a)) - Decimal(str(b)))


def _eligibility(short: bool, small: bool) -> Eligibility:
    if short:
        return "short-and-subthreshold" if small else "short"
    return "subthreshold" if small else "eligible"


def expected(ref: Reference) -> list[Event]:
    events: list[Event] = []
    for i, s in enumerate(ref.spans):
        if s.kind == "ramp" and s.bpm and s.end_bpm:
            short = (
                ref.duration_s < RECORDING_SECONDS or s.end_s - s.start_s < RAMP_SECONDS - EPSILON
            )
            small = abs(s.end_bpm - s.bpm) * 100 + EPSILON < CHANGE_PERCENT * s.bpm
            events.append(
                Event(
                    kind="ramp",
                    start=s.start_s,
                    end=s.end_s,
                    before=s.bpm,
                    after=s.end_bpm,
                    eligibility=_eligibility(short, small),
                )
            )
        if s.kind == "step" and s.bpm:
            prev = ref.spans[i - 1]
            before = prev.end_bpm or prev.bpm
            assert before
            short = min(prev.end_s - prev.start_s, s.end_s - s.start_s) < STEP_SECONDS - EPSILON
            # A return can close an excursion symmetrically, e.g. 120 -> 126 -> 120.
            returning = prev.kind == "step" and ref.spans[i - 2].bpm == s.bpm
            base = s.bpm if returning else before
            small = abs(s.bpm - before) * 100 + EPSILON < CHANGE_PERCENT * base
            events.append(
                Event(
                    kind="step",
                    start=s.start_s,
                    before=before,
                    after=s.bpm,
                    eligibility=_eligibility(short, small),
                )
            )
    return events


def detected(pred: Prediction) -> list[Event]:
    steps = [
        Event(kind="step", start=b.start_s, before=a.bpm, after=b.bpm)
        for a, b in pairwise(pred.changes)
        if b.kind == "step" and a.bpm and b.bpm
    ]
    return steps + [
        Event(
            kind="ramp",
            start=r.start_s,
            end=r.end_s,
            before=r.points[0].bpm,
            after=r.points[-1].bpm,
        )
        for r in pred.ramps
    ]


def assign(refs: list[Event], preds: list[Event], limit: float) -> dict[int, int]:
    """One forbidden pair costs more than every valid timing error combined."""
    if not refs or not preds:
        return {}
    penalty = 2 * limit * min(len(refs), len(preds)) + 1
    costs = np.full((len(refs), len(preds)), penalty, dtype=np.float64)
    for i, a in enumerate(refs):
        for j, b in enumerate(preds):
            distance = a.distance(b, limit)
            if distance is not None:
                costs[i, j] = distance
    rows, cols = linear_sum_assignment(costs)
    return {int(i): int(j) for i, j in zip(rows, cols, strict=True) if costs[i, j] < penalty}


class Comparison(Record):
    matched: tuple[tuple[Event, Event], ...]
    missed: tuple[Event, ...]
    extra: tuple[Event, ...]
    unverified: tuple[Event, ...]
    exhaustive_s: Seconds


def compare(ref: Reference, pred: Prediction, limit: float) -> Comparison:
    refs = expected(ref)
    preds = detected(pred)
    pairs = assign(refs, preds, limit)
    exhaustive = [s for s in ref.spans if s.exhaustive]
    extra: list[Event] = []
    unverified: list[Event] = []
    for j, event in enumerate(preds):
        if j in pairs.values():
            continue
        if event.end is None:
            known = any(s.start_s <= event.start < s.end_s for s in exhaustive)
        else:
            known = event.end <= ref.duration_s and not any(
                not s.exhaustive and event.start < s.end_s and event.end > s.start_s
                for s in ref.spans
            )
        (extra if known else unverified).append(event)
    return Comparison(
        matched=tuple((refs[i], preds[j]) for i, j in pairs.items()),
        missed=tuple(r for i, r in enumerate(refs) if i not in pairs),
        extra=tuple(extra),
        unverified=tuple(unverified),
        exhaustive_s=sum(s.end_s - s.start_s for s in exhaustive),
    )
