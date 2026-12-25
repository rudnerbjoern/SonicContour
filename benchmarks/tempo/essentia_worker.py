# SPDX-License-Identifier: GPL-3.0-only
"""Standalone reference process. No project imports, paths or annotations."""

import json
import platform
import sys
from importlib.metadata import version
from time import perf_counter

import numpy as np

# The binary extension lives only in the worker environment. See typings/essentia.
from essentia.standard import (  # pyright: ignore[reportMissingModuleSource]
    PercivalBpmEstimator,
    RhythmExtractor2013,
)
from numpy.typing import NDArray


def measure(method: str, audio: NDArray[np.float32]) -> dict[str, object]:
    start = perf_counter()
    if method == "percival":
        bpm = PercivalBpmEstimator(sampleRate=44100, minBPM=50, maxBPM=210)(audio)
        return dict(bpm=bpm, compute_s=perf_counter() - start)
    if method not in ("multifeature", "degara"):
        raise ValueError("Invalid method")
    bpm, ticks, score, _, _ = RhythmExtractor2013(method=method, minTempo=40, maxTempo=208)(audio)
    return dict(
        bpm=bpm,
        compute_s=perf_counter() - start,
        ticks=ticks.tolist(),
        confidence=score if method == "multifeature" else None,
    )


def main() -> None:
    versions = {k: version(k) for k in ("essentia", "numpy", "pyyaml", "six")}
    print(json.dumps(dict(versions, python=platform.python_version())), flush=True)
    stream = sys.stdin.buffer
    while header := stream.readline():
        method, length = header.decode("ascii").split()
        data = stream.read(int(length))
        if len(data) != int(length):
            return
        try:
            audio = np.frombuffer(data, dtype=np.float32)
            result = json.dumps(measure(method, audio), allow_nan=False)
        except Exception:
            result = "null"
        print(result, flush=True)


if __name__ == "__main__":
    main()
