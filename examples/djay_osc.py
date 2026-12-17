# SPDX-License-Identifier: GPL-3.0-only
"""Adapt decoded djay OSC messages from an existing receiver."""

import argparse
import math
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from pydantic import TypeAdapter

from soniccontour import Change, LightingChange, LightingState, LightingTrack, State, Track

type Analysis = Track | LightingTrack
type Transition = Change | LightingChange

# Tolerances for decoded OSC messages, all in seconds.
_DURATION_TOLERANCE = 0.5
_MAX_PACKET_GAP = 0.25
_POSITION_SLACK = 0.06
_LOOP_EDGE = 0.1


def _text(value: str) -> str:
    return unicodedata.normalize("NFC", value.strip()).casefold()


@dataclass(frozen=True)
class Frame:
    """One playback update, with a replaceable forecast and newly crossed transitions."""

    state: State | LightingState
    upcoming: tuple[Transition, ...]
    crossed: tuple[Transition, ...]
    source_speed: float | None


@dataclass
class Deck:
    """Maintain the latest values for one deck, including fields sent only on change."""

    library: tuple[Analysis, ...]
    values: dict[str, str | float | None] = field(default_factory=dict[str, str | float | None])
    track: Analysis | None = None
    last_position: float | None = None
    last_clock: float | None = None

    def _number(self, key: str) -> float | None:
        value = self.values.get(key)
        return value if isinstance(value, (int, float)) else None

    def _reset_position(self) -> None:
        self.last_position = self.last_clock = None

    def _match(self) -> None:
        self.track = None
        self._reset_position()
        title = self.values.get("song/title")
        artist = self.values.get("song/artist")
        duration = self._number("song/duration")
        if not (
            self.values.get("song/loaded")
            and isinstance(title, str)
            and isinstance(artist, str)
            and title
            and artist
            and duration
        ):
            return
        matches = [
            t
            for t in self.library
            if t.file.artist
            and t.file.title
            and _text(t.file.artist) == _text(artist)
            and _text(t.file.title) == _text(title)
            and abs(t.file.duration_s - duration) <= _DURATION_TOLERANCE
        ]
        if len(matches) == 1:
            self.track = matches[0]

    def receive(
        self, key: str, value: str | float | None, clock_s: float, preview_s: float
    ) -> Frame | None:
        """Store a decoded field and emit a frame only on a fresh position update."""
        if key == "song/loaded" and not value:
            self.values.clear()
            self.track = None
            self._reset_position()
            return None
        if key in {"song/title", "song/artist", "song/duration", "song/loaded"}:
            if self.values.get(key) == value:
                return None
            if self.track is not None and key != "song/loaded":
                # Never mix a new title with the previous artist or duration.
                self.values.clear()
                self.values["song/loaded"] = True
            self.values[key] = value
            self._match()
            return None
        if key != "playback/time":
            self.values[key] = value
            if key == "playback/playing" and not value:
                self._reset_position()
            return None
        if (
            self.track is None
            or not self.values.get("playback/playing")
            or not isinstance(value, (int, float))
            or not 0 <= value <= self.track.file.duration_s
        ):
            self._reset_position()
            return None
        return self._frame(self.track, value, clock_s, preview_s)

    def _frame(self, track: Analysis, t: float, clock_s: float, preview_s: float) -> Frame:
        # Only scale the preview. The position is already in source seconds.
        state = track.at(t)
        live = self._number("playback/bpm")
        speed = (
            live / state.bpm if live and math.isfinite(live) and live > 0 and state.bpm else None
        )
        horizon = max(0.0, preview_s * speed) if speed is not None else 0.0
        looping = bool(self.values.get("loop/active"))
        loop_in = self._number("loop/inTime")
        loop_out = self._number("loop/outTime")
        if looping:
            if (
                loop_in is None
                or loop_out is None
                or not 0 <= loop_in < loop_out <= track.file.duration_s
            ):
                self._reset_position()
                return Frame(state, (), (), speed)
            horizon = min(horizon, loop_out - t) if loop_in <= t < loop_out else 0.0
        future = track.upcoming_changes(t, horizon)
        if looping and loop_out is not None:
            future = tuple(e for e in future if e.start_s < loop_out)

        crossed: tuple[Transition, ...] = ()
        prev = self.last_position
        if prev is not None and self.last_clock is not None:
            elapsed = clock_s - self.last_clock
            # Suppress duplicate frames, long gaps and discontinuities after seeks.
            if 0 <= elapsed <= _MAX_PACKET_GAP:
                if 0 < t - prev <= (speed or 1) * elapsed + _POSITION_SLACK:
                    crossed = track.upcoming_changes(prev, t - prev)
                elif (
                    looping
                    and loop_in is not None
                    and loop_out is not None
                    and t < prev
                    and 0 <= t - loop_in < _LOOP_EDGE
                    and abs(loop_out - prev) < _LOOP_EDGE
                ):
                    tail = track.upcoming_changes(prev, max(0.0, loop_out - prev))
                    crossed = tail + tuple(
                        e for e in track.energy.changes if loop_in <= e.start_s <= t
                    )
        if looping and loop_in is not None and loop_out is not None:
            crossed = tuple(e for e in crossed if loop_in <= e.start_s < loop_out)
        self.last_position, self.last_clock = t, clock_s
        return Frame(state, future, crossed, speed)


