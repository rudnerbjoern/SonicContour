# SPDX-License-Identifier: GPL-3.0-only
"""Controlled source timelines for blind intensity and lighting comparisons."""

import json

import pytest

from examples.calibration_metrics import compare, lost_at_marks, passage_level, timing
from soniccontour import Change, Track
from soniccontour.models import FlowPoint


def _track(
    base: Track, samples: list[tuple[float, float]], events: tuple[Change, ...] = ()
) -> Track:
    """Supply synthetic anchors using the demo's six-second prefix."""
    points = tuple(FlowPoint(time=s, level=v, activity=0, relative=50) for s, v in samples)
    return base.model_copy(
        update={
            "file": base.file.model_copy(update={"duration_s": 6}),
            "energy": base.energy.model_copy(update={"flow": points, "changes": events}),
        }
    )


def _rise(track: Track, start: float, end: float, target: float) -> Change:
    return track.energy.changes[1].model_copy(
        update={
            "kind": "ramp" if end > start else "step",
            "time": (start + end) / 2,
            "start_s": start,
            "end_s": end,
            "duration_s": end - start,
            "before": 7,
            "after": target,
            "delta": target - 7,
        }
    )


def test_passage_median_is_half_open(demo_track: Track) -> None:
    track = _track(demo_track, [(0, 1), (1, 3)])
    assert passage_level(track, 0.7, 0.8) == pytest.approx(2.49)
    assert passage_level(track, 0.7, 0.701) == 2.4
    with pytest.raises(ValueError):
        passage_level(track, 0, 7)


def test_stage_durations_and_shifted_thresholds(demo_track: Track) -> None:
    control = _track(demo_track, [(0, 8), (1, 10)])
    candidate = _track(demo_track, [(0, 8), (2, 10)])
    report = compare(control, candidate)
    json.dumps(report, allow_nan=False)
    assert report["detector_identical"]
    assert not report["lighting_identical"]
    assert not report["lost"] and not report["added"]
    # The 8.7 and 9.7 thresholds are reached at 0.35 and 0.85 in the control.
    assert report["control"]["level_9_s"] == pytest.approx(0.5)
    assert report["control"]["level_10_s"] == pytest.approx(5.15)
    assert report["candidate"]["level_9_pct"] == pytest.approx(100 / 6)
    assert report["candidate"]["level_10_pct"] == pytest.approx(430 / 6)
    assert [point["shift_s"] for point in report["shifted"]] == pytest.approx([0.35, 0.85])
    assert [point["threshold"] for point in report["shifted"]] == [8.5, 9.5]
    assert compare(control, control)["lighting_identical"]
    assert not compare(_track(demo_track, [(0, 7)]), _track(demo_track, [(0, 8)]))[
        "lighting_identical"
    ]


def test_flicker_and_disappearing_events(demo_track: Track) -> None:
    flat = _track(demo_track, [(0, 7)])
    pulse = _track(demo_track, [(0, 7), (0.1, 8), (0.2, 7)])
    flicker = compare(flat, pulse)
    assert flicker["candidate"]["rapid_reversals_s"] == pytest.approx([0.17])
    assert [e["direction"] for e in flicker["added"]] == ["up", "down"]
    rise = _track(demo_track, [(0, 7), (2, 10)], (_rise(demo_track, 1, 1, 10),))
    collapsed = _track(demo_track, [(0, 7)], (_rise(demo_track, 1, 1, 7),))
    report = compare(rise, collapsed)
    assert report["collapsed_events"] == report["lost_visible_s"] == [1]
    assert report["control"]["switches"] == 1
    assert [e["threshold"] for e in report["lost"]] == [7.5, 8.5, 9.5]
    assert report["detector_identical"]
    assert not compare(rise, flat)["detector_identical"]
    reverse = _track(demo_track, [(0, 7), (2, 6)], (_rise(demo_track, 1, 1, 6),))
    flipped = compare(rise, reverse)
    assert flipped["reversed_events"] == flipped["reversed_visible_s"] == [1]


def test_lost_boundaries_at_marks_even_when_event_survives(demo_track: Track) -> None:
    base = _track(demo_track, [(0, 7), (2, 10)], (_rise(demo_track, 1, 1, 10),))
    candidate = _track(demo_track, [(0, 7), (2, 9)], (_rise(demo_track, 1, 1, 9),))
    report = compare(base, candidate)
    assert report["lost_visible_s"] == []
    lost = report["lost"]
    assert [point["threshold"] for point in lost] == [9.5]
    assert lost_at_marks(lost, [("step", 1.25, 1.25), ("ramp", 0.1, 2.5)]) == lost
    assert lost_at_marks(lost, [("ramp", 0.1, 2.5)]) == lost
    assert not lost_at_marks(lost, [("step", 1.26, 1.26), ("ramp", 2.1, 3.5)])


def test_closest_step_once_in_complete_regions(demo_track: Track) -> None:
    marks = [("step", 8.5, 8.5), ("step", 7.91, 7.91)]
    result = timing(demo_track, 0.2, marks, [(7, 8.3), (8, 11)])
    assert result["evaluable"]
    assert result["matched"] == 1
    assert result["step"]["errors_s"] == pytest.approx([0.25])
    assert result["missed_s"] == [8.5]
    assert result["extra_s"] == [10.17]
    assert result["off_target"] == 0
    # The closest mark is across a gap in the reviewed intervals.
    split = timing(demo_track, 0.2, [("step", 8.1, 8.1)], [(7, 8.1), (8.12, 9)])
    assert split["matched"] == 0
    assert split["missed"] == split["extra"] == 1
    none = timing(demo_track, 0.2, marks, [])
    assert not none["evaluable"] and none["extra"] == none["missed"] == 0
    assert none["step"]["median_abs_s"] is None
    with pytest.raises(ValueError):
        timing(demo_track, 0.2, marks, [(9, 8)])


def test_ramp_errors_and_wrong_shape(demo_track: Track) -> None:
    ramp = _track(demo_track, [(0, 7), (5, 9)], (_rise(demo_track, 2, 4, 9),))
    result = timing(ramp, 0.2, [("ramp", 1, 5.4)], [(0, 6)])
    assert result["off_target"] == result["matched"] == 1
    assert result["ramp_start"]["median_abs_s"] == 1
    assert result["ramp_end"]["worst_abs_s"] == pytest.approx(1.4)
    assert result["ramp_end"]["errors_s"] == pytest.approx([-1.4])
    for mark in [("ramp", 0.5, 1.9), ("step", 2, 2)]:
        result = timing(ramp, 0.2, [mark], [(0, 6)])
        assert result["matched"] == 0
        assert result["extra"] == result["missed"] == 1
    assert timing(ramp, 0.2, [], [(0, 3)])["extra"] == 0
