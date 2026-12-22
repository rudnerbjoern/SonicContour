# SPDX-License-Identifier: GPL-3.0-only
"""Measure a complete offline analysis without writing to the music library."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from unittest.mock import patch

import numpy as np
import soundfile as sf

import soniccontour as sc
from examples import listen
from soniccontour.audio import AudioArray


def generate(path: Path) -> None:
    """Create four minutes of 44.1 kHz stereo with a changing bass pattern."""
    rate = 44100
    t = np.arange(rate * 12) / rate
    beat = t % 0.5
    noise = np.random.default_rng(42).standard_normal(len(t))
    bass = (0.25 + 0.23 * np.sin(2 * np.pi * t / 12)) * np.sin(2 * np.pi * 55 * t)
    drums = 0.26 * np.sin(2 * np.pi * 90 * t) * np.exp(-18 * beat) + 0.04 * noise * np.exp(
        -50 * (t % 0.25)
    )
    tune = 0.04 * np.sin(2 * np.pi * 330 * t)
    stereo = np.column_stack((bass + drums + tune, bass + drums - tune)).astype("float32")
    sf.write(path, np.tile(stereo, (20, 1)), rate)


def peak_mib() -> float | None:
    """Peak resident memory for this process including import and fixture setup."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        # PROCESS_MEMORY_COUNTERS starts with two DWORDs and eight SIZE_T values.
        class Counters(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("faults", wintypes.DWORD),
                ("peak", ctypes.c_size_t),
                ("more", ctypes.c_size_t * 7),
            ]

        c = Counters()
        if ctypes.windll.psapi.GetProcessMemoryInfo(
            wintypes.HANDLE(-1), ctypes.byref(c), ctypes.sizeof(c)
        ):
            return round(c.peak / 2**20, 1)
    if sys.platform in {"linux", "darwin"}:
        import resource

        # Darwin reports bytes and Linux reports KiB.
        divisor = 1024**2 if sys.platform == "darwin" else 1024
        return round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / divisor, 1)
    return None


def measure(path: Path, folder: Path, count: int, workers: int) -> None:
    """Use one timing per expensive operation and medians for small queries."""
    # Fresh process wall time including startup and imports, excluding analysis.
    stats: dict[str, object] = {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpus": os.cpu_count(),
    }
    start = perf_counter()
    subprocess.run([sys.executable, "-c", "import soniccontour"], check=True)
    stats["import_process_ms"] = round((perf_counter() - start) * 1000, 2)

    def record(name: str, origin: float) -> None:
        stats[name + "_ms"] = round((perf_counter() - origin) * 1000, 3)

    start = perf_counter()
    subprocess.run(
        [
            sys.executable,
            "-c",
            "import soniccontour,sys; soniccontour.analyze(sys.argv[1])",
            str(path),
        ],
        check=True,
    )
    record("cold_process_analysis", start)
    start = perf_counter()
    track = sc.analyze(path)
    record("uncached", start)
    stats["duration_s"] = track.file.duration_s
    stats["peak_mib"] = peak_mib()
    saved = track.to_json()

    def digest(result: sc.Track) -> str:
        light = sc.lighting(result).model_dump_json()
        return hashlib.sha256((result.to_json() + light).encode()).hexdigest()

    stats["result_sha256"] = digest(track)
    start = perf_counter()
    for _ in range(25):
        sc.Track.from_json(saved)
    stats["json_load_ms"] = round((perf_counter() - start) * 40, 4)
    start = perf_counter()
    for i in range(1000):
        track.at(track.file.duration_s * i / 1000)
    stats["query_ms"] = round(perf_counter() - start, 6)
    settings = sc.Settings(min_change=1.5)
    # Allow running the same script against a checkout without snapshots.
    review = listen._Session().review if hasattr(listen, "_Session") else listen._review
    waveform = listen._waveform

    def timed_waveform(source: AudioArray | Path) -> list[float]:
        origin = perf_counter()
        values = waveform(source)
        record("waveform", origin)
        return values

    with patch.object(listen, "_waveform", timed_waveform):
        start = perf_counter()
        current = review(path, sc.Settings(), 0.2)
        if isinstance(current, bytes):
            current = json.loads(current)
        record("listening_with_waveform", start)
    stats["waveform_sha256"] = hashlib.sha256(json.dumps(current["waveform"]).encode()).hexdigest()
    start = perf_counter()
    again = review(path, settings, 0.2)
    if isinstance(again, bytes):
        again = json.loads(again)
    record("listening_reanalysis", start)
    assert current["waveform"] == again["waveform"]
    stats["adjusted_sha256"] = digest(sc.Track.model_validate(again["track"]))
    if hasattr(sc, "prepare"):
        prepared = sc.prepare(path)
        times = []
        for _ in range(5):
            start = perf_counter()
            adjusted = prepared.analyze(settings)
            times.append((perf_counter() - start) * 1000)
        stats["reanalysis_ms"] = round(median(times), 3)
        assert adjusted == sc.Track.model_validate(again["track"])
        cache = folder / "cache"
        start = perf_counter()
        cached = sc.analyze(path, cache_dir=cache)
        record("cache_fill", start)
        assert cached == track
        times.clear()
        for _ in range(9):
            start = perf_counter()
            hit = sc.analyze(path, cache_dir=cache)
            times.append((perf_counter() - start) * 1000)
            assert hit == track
        stats["cache_hit_ms"] = round(median(times), 3)
    if count:
        if hasattr(sc, "analyze_batch"):
            from soniccontour.batch import _plan

            stats["workers_limit"] = _plan([path] * count, workers, "auto", None).limit
        else:
            stats["workers_limit"] = 1
        start = perf_counter()
        if hasattr(sc, "analyze_batch"):
            output = [r.track for r in sc.analyze_batch([path] * count, workers=workers)]
        else:
            output = [sc.analyze(path) for _ in range(count)]
        elapsed = perf_counter() - start
        stats["batch_ms"] = round(elapsed * 1000, 3)
        stats["tracks_per_minute"] = round(count * 60 / elapsed, 2)
        stats["peak_after_batch_mib"] = peak_mib()
        assert output == [track] * count
        stats.update(batch_count=count, workers_requested=workers)
    print(json.dumps(stats, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, nargs="?")
    parser.add_argument(
        "--batch", type=int, default=0, help="Also analyze this many copies without caching"
    )
    parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    if args.batch < 0 or args.workers < 1:
        parser.error("--batch must be nonnegative and --workers must be positive")
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = args.file or folder / "generated.mp3"
        if not args.file:
            generate(path)
        measure(path, folder, args.batch, args.workers)


if __name__ == "__main__":
    main()
