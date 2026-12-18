# SPDX-License-Identifier: GPL-3.0-only
"""Fit an offline A/B plan on calibration reviews, then score held-out reviews."""

import argparse
import hashlib
import json
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from statistics import mean, median
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from examples.calibration_metrics import (
    Timing,
    compare,
    lost_at_marks,
    passage_level,
    summarize_errors,
    timing,
)
from soniccontour import PreparedTrack, Settings, Track, prepare
from soniccontour._experiment import FRACTIONS, Variant, score

Rating = Annotated[int, Field(strict=True, ge=1, le=10)]
Digest = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
Vote = Literal["A", "B", "tie", "unsure"]
_POLICY = "v0.2.0-control/1"
_MARGIN = 0.2
_MIN_TRACKS = 12


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, frozen=True, strict=True)


class Region(_Record):
    start_s: float = Field(ge=0)
    end_s: float = Field(gt=0)

    @model_validator(mode="after")
    def ordered(self) -> Self:
        if self.end_s <= self.start_s:
            raise ValueError("A passage must have positive duration.")
        return self


class Passage(Region):
    rating: Rating


class Mark(_Record):
    kind: Literal["step", "ramp"]
    start_s: float = Field(ge=0)
    end_s: float = Field(ge=0)

    @model_validator(mode="after")
    def shape(self) -> Self:
        if self.end_s < self.start_s or (self.end_s == self.start_s) != (self.kind == "step"):
            raise ValueError("Mark boundaries disagree with the shape.")
        return self


class Review(_Record):
    """Portable listener input. A calibration review needs no A/B vote."""

    format: Literal["soniccontour-review-1"]
    digest: Digest
    settings: Settings
    hysteresis: float = Field(ge=0, lt=0.5)
    variant: Variant
    candidate: Literal["A", "B"]
    global_rating: Rating
    passages: list[Passage] = Field(min_length=1)
    marks: list[Mark]
    regions: list[Region]
    volume_note: str = Field(max_length=500)
    intensity_vote: Vote | None
    timing_vote: Vote | None
    edited: bool
    plan_id: Digest | None

    @model_validator(mode="after")
    def consistent(self) -> Self:
        if len({(p.start_s, p.end_s) for p in self.passages}) != len(self.passages):
            raise ValueError("Duplicate passage.")
        if (self.intensity_vote is None) != (self.timing_vote is None):
            raise ValueError("Record both judgments or neither.")
        return self


class Entry(_Record):
    group: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,64}$")
    audio: Path
    review: Path


class Split(_Record):
    calibration: list[Entry] = Field(min_length=1)
    evaluation: list[Entry] = Field(min_length=1)

    @model_validator(mode="after")
    def distinct(self) -> Self:
        entries = self.calibration + self.evaluation
        for field in ("group", "audio", "review"):
            if len({getattr(e, field) for e in entries}) != len(entries):
                raise ValueError(f"Duplicate {field}. Use one recording per song family.")
        return self


@dataclass
class Sample:
    group: str
    review: Review
    prepared: PreparedTrack
    control: Track


