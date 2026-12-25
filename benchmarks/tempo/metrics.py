# SPDX-License-Identifier: GPL-3.0-only
"""Track denominators, fixed-grid local errors and transition diagnostics."""

from collections import Counter
from decimal import Decimal
from math import ceil
from typing import Literal

import numpy as np

from .annotations import Label, Record, Reference, Seconds
from .baseline import GRID, Prediction, capabilities
from .events import Comparison, Kind, compare
from .external import tick_grid
from .synthetic import Recipe

RATIOS = {
    "correct": (1, 1),
    "half": (1, 2),
    "double": (2, 1),
    "third": (1, 3),
    "triple": (3, 1),
    "2/3": (2, 3),
    "3/2": (3, 2),
}
ACCURACY2 = ("correct", "half", "double", "third", "triple")
LIMITS = (1, 2, 4)


def ratio(value: float, ref: float) -> str:
    # Cross multiply decimal inputs to keep both inclusive edges, even for thirds.
    for name, (n, d) in RATIOS.items():
        target = Decimal(str(ref)) * n
        if abs(Decimal(str(value)) * d - target) * 100 <= 4 * target:
            return name
    return "other"


class Errors(Record):
    count: int
    mean: Seconds | None
    median: Seconds | None
    p95: Seconds | None


def errors(values: list[float]) -> Errors:
    if not values:
        return Errors(count=0, mean=None, median=None, p95=None)
    return Errors(
        count=len(values),
        mean=float(np.mean(values)),
        median=float(np.median(values)),
        p95=float(np.percentile(values, 95)),
    )


class Rate(Record):
    hits: int
    total: int
    fraction: float | None


def rate(hits: int, total: int) -> Rate:
    return Rate(hits=hits, total=total, fraction=hits / total if total else None)


class Local(Record):
    coverage: Rate
    absolute_bpm: Errors


class Beats(Record):
    tracks: int
    precision: Rate
    recall: Rate
    f1: float | None


def _beats(tracks: int, hits: int, ticks: int, targets: int) -> Beats:
    return Beats(
        tracks=tracks,
        precision=rate(hits, ticks),
        recall=rate(hits, targets),
        f1=2 * hits / (ticks + targets) if targets else None,
    )


def beat_score(ref: Reference, pred: Prediction) -> Beats | None:
    """Match ordered beats once each, including both edges of the 70 ms window."""
    if not capabilities(pred.estimator).beat_times or ref.status != "clear" or len(ref.beats) < 2:
        return None
    margin = Decimal("0.070")
    targets = [Decimal(str(t)) for t in ref.beats]
    index = hits = count = 0
    for time in pred.ticks:
        tick = Decimal(str(time))
        if time >= ref.duration_s or not targets[0] - margin <= tick <= targets[-1] + margin:
            continue
        count += 1
        # Matching the earliest compatible pair leaves maximal room for later ticks.
        while index < len(targets) and targets[index] < tick - margin:
            index += 1
        if index < len(targets) and targets[index] <= tick + margin:
            hits += 1
            index += 1
    return _beats(1, hits, count, len(targets))


class Row(Record):
    reference: Reference
    prediction: Prediction
    recipe: Recipe | None
    input_sha256: Label | None
    sample_rate_hz: int | None
    channels: int | None
    annotation_sha256: Label
    classification: str | None
    rescued: bool
    exclusion: Literal["unannotated", "unmetered", "ambiguous", "no-representative"] | None
    transitions: dict[str, Comparison]
    beat_score: Beats | None = None


