# SPDX-License-Identifier: GPL-3.0-only
"""Independent reference validation, denominators and matching counterexamples."""

from math import inf, nan

import pytest
from pydantic import ValidationError

from benchmarks.tempo.annotations import Manifest, Point, Reference, Span
from benchmarks.tempo.baseline import Prediction, Section
from benchmarks.tempo.events import Event, assign, compare, expected
from benchmarks.tempo.metrics import Row, evaluate, ratio, summarize
from benchmarks.tempo.report import aggregate


def reference(**changes: object) -> Reference:
    return Reference.model_validate(
        dict(
            item="a",
            family="record",
            genre="rock",
            split="pilot",
            source="recording",
            duration_s=20,
            status="clear",
            stability="steady",
            primary=128,
            method="tap",
            provenance="panel",
            spans=(Span(kind="stable", start_s=0, end_s=20, bpm=128, exhaustive=True),),
        )
        | changes
    )


def row(pred: Prediction, **changes: object) -> Row:
    return evaluate(reference(**changes), pred, None, None, None, None, "a" * 64)


def ok(bpm: float) -> Prediction:
    return Prediction(status="ok", catalog=bpm)


@pytest.mark.parametrize(
    "changes",
    [
        dict(item="C:/name"),
        dict(origin_s=1),
        dict(duration_s=inf),
        dict(primary=0),
        dict(primary=nan),
        dict(primary=120),
        dict(acceptable=(128,)),
        dict(beats=(1, 1)),
        dict(beats=(-1,)),
        dict(beats=(5, 2)),
        dict(beats=(20,)),
        dict(status="unmetered"),
        dict(status="unannotated"),
        dict(status="ambiguous"),
        dict(stability="changing"),
        dict(spans=(Span(kind="stable", start_s=1, end_s=20, bpm=128),)),
        dict(
            spans=(
                Span(kind="stable", start_s=0, end_s=12, bpm=128),
                Span(kind="gap", start_s=10, end_s=20),
            )
        ),
        dict(
            spans=(
                Span(kind="stable", start_s=0, end_s=10, bpm=128),
                Span(kind="stable", start_s=10, end_s=20, bpm=130),
            )
        ),
        dict(spans=(Span(kind="gap", start_s=0, end_s=20, exhaustive=True),)),
    ],
)
def test_bad_references(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        reference(**changes)


def test_manifest_and_motion_validation() -> None:
    with pytest.raises(ValidationError, match="Duplicate"):
        Manifest(version=1, items=(reference(), reference()))
    with pytest.raises(ValidationError, match="family"):
        Manifest(version=1, items=(reference(), reference(item="b", split="holdout")))
    for point in (Point(time=21, bpm=110), Point(time=5, bpm=130)):
        with pytest.raises(ValidationError):
            Span(kind="ramp", start_s=0, end_s=20, bpm=100, end_bpm=120, points=(point,))
    with pytest.raises(ValidationError):
        Span(kind="gap", start_s=0, end_s=0)


@pytest.mark.parametrize("value", [0, -1, nan, inf, None])
def test_invalid_predictions(value: float | None) -> None:
    with pytest.raises(ValidationError):
        Prediction(status="ok", catalog=value)
    with pytest.raises(ValidationError):
        Prediction(status="unknown", local=(120,))
    with pytest.raises(ValidationError):
        Prediction(status="failed")


@pytest.mark.parametrize(
    "value,kind",
    [
        (120, "correct"),
        (60, "half"),
        (240, "double"),
        (40, "third"),
        (360, "triple"),
        (80, "2/3"),
        (180, "3/2"),
        (100, "other"),
    ],
)
def test_ratios(value: float, kind: str) -> None:
    for factor in (0.96, 1.04):
        assert ratio(round(value * factor, 6), 120) == kind
    g = summarize(
        [row(ok(value), primary=120, spans=(Span(kind="gap", start_s=0, end_s=20),))]
    ).steady
    assert g.accuracy2.hits == int(kind not in ("other", "2/3", "3/2"))


def test_inclusive_unrounded_limits_and_missing_values() -> None:
    g = summarize(
        [
            row(ok(v))
            for v in (127.9, 128.1, 128.100001, 127.5, 128.5, 127, 129, 129.28, 133.12, 133.12001)
        ]
    ).steady
    assert [r.hits for r in (g.within_01, g.within_05, g.within_1, g.percent_1, g.accuracy1)] == [
        2,
        5,
        7,
        8,
        9,
    ]
    half = row(Prediction(status="ok", catalog=64, alternatives=(128,)))
    missing = row(Prediction(status="unknown"))
    failed = row(Prediction(status="failed", failure="analysis"))
    scores = summarize([half, missing, failed])
    g = scores.steady
    assert (g.accuracy1.hits, g.accuracy2.hits, g.ratios["half"], g.rescued.hits) == (0, 1, 1, 1)
    assert g.coverage.fraction == 1 / 3 and g.abstentions == g.failures == 1
    assert g.absolute_bpm.p95 == g.absolute_bpm.mean == 64
    assert scores.stable.coverage.total == 120 and scores.stable.absolute_bpm.mean is None
    assert scores.ramp.coverage.fraction is None
    assert scores.steps["2"].f1 is None
    assert summarize([]).steady.within_05.fraction is None


def test_controls_ambiguity_and_equal_weighting() -> None:
    gap = Span(kind="gap", start_s=0, end_s=20)
    control = row(ok(120), status="unmetered", primary=None, stability="unknown", spans=(gap,))
    ambiguous = row(ok(64), status="ambiguous", primary=None, acceptable=(64, 128))
    summary = summarize([control, ambiguous])
    assert summary.unmetered_false_positives.hits == summary.ambiguous_accepted.hits == 1
    assert summary.steady.coverage.total == summary.stable.coverage.total == 0
    totals = aggregate((row(ok(128)), row(ok(128), item="b"), row(ok(64), item="c", genre="jazz")))
    assert totals.full.steady.within_05.fraction == 2 / 3
    assert totals.equal_genre["steady_05"].fraction == 0.5


def step(t: float) -> Event:
    return Event(kind="step", start=t, before=100, after=110)


def test_assignment_maximizes_count_then_minimizes_time() -> None:
    refs = [step(2), step(4)]
    assert assign(refs, [step(3.2)], 2) == {1: 0}
    assert assign(refs, [step(3.2), step(6)], 2) == {0: 0, 1: 1}
    assert assign(refs, [step(2), step(2)], 1) in ({0: 0}, {0: 1})
    assert assign(refs, [Event(kind="step", start=2, before=110, after=100)], 2) == {}
    ramp = Event(kind="ramp", start=2, end=18, before=100, after=110)
    assert not assign([ramp], [step(2)], 1)
    for end in (None, 20.01):
        assert not assign([ramp], [ramp.model_copy(update={"end": end})], 2)
    assert assign([ramp], [ramp.model_copy(update={"start": 0, "end": 20})], 2) == {0: 0}


def test_partial_local_grid_and_extra_events() -> None:
    spans = (
        Span(kind="stable", start_s=0, end_s=5, bpm=128, exhaustive=True),
        Span(kind="gap", start_s=5, end_s=20),
    )
    pred = Prediction(
        status="ok",
        catalog=128,
        average=128,
        local=(127,) * 10 + (80,) * 30,
        changes=(
            Section(kind="stable", start_s=0, end_s=3, bpm=128),
            Section(kind="step", start_s=3, end_s=5, bpm=130),
            Section(kind="step", start_s=5, end_s=20, bpm=100),
        ),
    )
    result = summarize([row(pred, spans=spans)])
    assert result.stable.absolute_bpm.mean == 1 and result.stable.coverage.total == 10
    assert result.average.coverage.total == 0
    d = result.steps["2"]
    assert d.false_per_hour == 720 and d.false_alarms == d.unverified == 1
    assert d.precision.fraction == 0 and d.recall.fraction is None


def test_step_rate_boundary_and_independent_representative() -> None:
    spans = (
        Span(kind="stable", start_s=0, end_s=10, bpm=120, exhaustive=True),
        Span(kind="step", start_s=10, end_s=20, bpm=126, exhaustive=True),
    )
    pred = Prediction(
        status="ok",
        catalog=120,
        average=123,
        local=(120,) * 20 + (126,) * 20,
        changes=(
            Section(kind="stable", start_s=0, end_s=12, bpm=120),
            Section(kind="step", start_s=12, end_s=20, bpm=125),
        ),
    )
    scores = summarize([row(pred, spans=spans, stability="changing", primary=None)])
    assert scores.catalog.coverage.total == 0 and scores.changing_average.absolute_bpm.mean == 0
    assert scores.stable.absolute_bpm.mean == 0
    assert scores.steps["1"].missed == scores.steps["1"].false_alarms == 1
    assert scores.steps["2"].after_bpm.mean == 1 and scores.steps["2"].start_s.mean == 2
    assert scores.steps["2"].recall_by_eligibility["eligible"].hits == 1
    assert (
        summarize(
            [row(pred, spans=spans, stability="changing", primary=120)]
        ).changing.within_05.hits
        == 1
    )


def test_ramp_and_step_eligibility() -> None:
    ramp = Span(
        kind="ramp", start_s=0, end_s=15, bpm=100, end_bpm=120, points=(Point(time=10, bpm=105),)
    )
    ref = reference(
        spans=(ramp, Span(kind="step", start_s=15, end_s=20, bpm=121)),
        stability="changing",
        primary=None,
    )
    assert ramp.at(12.5) == 112.5 and ramp.at(15) is None
    assert ref.average() == (1025 + 562.5 + 605) / 20
    assert [e.eligibility for e in expected(ref)] == ["short", "short-and-subthreshold"]
    assert len(compare(ref, Prediction(status="unknown"), 2).missed) == 2
