# SPDX-License-Identifier: GPL-3.0-only
"""Reproducible, path-free scores and a compact human review."""

from collections import defaultdict
from statistics import mean
from typing import Literal, Self

from pydantic import Field, model_validator

from .annotations import Manifest, Record
from .baseline import Capabilities, Method, capabilities
from .metrics import Rate, Row, Summary, summarize


class Results(Record):
    estimator: Method = "soniccontour"
    suite: Literal["smoke", "synthetic", "annotated", "development"]
    revision: str
    dirty: bool | None
    code_sha256: str
    manifest_sha256: str
    versions: dict[str, str]
    device: Literal["cpu"] = "cpu"
    seed: int | None
    settings: dict[str, float | None]
    protocol: dict[str, str]
    capabilities: Capabilities = Capabilities()
    rows: tuple[Row, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def check(self) -> Self:
        if self.capabilities != capabilities(self.estimator) or any(
            r.prediction.estimator != self.estimator for r in self.rows
        ):
            raise ValueError("Inconsistent estimator")
        manifest = Manifest(version=1, items=tuple(r.reference for r in self.rows))
        if len({r.split for r in manifest.items}) != 1:
            raise ValueError("Mixed splits")
        if any(
            (r.recipe is None) != (self.suite in ("annotated", "development"))
            or (r.reference.source == "generated") != (self.suite in ("smoke", "synthetic"))
            for r in self.rows
        ):
            raise ValueError("Inconsistent input mode")
        return self


class GenreMean(Record):
    groups: int
    tracks: int
    fraction: float | None


class Aggregates(Record):
    full: Summary
    common: Summary
    groups: dict[str, dict[str, Summary]]
    equal_genre: dict[str, GenreMean]


def _band(r: Row) -> str:
    bpm = r.reference.primary
    if not bpm:
        return "unspecified"
    for cutoff, band in ((65, "below-65"), (100, "65-100"), (140, "100-140"), (196, "140-196")):
        if bpm < cutoff:
            return band
    return "196-plus"


def _common(r: Row) -> bool:
    ref = r.reference
    rates = [p.bpm for s in ref.spans for p in s.knots()]
    if ref.primary:
        rates.append(ref.primary)
    rates.extend(ref.acceptable)
    return bool(rates) and all(65 <= bpm < 196 for bpm in rates)


def _macro(rates: list[Rate]) -> GenreMean:
    defined = [v.fraction for v in rates if v.fraction is not None]
    return GenreMean(
        groups=len(defined),
        tracks=sum(v.total for v in rates),
        fraction=mean(defined) if defined else None,
    )


def aggregate(rows: tuple[Row, ...]) -> Aggregates:
    groups: dict[str, dict[str, list[Row]]] = defaultdict(lambda: defaultdict(list))
    for row in rows:
        ref = row.reference
        transitions = (
            "+".join(sorted({s.kind for s in ref.spans if s.kind in ("step", "ramp")})) or "none"
        )
        for dimension, key in (
            ("corpus", ref.provenance),
            ("split", ref.split),
            ("genre", ref.genre),
            ("band", _band(row)),
            ("stability", ref.stability),
            ("transition", transitions),
            ("status", ref.status),
        ):
            groups[dimension][key].append(row)
    summaries = {
        name: {k: summarize(v) for k, v in subsets.items()} for name, subsets in groups.items()
    }
    genres = list(summaries["genre"].values())
    return Aggregates(
        full=summarize(list(rows)),
        common=summarize([r for r in rows if _common(r)]),
        groups=summaries,
        equal_genre={
            "steady_05": _macro([s.steady.within_05 for s in genres]),
            "accuracy1": _macro([s.steady.accuracy1 for s in genres]),
            "accuracy2": _macro([s.steady.accuracy2 for s in genres]),
            "coverage": _macro([s.steady.coverage for s in genres]),
        },
    )


def _number(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def _rate(value: Rate) -> str:
    if value.fraction is None:
        return "0/0 (n/a)"
    return f"{value.hits}/{value.total} ({value.fraction:.1%})"


def _ids(rows: list[Row]) -> str:
    return ", ".join(r.reference.item for r in rows[:12]) or "none"


def _catalog_table(results: Results, totals: Aggregates) -> list[str]:
    s = totals.full
    g = s.steady
    lines = [
        f"# CPU tempo benchmark · {results.estimator} · {results.suite}",
        "",
        f"Revision `{results.revision}`, dirty tree `{results.dirty}`, seed `{results.seed}`.",
        f"{s.count} inputs, {s.failures} failures, {s.abstentions} abstentions, {s.unannotated} unannotated.",
        "Groups are synthetic signal families. These results measure controlled behavior only."
        if results.seed is not None
        else f"Local annotations from the {results.rows[0].reference.split} split.",
        "Uncached PCM. Common range includes only items with all counts in [65, 196) BPM.",
        "Tick-derived local rates. Average and event detection unavailable."
        if results.capabilities.tick_derived
        else "Native timeline and transitions. Beat output unavailable."
        if results.capabilities.local
        else "Global only. Local rates, average, beats and event detection unavailable.",
        "",
        "## Clear steady catalog tempo",
        "",
        "| Group | Inputs | Within 0.5 BPM | Accuracy1 | Accuracy2 | Coverage |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for label, group in [
        ("All", s),
        ("Common range", totals.common),
        *totals.groups["genre"].items(),
    ]:
        x = group.steady
        lines.append(
            f"| {label} | {group.count} | {_rate(x.within_05)} | {_rate(x.accuracy1)} | {_rate(x.accuracy2)} | {_rate(x.coverage)} |"
        )
    macro = totals.equal_genre["steady_05"]
    lines.extend(
        [
            "",
            f"Equal group weight at 0.5 BPM (fraction) {_number(macro.fraction)} across {macro.groups} groups and {macro.tracks} eligible tracks.",
            f"Within 0.1 BPM {_rate(g.within_01)}, 1 BPM {_rate(g.within_1)}, 1% {_rate(g.percent_1)}.",
            f"Alternative rescues {_rate(g.rescued)}. Ambiguous accepted {_rate(s.ambiguous_accepted)}. Unmetered false positives {_rate(s.unmetered_false_positives)}.",
            f"Changing catalog with independent primary {_rate(s.changing.within_05)}.",
            f"All clear catalog labels including unknown stability, Accuracy1 {_rate(s.catalog.accuracy1)}.",
            "",
            "## Absolute BPM error",
            "",
            "| Target | Coverage | Mean | Median | P95 |",
            "|---|---:|---:|---:|---:|",
        ]
    )
    for label, m in (
        ("Steady catalog", g),
        ("Changing average", s.changing_average),
        ("Stable grid", s.stable),
        ("Ramp grid", s.ramp),
        ("Beat reference grid", s.beat_grid),
    ):
        if label == "Changing average" and not results.capabilities.average:
            continue
        if label.endswith("grid") and not (
            results.capabilities.local or results.capabilities.tick_derived
        ):
            continue
        e = m.absolute_bpm
        lines.append(
            f"| {label} | {_rate(m.coverage)} | {_number(e.mean)} | {_number(e.median)} | {_number(e.p95)} |"
        )
    if results.capabilities.beat_times:
        beats = s.beats
        lines += [
            "",
            f"Beat matching within ±70 ms on {beats.tracks} tracks. "
            f"Precision {_rate(beats.precision)}, recall {_rate(beats.recall)}, F1 {_number(beats.f1)}.",
        ]
    return lines


def _changes(s: Summary) -> list[str]:
    lines = [
        "",
        "## Changes",
        "",
        "| Event | ±s | Precision | Recall | F1 | Extra/h | Median / P95 start (s) | Median / P95 end (s) | Mean target error (BPM) |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for name, events in (("Step", s.steps), ("Ramp", s.ramps)):
        for t, d in events.items():
            end = f"{_number(d.end_s.median)} / {_number(d.end_s.p95)}" if d.end_s else "—"
            lines.append(
                f"| {name} | {t} | {_rate(d.precision)} | {_rate(d.recall)} | {_number(d.f1)} | {_number(d.false_per_hour)} | {_number(d.start_s.median)} / {_number(d.start_s.p95)} | {end} | {_number(d.after_bpm.mean)} |"
            )
    for name, d in (("Step", s.steps["2"]), ("Ramp", s.ramps["2"])):
        lines.extend(
            [
                "",
                f"{name} recall at ±2 s by eligibility. "
                + ", ".join(f"{k} {_rate(v)}" for k, v in d.recall_by_eligibility.items())
                + ".",
            ]
        )
    return lines


def markdown(results: Results, totals: Aggregates) -> str:
    s = totals.full
    lines = _catalog_table(results, totals)
    if s.steps:
        lines += _changes(s)
    lines.extend(
        [
            "",
            "## Review at ±2 seconds" if s.steps else "## Review",
            "",
            "First twelve IDs per category. Catalog errors are ordered by absolute BPM error.",
            "",
        ]
    )
    rows = results.rows
    if results.suite == "development":
        for reason in sorted(
            {r.reference.method for r in rows if r.reference.status == "unannotated"}
        ):
            affected = [r for r in rows if r.reference.method == reason]
            lines.append(f"- {reason} ({len(affected)} items) — {_ids(affected)}")
        for failure in sorted({r.prediction.failure for r in rows if r.prediction.failure}):
            affected = [r for r in rows if r.prediction.failure == failure]
            lines.append(f"- {failure} ({len(affected)} items) — {_ids(affected)}")
    for category, count in s.catalog.ratios.items():
        if category == "correct" or not count:
            continue
        worst = sorted(
            [r for r in rows if r.classification == category],
            key=lambda r: abs((r.prediction.catalog or 0) - (r.reference.primary or 0)),
            reverse=True,
        )
        lines.append(f"- {category} ({count}) — {_ids(worst)}")
    for label, subset in (
        ("Alternative rescue", [r for r in rows if r.rescued]),
        ("Unknown", [r for r in rows if r.prediction.status == "unknown"]),
        ("Failed", [r for r in rows if r.prediction.failure]),
        ("Extra events", [r for r in rows if r.transitions and r.transitions["2"].extra]),
        ("Missed events", [r for r in rows if r.transitions and r.transitions["2"].missed]),
    ):
        if label.endswith("events") and not s.steps:
            continue
        lines.append(f"- {label} ({len(subset)} items) — {_ids(subset)}")
    lines.extend(
        [
            "",
            "See `items.json` for settings, identities and outcomes, `aggregates.json` for all strata and `runtime.json` for timings and machine details.",
        ]
    )
    return "\n".join(lines) + "\n"


def comparison(groups: dict[Method, Aggregates]) -> str:
    table = [
        "# CPU tempo comparison",
        "",
        "Catalog scores use clear steady tracks. Common range [65, 196) BPM. False positives use unmetered controls. See each report for coverage and failure details.",
        "",
        "| Method | Inputs | Failures | Unknown | Within 0.5 BPM | Common ±0.5 | Accuracy1 | Accuracy2 | False positives |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for method, totals in groups.items():
        full = totals.full
        g = full.steady
        cells = " | ".join(
            _rate(r)
            for r in (
                g.within_05,
                totals.common.steady.within_05,
                g.accuracy1,
                g.accuracy2,
                full.unmetered_false_positives,
            )
        )
        table.append(
            f"| [{method}]({method}/report.md) | {full.count} | {full.failures} | {full.abstentions} | {cells} |"
        )
    table += [
        "",
        "## Beat references",
        "",
        "| Method | Grid coverage | Mean error (BPM) | Precision (±70 ms) | Recall | F1 |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for method, totals in groups.items():
        grid = totals.full.beat_grid
        b = totals.full.beats
        table.append(
            f"| {method} | {_rate(grid.coverage)} | {_number(grid.absolute_bpm.mean)} | "
            f"{_rate(b.precision)} | {_rate(b.recall)} | {_number(b.f1)} |"
        )
    return "\n".join(table) + "\n"
