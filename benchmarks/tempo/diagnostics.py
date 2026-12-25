# SPDX-License-Identifier: GPL-3.0-only
"""Explain primary misses without changing any score or event assignment."""

from collections import defaultdict
from decimal import Decimal
from math import ceil

from .annotations import Record
from .events import Event, assign
from .metrics import LIMITS, Rate, Row, catalog, rate


def close(a: float, b: float) -> bool:
    return abs(Decimal(str(a)) - Decimal(str(b))) <= Decimal("0.5")


class Miss(Record):
    item: str
    ratio: str
    rescue_05: bool | None
    rescue_4pct: bool | None


class Bin(Record):
    count: int
    steady_05: Rate
    steady_4pct: Rate
    ambiguous: Rate
    half_double: Rate


class Review(Record):
    selected: int
    caught_05: Rate
    caught_4pct: Rate


class Quality(Record):
    bins: tuple[Bin, ...]
    absent: int
    failed: int
    lowest_percent: dict[str, Review]


class Offset(Record):
    item: str
    expected: Event
    observed: Event | None
    start_shift_s: float | None
    end_shift_s: float | None


class Diagnostics(Record):
    misses: tuple[Miss, ...]
    quality: Quality | None
    event_recall: dict[str, dict[str, Rate]]
    missed_at_2s: tuple[Offset, ...]


def _bin(rows: list[Row]) -> Bin:
    score = catalog([r for r in rows if r.reference.stability == "steady"])
    return Bin(
        count=len(rows),
        steady_05=score.within_05,
        steady_4pct=score.accuracy1,
        ambiguous=rate(sum(r.reference.status == "ambiguous" for r in rows), len(rows)),
        half_double=rate(score.ratios["half"] + score.ratios["double"], score.coverage.total),
    )


def quality(rows: tuple[Row, ...]) -> Quality:
    bins: list[list[Row]] = [[] for _ in range(5)]
    ranked: list[tuple[float, str, Row]] = []
    absent = failed = 0
    for row in rows:
        q = row.prediction.quality
        if row.prediction.failure:
            failed += 1
        elif q is None:
            absent += 1
        else:
            bins[min(4, int(q * 5))].append(row)
            if row.reference.stability == "steady" and row.classification:
                ranked.append((q, row.reference.item, row))
    ranked.sort(key=lambda t: t[:2])
    total = catalog([r for _, _, r in ranked])
    reviews: dict[str, Review] = {}
    for p in (5, 10, 20):
        subset = [r for _, _, r in ranked[: ceil(len(ranked) * p / 100)]]
        score = catalog(subset)
        reviews[str(p)] = Review(
            selected=len(subset),
            caught_05=rate(len(subset) - score.within_05.hits, len(ranked) - total.within_05.hits),
            caught_4pct=rate(
                len(subset) - score.accuracy1.hits, len(ranked) - total.accuracy1.hits
            ),
        )
    return Quality(
        bins=tuple(_bin(b) for b in bins), absent=absent, failed=failed, lowest_percent=reviews
    )


def band(bpm: float | None) -> str:
    if not bpm:
        return "unspecified"
    for cutoff, name in ((65, "below-65"), (100, "65-100"), (140, "100-140"), (196, "140-196")):
        if bpm < cutoff:
            return name
    return "196-plus"


def _strata(row: Row, event: Event) -> tuple[str, ...]:
    span = next(s for s in row.reference.spans if s.start_s == event.start)
    seconds = span.end_s - span.start_s
    pct = abs(event.after / event.before - 1) * 100
    return (
        "up" if event.after > event.before else "down",
        "below-5pct" if pct < 5 - 1e-8 else "5-10pct" if pct < 10 - 1e-8 else "10pct-plus",
        "below-8s" if seconds < 8 - 1e-8 else "8-15s" if seconds < 15 - 1e-8 else "15s-plus",
        "incoming-" + band(event.before),
        "outgoing-" + band(event.after),
        str(event.eligibility),
    )


