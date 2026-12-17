# SPDX-License-Identifier: GPL-3.0-only
"""Source-position queries and the optional decoded OSC adapter."""

import pytest

from examples.djay_osc import DjayBridge, Frame
from soniccontour import Change, Track
from soniccontour.models import FlowPoint


def _step(t: float, x: float, y: float) -> Change:
    return Change(
        time=t,
        start_s=t,
        end_s=t,
        duration_s=0,
        effect_s=4,
        before=x,
        after=y,
        delta=y - x,
        direction="up" if y > x else "down",
        kind="step",
        persistent=True,
        rate_per_s=None,
    )


@pytest.fixture
def track(demo_track: Track) -> Track:
    """Insert a controlled step between grid points and another exactly at loop-out."""
    events = (_step(39.65, 4, 6), _step(44, 6, 4))
    flow = tuple(
        FlowPoint(time=i, level=6 if 40 <= i < 44 else 4, relative=50, activity=30)
        for i in range(60)
    )
    return demo_track.model_copy(
        update={
            "file": demo_track.file.model_copy(
                update={"duration_s": 60.0, "artist": "Müller", "title": "One"}
            ),
            "energy": demo_track.energy.model_copy(update={"changes": events, "flow": flow}),
        }
    )


def test_seek_and_preview(track: Track) -> None:
    assert track.at(39.8).level == 6
    assert track.at(39.5).level == 4
    assert track.at(39.65).level == 6
    assert track.at(60).level == 4
    assert track.upcoming_changes(39.65, 4.35) == track.energy.changes[1:]
    assert track.upcoming_changes(35, 5) == track.energy.changes[:1]
    for pos in (-1, 61, float("nan")):
        with pytest.raises(ValueError):
            track.at(pos)
    for window in (-1, float("inf"), float("nan")):
        with pytest.raises(ValueError):
            track.upcoming_changes(35, window)


class _Receiver:
    """Simulate an OSC receiver routing messages from four decks."""

    def __init__(self, track: Track) -> None:
        other = track.model_copy(update={"file": track.file.model_copy(update={"title": "Two"})})
        self.bridge = DjayBridge([track, other, other], preview_s=4)

    def send(self, key: str, value: str | float, clock: float = 0.0, deck: int = 1) -> Frame | None:
        return self.bridge.receive(f"/djay/turntable{deck}/{key}", value, clock)

    def frame(self, t: float, clock: float = 0.0) -> Frame:
        result = self.send("playback/time", t, clock)
        assert result is not None
        return result

    def load(self, deck: int = 1, title: str = "One", duration: float = 60) -> None:
        messages: list[tuple[str, str | float]] = [
            ("song/loaded", 1),
            ("song/title", title),
            ("song/artist", "MÜLLER"),
            ("song/duration", duration),
            ("playback/playing", 1),
            ("playback/bpm", 150),
        ]
        for key, value in messages:
            self.send(key, value, deck=deck)


def test_assignment_pause_and_speed(track: Track) -> None:
    receiver = _Receiver(track)
    receiver.load()
    receiver.load(2, "Two")
    receiver.load(3, duration=70)
    receiver.send("song/loaded", 1, deck=4)
    for deck in (2, 3, 4):
        assert receiver.send("playback/time", 35, deck=deck) is None
    frame = receiver.frame(35)
    assert frame.state.time == 35
    assert frame.source_speed == pytest.approx(1.25, abs=0.01)
    assert frame.upcoming == track.energy.changes[:1]
    receiver.send("playback/bpm", 0)
    assert receiver.frame(39).upcoming == ()
    receiver.send("playback/playing", 0)
    assert receiver.send("playback/time", 39.5) is None
    receiver.send("playback/playing", 1)
    assert receiver.frame(39.9).crossed == ()
    receiver.send("song/title", "New")
    assert receiver.send("playback/time", 39) is None
    receiver.send("song/loaded", 0)
    assert not receiver.bridge.decks[1].values


def test_loop_duplicates_and_seek(track: Track) -> None:
    receiver = _Receiver(track)
    receiver.load()
    receiver.send("loop/active", 1)
    assert receiver.frame(39).upcoming == ()
    receiver.send("loop/inTime", 39)
    receiver.send("loop/outTime", 44)
    first = track.energy.changes[:1]
    assert receiver.frame(39.63, 0.1).upcoming == first
    assert receiver.frame(39.66, 0.12).crossed == first
    assert not receiver.frame(39.66, 0.13).crossed
    assert not receiver.frame(43.99, 0.15).upcoming
    wrap = receiver.frame(39.01, 0.17)
    assert wrap.upcoming == first
    assert not wrap.crossed
    receiver.frame(39.64, 0.70)
    assert receiver.frame(39.66, 0.72).crossed == first
    receiver.send("loop/active", 0)
    assert not receiver.frame(51, 0.74).crossed
    assert not receiver.frame(38, 0.76).crossed


@pytest.mark.parametrize("last_position", [43.99, 44.0, 44.01])
def test_loop_start_inclusive_end_exclusive(track: Track, last_position: float) -> None:
    receiver = _Receiver(track)
    receiver.load()
    receiver.send("loop/active", 1)
    receiver.send("loop/inTime", 39.65)
    receiver.send("loop/outTime", 44)
    assert not receiver.frame(43.98, 0.1).upcoming
    assert not receiver.frame(last_position, 0.11).crossed
    assert receiver.frame(39.66, 0.12).crossed == track.energy.changes[:1]
    assert not receiver.frame(39.66, 0.13).crossed


def test_incomplete_or_reversed_loop_suppresses_triggers(track: Track) -> None:
    receiver = _Receiver(track)
    receiver.load()
    receiver.send("loop/active", 1)
    receiver.send("loop/inTime", 39)
    receiver.frame(39.64, 0.1)
    assert not receiver.frame(39.66, 0.12).crossed
    receiver.send("loop/outTime", 38)
    receiver.frame(43.99, 0.2)
    assert not receiver.frame(44, 0.21).crossed


def test_ignore_unrelated_messages_and_resume_after_gap(track: Track) -> None:
    receiver = _Receiver(track)
    receiver.load()
    assert receiver.bridge.receive("/djay/mixer/crossfader", 0.5, 0) is None
    assert receiver.bridge.receive("/djay/turntable5/playback/time", 35, 0) is None
    receiver.frame(39.64, 0.1)
    assert receiver.frame(39.67, 1.0).crossed == ()
    with pytest.raises(ValueError):
        DjayBridge([track], preview_s=-1)