def evaluate(
    ref: Reference,
    pred: Prediction,
    recipe: Recipe | None,
    identity: str | None,
    hz: int | None,
    channels: int | None,
    annotation: str,
) -> Row:
    classification = None
    rescued = False
    exclusion = None
    if ref.status != "clear":
        exclusion = ref.status
    elif ref.primary is None:
        exclusion = "no-representative"
    else:
        classification = ratio(pred.catalog, ref.primary) if pred.catalog else pred.status
        rescued = classification != "correct" and any(
            ratio(v, ref.primary) == "correct" for v in pred.alternatives
        )
    return Row(
        reference=ref,
        prediction=pred,
        recipe=recipe,
        input_sha256=identity,
        sample_rate_hz=hz,
        channels=channels,
        annotation_sha256=annotation,
        classification=classification,
        rescued=rescued,
        exclusion=exclusion,
        beat_score=beat_score(ref, pred),
        transitions={str(t): compare(ref, pred, t) for t in LIMITS}
        if capabilities(pred.estimator).steps
        else {},
    )


class Global(Record):
    coverage: Rate
    abstentions: int
    failures: int
    within_01: Rate
    within_05: Rate
    within_1: Rate
    percent_1: Rate
    accuracy1: Rate
    accuracy2: Rate
    absolute_bpm: Errors
    ratios: dict[str, int]
    rescued: Rate


def catalog(rows: list[Row]) -> Global:
    rows = [row for row in rows if row.classification]
    counts = Counter(r.classification for r in rows)
    n = len(rows)
    pairs = [
        (Decimal(str(r.prediction.catalog)), Decimal(str(r.reference.primary)))
        for r in rows
        if r.prediction.catalog and r.reference.primary
    ]

    def within(bpm: str) -> Rate:
        return rate(sum(abs(v - t) <= Decimal(bpm) for v, t in pairs), n)

    return Global(
        coverage=rate(len(pairs), n),
        abstentions=counts["unknown"],
        failures=counts["failed"],
        within_01=within("0.1"),
        within_05=within("0.5"),
        within_1=within("1"),
        percent_1=rate(sum(abs(v - t) * 100 <= t for v, t in pairs), n),
        accuracy1=rate(counts["correct"], n),
        accuracy2=rate(sum(counts[c] for c in ACCURACY2), n),
        absolute_bpm=errors([float(abs(v - t)) for v, t in pairs]),
        ratios={c: counts[c] for c in (*RATIOS, "other", "unknown", "failed")},
        rescued=rate(sum(r.rescued for r in rows), n - counts["correct"]),
    )


def local(rows: list[Row], kind: Literal["stable", "ramp", "average", "beats"]) -> Local:
    values: list[float] = []
    total = 0
    for row in rows:
        ref = row.reference
        pred = row.prediction
        caps = capabilities(pred.estimator)
        if not (caps.average if kind == "average" else caps.local or caps.tick_derived):
            continue
        if ref.status != "clear":
            continue
        grid = pred.tick_local if caps.tick_derived else pred.local
        if kind == "beats":
            if len(ref.beats) >= 2:
                for i, target in enumerate(tick_grid(ref.beats, ref.duration_s)):
                    if target is not None:
                        total += 1
                        if i < len(grid) and (value := grid[i]) is not None:
                            values.append(abs(value - target))
            continue
        if kind == "average":
            target = ref.average()
            if target:
                total += 1
                if pred.average:
                    values.append(abs(pred.average - target))
            continue
        for s in ref.spans:
            if s.kind == "gap" or (s.kind == "ramp") != (kind == "ramp"):
                continue
            for i in range(ceil(s.start_s / GRID), ceil(s.end_s / GRID)):
                total += 1
                value = grid[i] if i < len(grid) else None
                expected = s.at(i * GRID)
                if value and expected:
                    values.append(abs(value - expected))
    return Local(coverage=rate(len(values), total), absolute_bpm=errors(values))


class Detection(Record):
    precision: Rate
    recall: Rate
    f1: float | None
    missed: int
    false_alarms: int
    unverified: int
    exhaustive_s: Seconds
    false_per_hour: float | None
    start_s: Errors
    end_s: Errors | None
    before_bpm: Errors
    after_bpm: Errors
    recall_by_eligibility: dict[str, Rate]


