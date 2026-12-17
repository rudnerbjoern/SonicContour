# SPDX-License-Identifier: GPL-3.0-only
"""Console interface with UTF-8 JSON on stdout."""

import argparse
import json
import sys
from pathlib import Path

from .analyzer import analyze
from .lighting import LightingTrack, lighting
from .models import Settings, Track


class _Options(argparse.Namespace):
    """Typed destination for the parser's path and numeric conversions."""

    file: Path | None
    output: Path | None
    schema: bool
    lighting: bool
    hysteresis: float | None
    interval_s: float
    min_change: float
    min_beats: float
    persistent_beats: float
    tempo_percent: float
    tempo_seconds: float
    bpm: float | None
    bpm_range: list[float] | None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="soniccontour", description="Analyze one MP3 offline and write UTF-8 JSON."
    )
    parser.add_argument("file", nargs="?", type=Path, help="Path to the input MP3")
    parser.add_argument("--schema", action="store_true", help="Print the JSON schema")
    parser.add_argument(
        "-o", "--output", type=Path, help="Write a new .json file instead of stdout"
    )
    parser.add_argument("--lighting", action="store_true", help="Export integer lighting controls")
    parser.add_argument(
        "--hysteresis", type=float, help="Lighting margin in levels [0, 0.5), default 0.2"
    )
    tempo = parser.add_mutually_exclusive_group()
    tempo.add_argument("--bpm", type=float, help="Use one fixed tempo (30–300 BPM)")
    tempo.add_argument(
        "--bpm-range",
        type=float,
        nargs=2,
        metavar=("LOW", "HIGH"),
        help="Prefer a tempo between LOW and HIGH (65–250 BPM)",
    )
    for name, field in Settings.model_fields.items():
        if name in {"bpm", "bpm_range"}:
            continue
        parser.add_argument(
            "--" + name.replace("_", "-"),
            type=float,
            default=field.default,
            help=f"{field.description} (default {field.default:g})",
        )
    return parser


def _payload(options: _Options) -> bytes:
    if options.file is None:
        schema = (
            LightingTrack.model_json_schema() if options.lighting else Track.model_json_schema()
        )
        data = json.dumps(schema, indent=2, ensure_ascii=False)
    else:
        margin = 0.2 if options.hysteresis is None else options.hysteresis
        if not 0 <= margin < 0.5:
            raise ValueError("Hysteresis must be at least zero and less than 0.5.")
        track = analyze(
            options.file,
            interval_s=options.interval_s,
            min_change=options.min_change,
            min_beats=options.min_beats,
            persistent_beats=options.persistent_beats,
            tempo_percent=options.tempo_percent,
            tempo_seconds=options.tempo_seconds,
            bpm=options.bpm,
            bpm_range=(options.bpm_range[0], options.bpm_range[1]) if options.bpm_range else None,
        )
        if options.lighting:
            data = lighting(track, hysteresis=margin).model_dump_json(indent=2)
        else:
            data = track.to_json(indent=2)
    return (data + "\n").encode("utf-8")


def main() -> None:
    """Write the selected analysis or schema to a new file or standard output.

    Raises
    ------
    SystemExit
        With status 2 for invalid arguments or 1 for invalid data or I/O errors.
    """
    parser = _parser()
    options = parser.parse_args(namespace=_Options())
    if options.schema == (options.file is not None):
        parser.error("Provide either an MP3 file or --schema.")
    if options.hysteresis is not None and (not options.lighting or options.schema):
        parser.error("--hysteresis requires an MP3 and --lighting.")
    if options.output and options.output.suffix.lower() != ".json":
        parser.error("The output filename must end in .json.")
    try:
        payload = _payload(options)
        if options.output:
            with options.output.open("xb") as handle:
                handle.write(payload)
        else:
            sys.stdout.buffer.write(payload)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
