# SPDX-License-Identifier: GPL-3.0-only
"""Run the same PCM workloads on every host and record unavailable cases."""

import hashlib
import platform
from collections.abc import Generator
from contextlib import contextmanager
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch

import numpy as np

import soniccontour as sc
from examples.benchmark import peak_mib
from soniccontour._batch_resources import available_bytes, fits, working_bytes

from .hardware import MIB, detect, package
from .report import CASES, CUDA_MINUTES, MODES, RATE, REPEATS, Device, Report, Status, Trial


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


@contextmanager
def session(mode: Device) -> Generator[int | None, None, None]:
    if mode == "cpu":
        yield None
        return

    from soniccontour import _cuda

    limit = 0

    class MeasuredCuda(_cuda.Cuda):
        def __init__(self) -> None:
            nonlocal limit
            super().__init__()
            limit = self.pool.get_limit() // MIB

    # Only this CLI process changes the factory. Never share plans or a pool across trials.
    with patch.object(_cuda, "Cuda", MeasuredCuda):
        try:
            if not sc.warmup(mode, idle_timeout_s=None) or not limit:
                raise RuntimeError("Warm-up failed")
            yield limit
        finally:
            sc.shutdown()


def measure(sources: list[sc.PCMSource] | None, duration: int, mode: Device) -> Trial:
    pool = None
    count = len(sources) if sources is not None else 1

    def result(status: Status) -> Trial:
        return Trial(count=count, duration_s=duration, mode=mode, status=status, pool_mib=pool)

    try:
        with session(mode) as pool:
            if mode == "cuda" and pool is not None and required_pool_mib(duration) > pool:
                return result("pool-unavailable")
            if sources is None:
                # For long CUDA-only trials check both budgets before allocating PCM.
                if not enough_memory(1, duration):
                    return result("low-ram")
                sources = inputs(1, duration)
            workers = 4 if count <= 8 else count
            timings: list[float] = []
            reference = ""
            for iteration in range(REPEATS + 1):
                start = perf_counter()
                rows = sc.analyze_pcm_batch(sources, workers=workers, backend="thread", device=mode)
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
                pool_mib=pool,
            )
    except MemoryError:
        return result("oom")
    except (OSError, ValueError, RuntimeError, ImportError) as error:
        print(f"Trial failed ({type(error).__name__})", flush=True)
        return result("failed")


def run_case(count: int, duration: int, cuda: bool) -> list[Trial]:
    sources: list[sc.PCMSource] = []
    if enough_memory(count, duration):
        try:
            sources = inputs(count, duration)
        except MemoryError:
            pass
    trials: list[Trial] = []
    for mode in MODES:
        if mode != "cpu" and not cuda:
            trial = Trial(count=count, duration_s=duration, mode=mode, status="no-cuda")
        elif not sources:
            trial = Trial(count=count, duration_s=duration, mode=mode, status="low-ram")
        else:
            trial = measure(sources, duration, mode)
        trials.append(trial)
        progress(trial)
    return trials


def progress(trial: Trial) -> None:
    detail = f"{trial.seconds:.3f} s" if trial.seconds else trial.status
    budget = f"  pool {trial.pool_mib} MiB" if trial.pool_mib else ""
    print(f"{trial.count} x {trial.duration_s}s  {trial.mode:<10} {detail}{budget}", flush=True)


def run() -> Report:
    hardware = detect()
    print(f"{hardware.cpu} | {hardware.gpu or 'GPU unknown'} | CUDA {hardware.cuda}", flush=True)
    cuda = hardware.cuda == "ready"
    trials = [t for n, s in CASES for t in run_case(n, s, cuda)]
    for minutes in CUDA_MINUTES:
        seconds = minutes * 60
        trial = (
            measure(None, seconds, "cuda")
            if cuda
            else Trial(count=1, duration_s=seconds, mode="cuda", status="no-cuda")
        )
        trials.append(trial)
        progress(trial)
    return Report(
        hardware=hardware,
        soniccontour=version("soniccontour"),
        python=platform.python_version(),
        numpy=version("numpy"),
        scipy=version("scipy"),
        cupy=package("cupy-cuda13x"),
        peak_rss_mib=peak_mib(),
        trials=trials,
    )
