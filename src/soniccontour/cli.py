# SPDX-License-Identifier: GPL-3.0-only
"""Console interface with UTF-8 JSON on stdout."""

import argparse
import json
import sys
from collections.abc import Callable
from pathlib import Path

from ._device import Device
from .analyzer import analyze_path
from .batch import BatchBackend, BatchResult, analyze_batch
from .models import Model, Settings, Track, TrackSummary


class _Options(argparse.Namespace):
    """Typed destination for the parser's path and numeric conversions."""

    file: Path | None
    batch: list[Path] | None
    workers: int | None
    backend: BatchBackend | None
    device: Device | None
    cache_dir: Path | None
    output: Path | None
    serve: bool
    schema: bool
    summary: bool
    lighting: bool
    hysteresis: float | None
    interval_s: float
    min_change: float
    min_beats: float
    persistent_beats: float
    tempo_percent: float | None
    tempo_seconds: float | None
    bpm: float | None
    bpm_range: list[float] | None


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="soniccontour",
        description="Analyze MP3, WAV, FLAC, AIFF and Ogg Vorbis files offline and write UTF-8 JSON.",
    )
    parser.add_argument("file", nargs="?", type=Path, help="Path to the input audio file")
    parser.add_argument(
        "--batch", type=Path, nargs="+", metavar="AUDIO", help="Analyze a list of files in order"
    )
    parser.add_argument(
        "--workers",
        type=int,
        help="Maximum concurrent files for --batch or --serve (1 runs sequentially)",
    )
    parser.add_argument(
        "--backend",
        choices=("auto", "thread", "process"),
        help="Choose how --batch or --serve runs concurrent files (default auto)",
    )
    parser.add_argument(
        "--device", choices=("auto", "cpu", "cuda"), help="Select numerical device (default auto)"
    )
    parser.add_argument("--cache-dir", type=Path, help="Opt in to a local analysis cache")
    parser.add_argument("--serve", action="store_true", help="Read JSON Lines requests from stdin")
    parser.add_argument("--schema", action="store_true", help="Print the JSON schema")
    parser.add_argument(
        "-o", "--output", type=Path, help="Write a new .json file instead of stdout"
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        "--summary", action="store_true", help="Export compact music library fields"
    )
    output.add_argument("--lighting", action="store_true", help="Export integer lighting controls")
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
            help=f"{field.description} (default {field.default:g})"
            if field.default is not None
            else f"{field.description} (default automatic)",
        )
    return parser


def _export(track: Track, options: _Options, margin: float) -> Model:
    if options.summary:
        return track.summary()
    if options.lighting:
        from .lighting import lighting

        return lighting(track, hysteresis=margin)
    return track


def _analysis(
    options: _Options,
) -> tuple[Settings, float, Callable[[BatchResult], dict[str, object]]]:
    margin = 0.2 if options.hysteresis is None else options.hysteresis
    if not 0 <= margin < 0.5:
        raise ValueError("Hysteresis must be at least zero and less than 0.5.")
    settings = Settings(
        interval_s=options.interval_s,
        min_change=options.min_change,
        min_beats=options.min_beats,
        persistent_beats=options.persistent_beats,
        tempo_percent=options.tempo_percent,
        tempo_seconds=options.tempo_seconds,
        bpm=options.bpm,
        bpm_range=(options.bpm_range[0], options.bpm_range[1]) if options.bpm_range else None,
    )

    def row(item: BatchResult) -> dict[str, object]:
        result = _export(item.track, options, margin) if item.track is not None else None
        return {
            "path": str(item.path),
            "track": result.model_dump(mode="json", exclude_unset=not options.lighting)
            if result
            else None,
            "error": item.error,
        }

    return settings, margin, row


def _payload(options: _Options) -> tuple[bytes, bool]:
    failed = False
    if options.schema:
        if options.lighting:
            from .lighting import LightingTrack

            schema = LightingTrack.model_json_schema()
        else:
            schema = (TrackSummary if options.summary else Track).model_json_schema()
        data = json.dumps(schema, indent=2, ensure_ascii=False)
    else:
        settings, margin, row = _analysis(options)
        if options.batch:
            items = analyze_batch(
                options.batch,
                settings=settings,
                workers=options.workers,
                backend=options.backend or "auto",
                device=options.device or "auto",
                cache_dir=options.cache_dir,
            )
            failed = items.integrity_summary.failed_inputs > 0
            report = {
                "integrity_summary": items.integrity_summary.model_dump(mode="json"),
                "results": [row(item) for item in items],
            }
            data = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
        else:
            assert options.file is not None
            track = analyze_path(
                options.file, settings, options.cache_dir, options.device or "auto"
            )
            data = _export(track, options, margin).model_dump_json(
                indent=2, exclude_unset=not options.lighting
            )
    return (data + "\n").encode("utf-8"), failed


def main() -> None:
    """Write the selected analysis or schema to a new file or standard output.

    Raises
    ------
    SystemExit
        With status 2 for invalid arguments or 1 for invalid data or I/O errors.
    """
    parser = _parser()
    options = parser.parse_args(namespace=_Options())
    if (
        sum((options.serve, options.schema, options.file is not None, options.batch is not None))
        != 1
    ):
        parser.error("Provide an audio file, --batch, --serve or --schema.")
    if options.serve and options.output:
        parser.error("--serve writes replies to stdout and cannot use --output.")
    batch_mode = options.batch or options.serve
    if options.workers is not None and (not batch_mode or options.workers < 1):
        parser.error("--workers requires --batch or --serve and a positive integer.")
    if options.backend is not None and not batch_mode:
        parser.error("--backend requires --batch or --serve.")
    if options.schema and options.device:
        parser.error("--device requires an audio file, --batch or --serve.")
    if options.schema and options.cache_dir is not None:
        parser.error("--cache-dir requires an audio file, --batch or --serve.")
    if options.hysteresis is not None and (not options.lighting or options.schema):
        parser.error("--hysteresis requires an audio file and --lighting.")
    if options.output and options.output.suffix.lower() != ".json":
        parser.error("The output filename must end in .json.")
    try:
        if options.serve:
            from .worker import serve

            settings, _, row = _analysis(options)
            serve(
                sys.stdin.buffer,
                sys.stdout.buffer,
                settings=settings,
                row=row,
                workers=options.workers,
                backend=options.backend or "auto",
                device=options.device or "auto",
                cache_dir=options.cache_dir,
            )
            return
        payload, failed = _payload(options)
        if options.output:
            with options.output.open("xb") as handle:
                handle.write(payload)
        else:
            sys.stdout.buffer.write(payload)
        if failed:
            parser.exit(1)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