def detection(rows: list[Row], kind: Kind, limit: int) -> Detection:
    comparisons = [r.transitions[str(limit)] for r in rows]
    matches = [(a, b) for c in comparisons for a, b in c.matched if a.kind == kind]
    missed = [a for c in comparisons for a in c.missed if a.kind == kind]
    extra = sum(a.kind == kind for c in comparisons for a in c.extra)
    unverified = sum(a.kind == kind for c in comparisons for a in c.unverified)
    seconds = sum(c.exhaustive_s for c in comparisons)
    hits = len(matches)
    denominator = 2 * hits + extra + len(missed)
    groups = Counter(a.eligibility for a, _ in matches)
    misses = Counter(a.eligibility for a in missed)
    return Detection(
        precision=rate(hits, hits + extra),
        recall=rate(hits, hits + len(missed)),
        f1=2 * hits / denominator if denominator else None,
        missed=len(missed),
        false_alarms=extra,
        unverified=unverified,
        exhaustive_s=seconds,
        false_per_hour=extra * 3600 / seconds if seconds else None,
        start_s=errors([abs(a.start - b.start) for a, b in matches]),
        end_s=errors([abs(a.end - b.end) for a, b in matches if a.end and b.end])
        if kind == "ramp"
        else None,
        before_bpm=errors([abs(a.before - b.before) for a, b in matches]),
        after_bpm=errors([abs(a.after - b.after) for a, b in matches]),
        recall_by_eligibility={
            k: rate(groups[k], groups[k] + misses[k])
            for k in ("eligible", "short", "subthreshold", "short-and-subthreshold")
        },
    )


class Summary(Record):
    count: int
    failures: int
    abstentions: int
    unannotated: int
    unmetered_false_positives: Rate
    ambiguous_accepted: Rate
    steady: Global
    changing: Global
    catalog: Global
    average: Local
    changing_average: Local
    stable: Local
    ramp: Local
    beat_grid: Local
    beats: Beats
    steps: dict[str, Detection]
    ramps: dict[str, Detection]


def summarize(rows: list[Row]) -> Summary:
    if len({r.prediction.estimator for r in rows}) > 1:
        raise ValueError("Summarize one estimator at a time")
    controls = [r for r in rows if r.reference.status == "unmetered"]
    ambiguous = [r for r in rows if r.reference.status == "ambiguous"]
    changing = [r for r in rows if r.reference.stability == "changing"]
    beats = [r.beat_score for r in rows if r.beat_score is not None]
    return Summary(
        count=len(rows),
        failures=sum(r.prediction.status == "failed" for r in rows),
        abstentions=sum(r.prediction.status == "unknown" for r in rows),
        unannotated=sum(r.reference.status == "unannotated" for r in rows),
        unmetered_false_positives=rate(
            sum(r.prediction.catalog is not None for r in controls), len(controls)
        ),
        ambiguous_accepted=rate(
            sum(
                any(ratio(r.prediction.catalog, t) == "correct" for t in r.reference.acceptable)
                for r in ambiguous
                if r.prediction.catalog
            ),
            len(ambiguous),
        ),
        steady=catalog([r for r in rows if r.reference.stability == "steady"]),
        changing=catalog(changing),
        catalog=catalog(rows),
        average=local(rows, "average"),
        changing_average=local(changing, "average"),
        stable=local(rows, "stable"),
        ramp=local(rows, "ramp"),
        beat_grid=local(rows, "beats"),
        beats=_beats(
            len(beats),
            sum(b.recall.hits for b in beats),
            sum(b.precision.total for b in beats),
            sum(b.recall.total for b in beats),
        ),
        steps={str(t): detection(rows, "step", t) for t in LIMITS}
        if rows and rows[0].transitions
        else {},
        ramps={str(t): detection(rows, "ramp", t) for t in LIMITS}
        if rows and rows[0].transitions
        else {},
    )
