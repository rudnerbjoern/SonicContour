# SPDX-License-Identifier: GPL-3.0-only
"""Query an existing analysis without reopening the recording."""

import argparse
from pathlib import Path

from pydantic import TypeAdapter

from soniccontour import LightingTrack, Track


def main() -> None:
    """Print the current state followed by each event in the preview window."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("analysis", type=Path)
    parser.add_argument("--time", type=float, default=0.0, help="Track position in seconds")
    parser.add_argument("--lookahead", type=float, default=10.0, help="Preview in source seconds")
    args = parser.parse_args()
    reader: TypeAdapter[Track | LightingTrack] = TypeAdapter(Track | LightingTrack)
    track = reader.validate_json(args.analysis.read_bytes())
    try:
        state = track.at(time_s=args.time)
        events = track.upcoming_changes(time_s=args.time, lookahead_s=args.lookahead)
    except ValueError as error:
        parser.error(str(error))
    print(state.model_dump_json())
    for event in events:
        print(event.model_dump_json())


if __name__ == "__main__":
    main()
