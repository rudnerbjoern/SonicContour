# SPDX-License-Identifier: GPL-3.0-only
"""Run the same PCM workloads on every host and record unavailable cases."""

import hashlib
import platform
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

import numpy as np

import soniccontour as sc
from examples.benchmark import peak_mib
from soniccontour._batch_resources import available_bytes, cpu_limit, fits, working_bytes

from .hardware import detect, package
from .report import (
    CASES,
    CUDA_MINUTES,
    MODES,
    RATE,
    REPEATS,
    SCALING_CASE,
    Device,
    Hardware,
    Report,
    Status,
    Trial,
    WorkerStep,
    worker_limits,
)


def inputs(count: int, duration: int) -> list[sc.PCMSource]:
    sources: list[sc.PCMSource] = []
    for index in range(count):
        rng = np.random.Generator(np.random.PCG64(417 + index))
        values = rng.standard_normal((duration * RATE, 2), dtype=np.float32)
        values *= 0.075
        values.flags.writeable = False
        sources.append(sc.PCMSource(values, RATE, name=f"input-{index}"))
    return sources


def enough_memory(count: int, duration: int) -> bool:
    # Retain all inputs and one workspace. The scheduler bounds parallelism.
    frames = duration * RATE
    available = available_bytes()
    if not available:
        return duration == 30 and count <= 8
    return fits(working_bytes(frames, 2), count * frames * 8, available)


def required_pool_mib(seconds: int) -> int:
    # At 48 kHz stereo the active loudness arrays peak near 3.66 MiB/s.
    # Round up to 3.75 MiB/s plus 64 MiB for small allocations. Fragmentation
    # can still cause an OOM, recorded separately from a skipped test.
    return (seconds * 15 + 3) // 4 + 64


def measure(
    sources: list[sc.PCMSource] | None,
    duration: int,
    mode: Device,
    *,
    workers: int | None = None,
    pool_mib: int | None = None,
) -> Trial:
    count = len(sources) if sources is not None else 1

    def result(status: Status) -> Trial:
        return Trial(count=count, duration_s=duration, mode=mode, status=status, pool_mib=pool_mib)

    try:
        if mode == "cuda":
            if pool_mib is None:
                return result("no-cuda")
            if required_pool_mib(duration) > pool_mib:
                return result("pool-unavailable")
        if sources is None:
            # For long CUDA-only trials check both budgets before allocating PCM.
            if not enough_memory(1, duration):
                return result("low-ram")
            sources = inputs(1, duration)
        ceiling = workers if workers is not None else (4 if count <= 8 else count)
        timings: list[float] = []
        reference = ""
        for iteration in range(REPEATS + 1):
            # Inputs are already resident. Require room for the entire requested
            # pool before timing a scaling step, including its warm-up.
            if workers is not None and not fits(
                workers * working_bytes(duration * RATE, 2), 0, available_bytes()
            ):
                return result("low-ram")
            start = perf_counter()
            rows = sc.analyze_pcm_batch(sources, workers=ceiling, backend="thread", device=mode)
            elapsed = perf_counter() - start
            digest = hashlib.sha256()
            for source, row in zip(sources, rows, strict=True):
                if row.error or row.track is None:
                    return result(
                        "oom" if "out of memory" in (row.error or "").lower() else "failed"
                    )
                if row.path != Path(source.name) or row.track.file.duration_s != duration:
                    return result("failed")
                digest.update(row.track.to_json().encode())
            if iteration == 0:
                reference = digest.hexdigest()
            elif reference != digest.hexdigest():
                return result("unstable")
            else:
                timings.append(elapsed)
        return Trial(
            count=count,
            duration_s=duration,
            mode=mode,
            status="ok",
            times_s=timings,
            digest=reference,
            pool_mib=pool_mib,
        )
    except MemoryError:
        return result("oom")
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print(f"Trial failed ({type(error).__name__})", flush=True)
        return result("failed")


def prepare_inputs(count: int, duration: int) -> list[sc.PCMSource]:
    if enough_memory(count, duration):
        try:
            return inputs(count, duration)
        except MemoryError:
            pass
    return []


def run_case(
    count: int,
    duration: int,
    pool_mib: int | None,
    *,
    sources: list[sc.PCMSource] | None = None,
    workers: int | None = None,
) -> list[Trial]:
    if sources is None:
        sources = prepare_inputs(count, duration)
    trials: list[Trial] = []
    for mode in MODES:
        if mode == "cuda" and pool_mib is None:
            trial = Trial(count=count, duration_s=duration, mode=mode, status="no-cuda")
        elif not sources:
            trial = Trial(count=count, duration_s=duration, mode=mode, status="low-ram")
        else:
            trial = measure(
                sources,
                duration,
                mode,
                workers=workers,
                pool_mib=pool_mib if mode == "cuda" else None,
            )
        trials.append(trial)
        progress(trial, workers)
    return trials


def run_scaling(pool_mib: int | None) -> list[WorkerStep]:
    count, duration = SCALING_CASE
    sources = prepare_inputs(count, duration)
    return [
        WorkerStep(
            workers=workers,
            trials=run_case(count, duration, pool_mib, sources=sources, workers=workers),
        )
        for workers in worker_limits(cpu_limit(count, count))
    ]


def progress(trial: Trial, workers: int | None = None) -> None:
    detail = f"{trial.seconds:.3f} s" if trial.seconds else trial.status
    budget = f"  pool {trial.pool_mib} MiB" if trial.pool_mib else ""
    prefix = f"Workers {workers:>3}  " if workers is not None else ""
    print(
        f"{prefix}{trial.count} x {trial.duration_s}s  {trial.mode:<10} {detail}{budget}",
        flush=True,
    )


def run() -> Report:
    try:
        hardware, pool_mib = detect()
        return run_trials(hardware, pool_mib)
    finally:
        sc.shutdown()


def run_trials(hardware: Hardware, pool_mib: int | None) -> Report:
    print(f"{hardware.cpu} | {hardware.gpu or 'GPU unknown'} | CUDA {hardware.cuda}", flush=True)
    trials = [t for n, s in CASES for t in run_case(n, s, pool_mib)]
    for minutes in CUDA_MINUTES:
        seconds = minutes * 60
        trial = measure(None, seconds, "cuda", pool_mib=pool_mib)
        trials.append(trial)
        progress(trial)
    scaling = run_scaling(pool_mib)
    return Report(
        hardware=hardware,
        soniccontour=version("soniccontour"),
        python=platform.python_version(),
        numpy=version("numpy"),
        scipy=version("scipy"),
        cupy=package("cupy-cuda13x"),
        peak_rss_mib=peak_mib(),
        trials=trials,
        scaling=scaling,
    )