class DjayBridge:
    """Keep independent state for each of the four possible deck addresses.

    Parameters
    ----------
    library : iterable of Track or LightingTrack
        Saved analyses to match by title, artist and duration.
    preview_s : float
        Forecast in real seconds. Defaults to ten.

    Raises
    ------
    ValueError
        If the forecast duration is negative or nonfinite.
    """

    def __init__(self, library: Iterable[Analysis], preview_s: float = 10.0) -> None:
        if not math.isfinite(preview_s) or preview_s < 0:
            raise ValueError("Invalid preview duration")
        self.preview_s = preview_s
        tracks = tuple(library)
        self.decks = {n: Deck(tracks) for n in range(1, 5)}

    def receive(self, address: str, value: str | float | None, clock_s: float) -> Frame | None:
        """Forward a decoded message to its deck.

        Parameters
        ----------
        address : str
            Full OSC address, for example /djay/turntable1/playback/time.
        value : str or float or None
            Decoded field value, including any text escape processing.
        clock_s : float
            Monotonic receipt time in seconds.

        Returns
        -------
        Frame or None
            A frame for a fresh position of a playing, identified track.
            Other messages can update internal state without emitting a frame.
        """
        parts = address.split("/", 3)
        if (
            len(parts) != 4
            or parts[1] != "djay"
            or parts[2] not in ("turntable1", "turntable2", "turntable3", "turntable4")
        ):
            return None
        deck = self.decks[int(parts[2][-1])]
        return deck.receive(parts[3], value, clock_s, self.preview_s)


def main() -> None:
    """Simulate a loaded and playing deck at a chosen position."""
    parser = argparse.ArgumentParser(description="Simulate decoded djay messages.")
    parser.add_argument("analysis", type=Path)
    parser.add_argument("--time", type=float, default=0.0)
    args = parser.parse_args()
    reader: TypeAdapter[Track | LightingTrack] = TypeAdapter(Track | LightingTrack)
    track = reader.validate_json(args.analysis.read_bytes())
    if not track.file.artist or not track.file.title:
        parser.error("The demo requires both title and artist metadata.")
    bridge = DjayBridge([track])
    for key, value in (
        ("song/loaded", 1),
        ("song/title", track.file.title),
        ("song/artist", track.file.artist),
        ("song/duration", track.file.duration_s),
        ("playback/bpm", track.bpm.average),
        ("playback/playing", 1),
        ("playback/time", args.time),
    ):
        frame = bridge.receive("/djay/turntable1/" + key, value, 0.0)
        if frame:
            print(frame.state.model_dump_json())
            for event in frame.upcoming:
                print(event.model_dump_json())


if __name__ == "__main__":
    main()