def _fingerprint(value: object) -> str:
    payload = json.dumps(value, sort_keys=True, allow_nan=False, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def _samples(
    folder: Path, entries: list[Entry], seen: set[str], excluded: list[str]
) -> Iterator[Sample]:
    for entry in entries:
        review = Review.model_validate_json((folder / entry.review).read_bytes())
        path = folder / entry.audio
        with path.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        if digest != review.digest or digest in seen:
            raise ValueError(f"{entry.group}: recording mismatch or data leakage.")
        seen.add(digest)
        if review.edited:
            excluded.append(entry.group)
            continue
        prepared = prepare(path, review.settings)
        track = prepared.analyze()
        if any(
            m.end_s > track.file.duration_s
            for m in [*review.passages, *review.marks, *review.regions]
        ):
            raise ValueError(f"{entry.group}: annotation beyond recording.")
        yield Sample(entry.group, review, prepared, track)


class Errors(_Record):
    global_level: float
    global_error: float
    passage_levels: list[float]
    passage_error: float
    high_errors: list[float]


def _error(track: Track, review: Review) -> Errors:
    values = [passage_level(track, p.start_s, p.end_s) for p in review.passages]
    errors = [abs(a - p.rating) for a, p in zip(values, review.passages, strict=True)]
    return Errors(
        global_level=track.energy.global_level,
        global_error=abs(track.energy.global_level - review.global_rating),
        passage_levels=values,
        passage_error=mean(errors),
        high_errors=[e for e, p in zip(errors, review.passages, strict=True) if p.rating >= 9],
    )


class Summary(_Record):
    passage_mae: float
    global_mae: float
    high_passage_mae: float | None


def _average(rows: list[Errors]) -> Summary:
    high = [value for row in rows for value in row.high_errors]
    return Summary(
        passage_mae=mean(row.passage_error for row in rows),
        global_mae=mean(row.global_error for row in rows),
        high_passage_mae=mean(high) if high else None,
    )


class Trial(_Record):
    variant: Variant
    eligible: bool
    summary: Summary
    tracks: list[dict[str, object]]

    def rank(self) -> tuple[float, float, int, float]:
        v = self.variant
        return (
            self.summary.passage_mae,
            self.summary.global_mae,
            sum((v.onset, v.kick, v.bass, bool(v.fraction))),
            v.fraction,
        )


def _trial(samples: list[Sample], variant: Variant) -> Trial:
    rows: list[dict[str, object]] = []
    errors: list[Errors] = []
    eligible = True
    for sample in samples:
        track, details = score(sample.prepared, sample.review.settings, variant)
        metrics = compare(sample.control, track, sample.review.hysteresis)
        if not metrics["detector_identical"] or metrics["reversed_events"]:
            eligible = False
        errors.append(_error(track, sample.review))
        rows.append(
            dict(
                group=sample.group,
                diagnostics=details,
                stages=metrics["candidate"],
                **errors[-1].model_dump(),
            )
        )
    return Trial(variant=variant, eligible=eligible, tracks=rows, summary=_average(errors))


class Plan(_Record):
    format: Literal["soniccontour-plan-1"] = "soniccontour-plan-1"
    revision: str = _POLICY
    split_id: Digest
    calibration_digests: list[Digest]
    calibration_count: int
    calibration_complete: bool
    variant: Variant
    settings: Settings
    hysteresis: float = Field(ge=0, lt=0.5)
    rule: str = "passage MAE, global MAE, fewest adjustments, lower fraction"
    required_improvement: float = _MARGIN
    plan_id: Digest

    def fingerprint(self) -> str:
        return _fingerprint(self.model_dump(mode="json", exclude={"plan_id"}))


def fit(folder: Path, split: Split) -> tuple[Plan, dict[str, object]]:
    """Read calibration recordings only. Freeze the split and a single challenger."""
    excluded: list[str] = []
    seen: set[str] = set()
    samples = list(_samples(folder, split.calibration, seen, excluded))
    ratings = [s.review for s in samples]
    if not ratings:
        raise ValueError("No blind calibration reviews.")
    first = ratings[0]
    if any(
        (r.settings, r.hysteresis) != (first.settings, first.hysteresis) or r.plan_id is not None
        for r in ratings
    ):
        raise ValueError("Use matching baseline settings and unassigned calibration reviews.")
    levels = [
        s.control.file.integrated_lufs
        for s in samples
        if s.control.file.integrated_lufs is not None
    ]
    if not levels:
        raise ValueError("Calibration needs finite loudness measurements.")
    target = median(levels)
    trials = [_trial(samples, Variant(target_lufs=target, fraction=f)) for f in FRACTIONS]
    nonzero = [t for t in trials[1:] if t.eligible]
    second_round = [0.0]
    if nonzero:
        second_round.append(min(nonzero, key=Trial.rank).variant.fraction)
    for f in second_round:
        for cues in (
            {"onset": True},
            {"kick": True},
            {"bass": True},
            {"onset": True, "kick": True, "bass": True},
        ):
            trials.append(_trial(samples, Variant(target_lufs=target, fraction=f, **cues)))
    challengers = [t for t in trials[1:] if t.eligible]
    if not challengers:
        raise ValueError("All challengers changed detector timing or reversed a change.")
    best = min(challengers, key=Trial.rank)
    plan = Plan(
        plan_id="0" * 64,
        split_id=_fingerprint(split.model_dump(mode="json")),
        calibration_digests=sorted(seen),
        calibration_count=len(samples),
        calibration_complete=not excluded and all(len(r.passages) >= 3 for r in ratings),
        variant=best.variant,
        settings=first.settings,
        hysteresis=first.hysteresis,
    )
    plan = plan.model_copy(update={"plan_id": plan.fingerprint()})
    return plan, dict(
        plan=plan.model_dump(mode="json"),
        excluded=excluded,
        trials=[t.model_dump(mode="json") for t in trials],
        calibration_beats_control=best.rank() < trials[0].rank(),
    )


def _timing_summary(reports: list[Timing]) -> dict[str, object]:
    result: dict[str, object] = {
        "annotated_tracks": sum(t["evaluable"] for t in reports),
        "missed": sum(t["missed"] for t in reports),
        "extra": sum(t["extra"] for t in reports),
        "off_target": sum(t["off_target"] for t in reports),
    }
    for key in ("step", "ramp_start", "ramp_end"):
        errors = [v for t in reports for v in t[key]["errors_s"]]
        result[key] = {"count": len(errors), **summarize_errors(errors)}
    return result


def _timing_checks(before: list[Timing], after: list[Timing]) -> list[str]:
    reasons: list[str] = []
    if not all(t["evaluable"] for t in before):
        reasons.append("Incomplete timing annotations")
    for metric in ("missed", "extra", "off_target"):
        if any(b[metric] > a[metric] for a, b in zip(before, after, strict=True)):
            reasons.append(f"More {metric} lighting changes on at least one recording")
    for key in ("step", "ramp_start", "ramp_end"):
        a, b = (
            [abs(v) for t in reports for v in t[key]["errors_s"]] for reports in (before, after)
        )
        if not a or not b:
            reasons.append(f"Missing matched {key} evidence")
        elif median(b) > median(a) or max(b) > max(a):
            reasons.append(f"Higher {key} timing error")
    return reasons


def _preference(vote: Vote, candidate: str) -> str:
    if vote in {"tie", "unsure"}:
        return vote
    return "challenger" if vote == candidate else "control"


def evaluate(folder: Path, split: Split, plan: Plan) -> dict[str, object]:
    """Score only the frozen challenger. Never choose new parameters on these inputs."""
    if (
        plan.fingerprint() != plan.plan_id
        or plan.split_id != _fingerprint(split.model_dump(mode="json"))
        or plan.revision != _POLICY
        or plan.required_improvement != _MARGIN
    ):
        raise ValueError("Frozen plan, split or revision changed.")
    excluded: list[str] = []
    reasons: set[str] = set()
    rows: list[dict[str, object]] = []
    seen = set(plan.calibration_digests)
    votes: Counter[str] = Counter()
    light_votes: Counter[str] = Counter()
    original: list[Errors] = []
    adjusted: list[Errors] = []
    before: list[Timing] = []
    after: list[Timing] = []
    for sample in _samples(folder, split.evaluation, seen, excluded):
        r = sample.review
        if (
            r.plan_id != plan.plan_id
            or r.variant != plan.variant
            or r.settings != plan.settings
            or r.hysteresis != plan.hysteresis
        ):
            raise ValueError(f"{sample.group}: load the frozen plan before evaluating.")
        if r.intensity_vote is None or r.timing_vote is None:
            raise ValueError(f"{sample.group}: both blind judgments are required.")
        if len(r.passages) < 3:
            reasons.add("Fewer than three passages on an evaluation recording")
        candidate, details = score(sample.prepared, r.settings, plan.variant)
        metrics = compare(sample.control, candidate, r.hysteresis)
        if not metrics["detector_identical"] or metrics["reversed_events"]:
            reasons.add("Detector or event direction changed")
        if (
            metrics["collapsed_events"]
            or metrics["lost_visible_s"]
            or metrics["reversed_visible_s"]
        ):
            reasons.add("Inspect lost, collapsed or reversed lighting events")
        if set(metrics["candidate"]["rapid_reversals_s"]) - set(
            metrics["control"]["rapid_reversals_s"]
        ):
            reasons.add("Inspect new rapid reversals")
        if metrics["candidate"]["level_10_pct"] >= 99:
            reasons.add("Inspect saturation")
        if (
            candidate.energy.maximum == candidate.energy.minimum
            and sample.control.energy.maximum > sample.control.energy.minimum
        ):
            reasons.add("Inspect flattened contour")
        marks = [(m.kind, m.start_s, m.end_s) for m in r.marks]
        regions = [(m.start_s, m.end_s) for m in r.regions]
        lost = lost_at_marks(metrics["lost"], marks)
        if lost:
            reasons.add("Inspect lost lighting switches at marked changes")
        before.append(timing(sample.control, r.hysteresis, marks, regions))
        after.append(timing(candidate, r.hysteresis, marks, regions))
        original.append(_error(sample.control, r))
        adjusted.append(_error(candidate, r))
        intensity = _preference(r.intensity_vote, r.candidate)
        lights = (
            "identical"
            if metrics["lighting_identical"]
            else _preference(r.timing_vote, r.candidate)
        )
        votes[intensity] += 1
        light_votes[lights] += 1
        rows.append(
            dict(
                group=sample.group,
                diagnostics=details,
                control=original[-1].model_dump(),
                challenger=adjusted[-1].model_dump(),
                control_timing=before[-1],
                challenger_timing=after[-1],
                comparison=metrics,
                lost_at_marks=lost,
                intensity=intensity,
                lighting=lights,
            )
        )
    if (
        not plan.calibration_complete
        or min(plan.calibration_count, len(rows)) < _MIN_TRACKS
        or excluded
    ):
        reasons.add("Incomplete blind pilot")
    report: dict[str, object] = dict(
        plan_id=plan.plan_id,
        tracks=rows,
        count=len(rows),
        excluded=excluded,
        intensity_votes=dict(votes),
        timing_votes=dict(light_votes),
    )
    if rows:
        base = _average(original)
        candidate_summary = _average(adjusted)
        report.update(
            control=base.model_dump(),
            challenger=candidate_summary.model_dump(),
            control_timing=_timing_summary(before),
            challenger_timing=_timing_summary(after),
        )
        if base.passage_mae - candidate_summary.passage_mae < _MARGIN - 1e-9:
            reasons.add("Insufficient passage improvement")
        if candidate_summary.global_mae > base.global_mae:
            reasons.add("Higher global error")
        if votes["challenger"] <= votes["control"]:
            reasons.add("No intensity preference majority among decisive votes")
        if light_votes["control"] > light_votes["challenger"]:
            reasons.add("Listeners preferred control lighting timing")
        reasons.update(_timing_checks(before, after))
    report.update(
        reasons=sorted(reasons), recommendation="keep control" if reasons else "review with owner"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("fit", "evaluate"))
    parser.add_argument("split", type=Path, help="Local JSON manifest, with paths relative to it")
    parser.add_argument(
        "plan", type=Path, help="Create this frozen plan with fit or read it with evaluate"
    )
    parser.add_argument("report", type=Path, help="New local JSON file for the scorecard")
    args = parser.parse_args()
    try:
        split = Split.model_validate_json(args.split.read_bytes())
        if args.report.exists() or args.plan.resolve() == args.report.resolve():
            raise ValueError("Choose a new report filename distinct from the plan.")
        if args.action == "fit":
            plan, report = fit(args.split.parent, split)
            with args.plan.open("x", encoding="utf-8") as file:
                file.write(plan.model_dump_json(indent=2) + "\n")
        else:
            report = evaluate(
                args.split.parent, split, Plan.model_validate_json(args.plan.read_bytes())
            )
        with args.report.open("x", encoding="utf-8") as file:
            json.dump(report, file, indent=2, allow_nan=False)
            file.write("\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
