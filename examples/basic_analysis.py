# SPDX-License-Identifier: GPL-3.0-only
"""Print an MP3 analysis as UTF-8 JSON."""

import argparse
import sys
from pathlib import Path

from soniccontour import analyze


def main() -> None:
    """Analyze the MP3 at the supplied path."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mp3", type=Path)
    args = parser.parse_args()
    track = analyze(args.mp3)
    sys.stdout.buffer.write((track.to_json(indent=2) + "\n").encode("utf-8"))


if __name__ == "__main__":
    main()
