# SPDX-License-Identifier: GPL-3.0-only
"""Integer lighting controls, independent of the order of position queries."""

import json
import sys
from pathlib import Path

import jsonschema
import pytest

from examples.djay_osc import DjayBridge
from examples.generate_demo import write_demo
from soniccontour import Change, LightingTrack, Track, lighting
from soniccontour.cli import main
from soniccontour.models import FlowPoint


def _track(base: Track, values: list[float], events: tuple[Change, ...] = ()) -> Track:
    flow = tuple(
        FlowPoint(time=i, level=x, relative=50.3, activity=30.7) for i, x in enumerate(values)
    )
    return base.model_copy(
        update={
            "file": base.file.model_copy(update={"duration_s": float(len(values))}),
            "energy": base.energy.model_copy(
                update={"global_level": 6.5, "flow": flow, "changes": events}
            ),
        }
    )


def test_stable_levels_and_random_access(demo_track: Track) -> None:
    levels = [6.42, 6.51, 6.48, 6.57, 6.81, 6.49, 6.33, 6.21]
    track = _track(demo_track, levels)
    lights = lighting(track)
    assert lights.energy.global_level == 7
    expected = [6, 6, 6, 6, 7, 7, 7, 6]
    for i in [*range(8), 3, 5, 0, 7, 6, 2]:
        assert lights.at(i).level == expected[i]
    assert lights.at(8).level == 6
    assert lights.at(3.2).activity == 31
    assert isinstance(lights.at(3.2).relative, int)
    plain = lighting(track, hysteresis=0)
    assert [plain.at(i).level for i in range(8)] == [6, 7, 6, 7, 7, 6, 6, 6]
    assert track.at(1).level == 6.51


def test_thresholds_and_ties(demo_track: Track) -> None:
    lights = lighting(_track(demo_track, [6, 6.7, 6.3, 6.69]))
    assert [lights.at(i).level for i in range(4)] == [6, 7, 6, 6]
    plain = lighting(_track(demo_track, [7, 6.5, 6]), hysteresis=0)
    assert plain.at(1).level == 7
    assert plain.at(1.001).level == 6
    for invalid in [-0.01, 0.5, float("nan"), float("inf")]:
        with pytest.raises(ValueError):
            lighting(demo_track, hysteresis=invalid)
    with pytest.raises(ValueError):
        lights.at(-1)
    with pytest.raises(ValueError):
        lights.upcoming_changes(2, float("nan"))


def test_steps_hold_until_actual_recovery(demo_track: Track) -> None:
    lights = lighting(demo_track)
    down, up = lights.energy.changes
    assert (down.start_s, up.start_s) == (8.16, 10.17)
    assert lights.at(8.1599).level == down.before
    assert lights.at(8.16).level == lights.at(10.16).level == 1
    assert all(p.level == 1 for p in lights.energy.flow if 8.16 <= p.time < 10.17)
    assert lights.at(10.17).level == up.after
    assert lights.upcoming_changes(8.16, 3) == (up,)
    assert all(e.delta == e.after - e.before for e in (down, up))
    assert LightingTrack.model_validate_json(lights.model_dump_json()) == lights
    assert demo_track.energy.changes[0].before == 4.47


def test_ramp_and_step_timing(demo_track: Track) -> None:
    event = demo_track.energy.changes[1].model_copy(
        update={
            "time": 3.0,
            "start_s": 1.0,
            "end_s": 5.0,
            "kind": "ramp",
            "duration_s": 4.0,
            "before": 4.37,
            "after": 8.72,
            "delta": 4.35,
        }
    )
    track = _track(demo_track, [4.37] * 5 + [8.72], (event,))
    lights = lighting(track)
    (ramp,) = lights.energy.changes
    assert (ramp.before, ramp.after, ramp.delta) == (4, 9, 5)
    assert (ramp.start_s, ramp.end_s, ramp.rate_per_s) == (1, 5, 1.25)
    assert [lights.at(t).level for t in (1, 1.2, 1.4, 3, 5)] == [4, 4, 5, 6, 9]
    step = demo_track.energy.changes[1].model_copy(
        update={
            "time": 1.75,
            "start_s": 1.75,
            "end_s": 1.75,
            "before": 1.0,
            "after": 10.0,
        }
    )
    jumped = lighting(_track(demo_track, [1, 1, 10], (step,)))
    assert jumped.at(1.749).level == 1
    assert jumped.at(1.75).level == 10
    small = step.model_copy(update={"after": 1.65})
    assert not lighting(_track(demo_track, [1, 1, 1.65], (small,))).energy.changes


def test_osc_integer_updates(demo_track: Track) -> None:
    lights = lighting(demo_track)
    bridge = DjayBridge([lights])
    prefix = "/djay/turntable1/"
    for key, value in (
        ("song/loaded", 1),
        ("song/artist", lights.file.artist),
        ("song/title", lights.file.title),
        ("song/duration", lights.file.duration_s),
        ("playback/bpm", 120),
        ("playback/playing", 1),
    ):
        bridge.receive(prefix + key, value, 0)
    for clock, t in enumerate([8.15, 8.17, 8.15, 8.17]):
        frame = bridge.receive(prefix + "playback/time", t, clock * 0.02)
        assert frame and frame.state == lights.at(t)
        if t == 8.17:
            assert frame.crossed == lights.energy.changes[:1]


def test_lighting_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsysbinary: pytest.CaptureFixture[bytes]
) -> None:
    path = tmp_path / "demo.mp3"
    write_demo(path)
    monkeypatch.setattr(
        sys, "argv", ["soniccontour", str(path), "--lighting", "--hysteresis", "0.1"]
    )
    main()
    payload = json.loads(capsysbinary.readouterr().out)
    assert payload["hysteresis"] == 0.1
    assert isinstance(payload["energy"]["global_level"], int)
    monkeypatch.setattr(sys, "argv", ["soniccontour", "--lighting", "--schema"])
    main()
    jsonschema.validate(payload, json.loads(capsysbinary.readouterr().out))
    for args in [["--hysteresis", "0.2"], ["--lighting", "--hysteresis", "0.6"]]:
        monkeypatch.setattr(sys, "argv", ["soniccontour", str(path), *args])
        with pytest.raises(SystemExit):
            main()
