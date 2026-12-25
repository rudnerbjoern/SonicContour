# SPDX-License-Identifier: GPL-3.0-only
"""Isolate the optional Essentia reference and validate its measurements."""

import platform
import subprocess
from bisect import bisect_right
from collections.abc import Generator
from contextlib import contextmanager
from itertools import pairwise
from math import ceil
from pathlib import Path
from statistics import median
from time import perf_counter

from pydantic import Field, TypeAdapter

from soniccontour import PCMSource

from .annotations import Record, Seconds
from .baseline import GRID, External, Prediction
from .preprocess import mono

PINS = {
    "python": "3.14.4",
    "essentia": "2.1b6.dev1438",
    "numpy": "2.4.2",
    "pyyaml": "6.0.3",
    "six": "1.17.0",
}


class WorkerError(Exception):
    """The reference environment could not be verified."""


class Measurement(Record):
    bpm: float = Field(ge=0)
    compute_s: Seconds
    ticks: tuple[Seconds, ...] = ()
    confidence: float | None = None


def tick_grid(ticks: tuple[float, ...], duration: float) -> tuple[float | None, ...]:
    """Assign the median of adjacent intervals to each covered half-open beat."""
    if any(a >= b for a, b in pairwise(ticks)):
        raise ValueError("Nonmonotone ticks")
    intervals = [b - a for a, b in pairwise(ticks) if b <= duration]
    rates = [60 / median(intervals[max(0, i - 1) : i + 2]) for i in range(len(intervals))]
    result: list[float | None] = []
    for n in range(ceil(duration / GRID)):
        i = bisect_right(ticks, n * GRID) - 1
        result.append(rates[i] if 0 <= i < len(rates) else None)
    return tuple(result)


def prediction(method: External, result: Measurement, duration: float) -> Prediction:
    return Prediction(
        estimator=method,
        status="ok" if result.bpm else "unknown",
        catalog=result.bpm or None,
        ticks=result.ticks,
        confidence=result.confidence,
        meaning="tick confidence" if result.confidence is not None else None,
        tick_local=tick_grid(result.ticks, duration) if method != "percival" else (),
    )


@contextmanager
def worker(python: str) -> Generator[subprocess.Popen[bytes]]:
    root = Path(__file__).resolve().parents[2]
    command = [python, "-I", "benchmarks/tempo/essentia_worker.py"]
    if platform.system() == "Windows":
        command = ["wsl.exe", "--exec", *command]
    try:
        process = subprocess.Popen(
            command,
            cwd=root,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise WorkerError from exc
    with process:
        assert process.stdout and process.stdin
        try:
            versions = TypeAdapter(dict[str, str]).validate_json(
                process.stdout.readline(), strict=True
            )
            if versions != PINS:
                raise WorkerError
        except ValueError as exc:
            raise WorkerError from exc
        yield process


def external(
    source: PCMSource, method: External, process: subprocess.Popen[bytes]
) -> tuple[Prediction, float, float]:
    start = perf_counter()
    samples = mono(source, 44100)
    resample_s = perf_counter() - start
    assert process.stdin and process.stdout
    process.stdin.write(f"{method} {samples.nbytes}\n".encode("ascii"))
    process.stdin.write(samples.tobytes())
    process.stdin.flush()
    reply = process.stdout.readline()
    if not reply or reply.strip() == b"null":
        raise RuntimeError("Reference analysis failed")
    result = Measurement.model_validate_json(reply)
    return (
        prediction(method, result, len(source.samples) / source.sample_rate_hz),
        resample_s,
        result.compute_s,
    )