def diagnose(rows: tuple[Row, ...]) -> Diagnostics:
    misses: list[Miss] = []
    offsets: list[Offset] = []
    groups: dict[str, dict[str, list[bool]]] = {}
    for row in rows:
        pred, ref = row.prediction, row.reference
        if ref.primary and row.classification:
            miss05 = not pred.catalog or not close(pred.catalog, ref.primary)
            miss4 = row.classification != "correct"
            if miss05 or miss4:
                misses.append(
                    Miss(
                        item=ref.item,
                        ratio=row.classification,
                        rescue_05=any(close(v, ref.primary) for v in pred.alternatives)
                        if miss05
                        else None,
                        rescue_4pct=row.rescued if miss4 else None,
                    )
                )
        if not row.transitions:
            continue
        for limit in LIMITS:
            comparison = row.transitions[str(limit)]
            strata = groups.setdefault(str(limit), defaultdict(list))
            for event, hit in [
                *((e, True) for e, _ in comparison.matched),
                *((e, False) for e in comparison.missed),
            ]:
                for key in _strata(row, event):
                    strata[event.kind + "/" + key].append(hit)
        # Pair only leftover events for diagnosis. Never relax the scoring window.
        c = row.transitions["2"]
        extras = [*c.extra, *c.unverified]
        nearby = assign(list(c.missed), extras, ref.duration_s)
        for i, event in enumerate(c.missed):
            other = extras[nearby[i]] if i in nearby else None
            offsets.append(
                Offset(
                    item=ref.item,
                    expected=event,
                    observed=other,
                    start_shift_s=other.start - event.start if other else None,
                    end_shift_s=other.end - event.end
                    if other and other.end and event.end
                    else None,
                )
            )
    return Diagnostics(
        misses=tuple(misses),
        quality=quality(rows) if rows[0].prediction.estimator == "soniccontour" else None,
        event_recall={
            t: {k: rate(sum(v), len(v)) for k, v in g.items()} for t, g in groups.items()
        },
        missed_at_2s=tuple(offsets),
    )


def details(data: Diagnostics) -> str:
    lines = [
        "",
        "## Error diagnostics",
        "",
        "Exported alternatives only. Missing candidates reveal nothing about the internal search.",
        "",
    ]
    for label, values in (
        ("±0.5 BPM", [m.rescue_05 for m in data.misses]),
        ("±4%", [m.rescue_4pct for m in data.misses]),
    ):
        lines.append(
            f"- {label} alternative matches on catalog misses — {values.count(True)}/{len(values) - values.count(None)}"
        )
    if q := data.quality:
        lines.extend(
            [
                "",
                "### Periodicity and review",
                "",
                "| Quality | Items | Steady ±0.5 | Ambiguous | Steady half/double |",
                "|---|---:|---:|---:|---:|",
            ]
        )
        for i, b in enumerate(q.bins):
            cells = " | ".join(
                f"{r.hits}/{r.total}" for r in (b.steady_05, b.ambiguous, b.half_double)
            )
            lines.append(f"| {i / 5:.1f}–{(i + 1) / 5:.1f} | {b.count} | {cells} |")
        lines.extend(
            [
                "",
                f"Absent scores {q.absent}, failures {q.failed}. Round review counts up and break ties by ID.",
                "",
            ]
        )
        for p, r in q.lowest_percent.items():
            lines.append(
                f"- Lowest {p}% ({r.selected} scored steady items) catch {r.caught_05.hits}/{r.caught_05.total} misses at ±0.5 BPM and {r.caught_4pct.hits}/{r.caught_4pct.total} at ±4%."
            )
    lines.extend(
        [
            "",
            "See `diagnostics.json` for individual misses, event strata and signed offsets for remaining same-direction detections.",
            "",
        ]
    )
    return "\n".join(lines)
