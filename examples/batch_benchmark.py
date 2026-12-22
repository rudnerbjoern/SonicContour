# SPDX-License-Identifier: GPL-3.0-only
"""Compare uncached batch throughput on a reproducible sample of local MP3s."""

import argparse
import hashlib
import json
import multiprocessing
import os
import random
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from statistics import median
from time import perf_counter, process_time
from typing import TYPE_CHECKING
from unittest.mock import patch

if TYPE_CHECKING:
    from soniccontour.batch import BatchResult


def verify(paths: list[Path], results: list["BatchResult"]) -> tuple[float, str]:
    digest = hashlib.sha256()
    duration = 0.0
    for i, (path, result) in enumerate(zip(paths, results, strict=True), 1):
        if result.path != path or result.track is None:
            raise RuntimeError(f"Batch failed or returned results out of order at input {i}.")
        duration += result.track.file.duration_s
        digest.update(result.track.to_json().encode())
    return duration, digest.hexdigest()


def process_file(path: Path) -> tuple["BatchResult", float, int, float | None]:
    from examples.benchmark import peak_mib
    from soniccontour import analyze_batch

    start = process_time()
    result = analyze_batch([path], workers=1)[0]
    return result, process_time() - start, os.getpid(), peak_mib()


def compare_pool(
    paths: list[Path], requested: int, repeat: int, expected: str, baseline: float
) -> None:
    # This comparison pool lacks dynamic admission. Budget for its largest input.
    from soniccontour._batch_resources import available_bytes, cpu_limit, inspect_file
    from soniccontour.batch import _capacity  # pyright: ignore[reportPrivateUsage]

    times: list[float] = []
    peaks: dict[int, float] = {}
    start = perf_counter()
    ceiling = cpu_limit(len(paths), requested)
    largest = max(inspect_file(path)[0] for path in paths)
    limit = _capacity([largest] * ceiling, ceiling, available_bytes())
    with ProcessPoolExecutor(limit, mp_context=multiprocessing.get_context("spawn")) as pool:
        for index in range(repeat + 1):
            if index:
                start = perf_counter()
            rows = list(pool.map(process_file, paths))
            elapsed = perf_counter() - start
            if verify(paths, [r[0] for r in rows])[1] != expected:
                raise RuntimeError("Process pool analysis JSON changed.")
            if index:
                times.append(elapsed)
            for _, _, pid, peak in rows:
                if peak is not None:
                    peaks[pid] = peak
            print(
                json.dumps(
                    {
                        "processes": requested,
                        "limit": limit,
                        "round": index,
                        "seconds": round(elapsed, 3),
                        "tracks_per_minute": round(60 * len(paths) / elapsed, 3),
                        "task_cpu_cores": round(sum(r[1] for r in rows) / elapsed, 2),
                        "sum_worker_peaks_mib": round(sum(peaks.values()), 1) if peaks else None,
                    }
                ),
                flush=True,
            )
    seconds = median(times)
    print(
        json.dumps(
            {
                "processes": requested,
                "warm_median_s": round(seconds, 3),
                "speedup": round(baseline / seconds, 3),
            }
        )
    )


def measure(paths: list[Path], workers: int | None) -> dict[str, float | str | None]:
    from examples.benchmark import peak_mib
    from soniccontour import batch
    from soniccontour.batch import _Plan, _plan  # pyright: ignore[reportPrivateUsage]

    plans: list[_Plan] = []

    def observe(
        inputs: list[Path], requested: int | None, backend: batch.BatchBackend, cache: Path | None
    ) -> _Plan:
        plan = _plan(inputs, requested, backend, cache)
        plans.append(plan)
        return plan

    available = batch._available_bytes()  # pyright: ignore[reportPrivateUsage]
    with patch.object(batch, "_plan", observe):
        start = perf_counter()
        cpu = process_time()
        results = batch.analyze_batch(
            paths, workers=workers, backend="auto" if workers is None else "thread"
        )
        cpu = process_time() - cpu
        elapsed = perf_counter() - start
    plan = plans[0]
    peak = peak_mib()
    duration, digest = verify(paths, results)
    return {
        "workers": workers or "auto",
        "backend": "sequential" if plan.limit == 1 else "process" if plan.processes else "thread",
        "limit": plan.limit,
        "tracks": len(paths),
        "audio_s": round(duration, 2),
        "seconds": round(elapsed, 3),
        "tracks_per_minute": round(60 * len(paths) / elapsed, 3),
        "cpu_cores": None if plan.processes and plan.limit > 1 else round(cpu / elapsed, 2),
        "available_mib": available // 2**20,
        "peak_mib": None if plan.processes and plan.limit > 1 else peak,
        "digest": digest,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--count", type=int, default=16)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--workers", type=int, nargs="+", default=[1, 2, 4, 8, 16])
    parser.add_argument(
        "--processes",
        type=int,
        nargs="+",
        default=[],
        help="Also test reusable process pools of these sizes",
    )
    parser.add_argument("--auto", action="store_true", help="Include the automatic public API")
    parser.add_argument("--repeat", type=int, default=3)
    args = parser.parse_args()
    workers: list[int] = args.workers
    if min(args.repeat, args.count, *workers, *args.processes) < 1 or len(set(workers)) != len(
        workers
    ):
        parser.error("Use positive counts and distinct positive worker limits.")
    files = sorted(
        p for p in args.directory.rglob("*") if p.suffix.lower() == ".mp3" and p.is_file()
    )
    if len(files) < args.count:
        parser.error(f"Found only {len(files)} MP3 files.")
    if any(n > 61 for n in args.processes) and sys.platform == "win32":
        parser.error("Windows supports up to 61 pool processes.")
    sample = random.Random(args.seed).sample(files, args.count)
    payload = json.dumps([str(p) for p in sample])
    if args.auto:
        workers.append(0)  # Internal sentinel for the automatic trial.
    times: dict[int, list[float]] = {n: [] for n in workers}
    expected = None
    for index in range(args.repeat):
        for n in workers if index % 2 == 0 else reversed(workers):
            output = subprocess.check_output(
                [sys.executable, "-m", "examples.batch_benchmark", "--trial", str(n)],
                input=payload,
                text=True,
            )
            row = json.loads(output)
            digest = row.pop("digest")
            if expected is not None and digest != expected:
                raise RuntimeError("Analysis JSON changed between trials.")
            expected = digest
            times[n].append(row["seconds"])
            print(json.dumps({"round": index + 1, **row}), flush=True)
    if not isinstance(expected, str):
        raise RuntimeError("Missing reference analysis digest.")
    baseline = median(times[workers[0]])
    for n, values in times.items():
        seconds = median(values)
        print(
            json.dumps(
                {
                    "workers": n or "auto",
                    "median_s": seconds,
                    "speedup": round(baseline / seconds, 3),
                }
            )
        )

    for n in args.processes:
        compare_pool(sample, n, args.repeat, expected, baseline)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--trial"]:
        print(
            json.dumps(measure([Path(p) for p in json.load(sys.stdin)], int(sys.argv[2]) or None))
        )
    else:
        main()
