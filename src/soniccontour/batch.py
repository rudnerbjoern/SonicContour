# SPDX-License-Identifier: GPL-3.0-only
"""Ordered offline analysis with bounded file-level concurrency."""

import os
import sys
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from os import PathLike
from pathlib import Path

import soundfile as sf

from .analyzer import analyze_file
from .models import Settings, Track

_MIB = 1024**2


@dataclass(frozen=True, slots=True)
class BatchResult:
    """One input path and either its analysis or a readable error message."""

    path: Path
    track: Track | None
    error: str | None


def _available_bytes() -> int:
    """Estimate free physical memory. Unknown budgets force sequential analysis."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("size", wintypes.DWORD),
                ("load", wintypes.DWORD),
                ("total", ctypes.c_uint64),
                ("available", ctypes.c_uint64),
                ("other", ctypes.c_uint64 * 5),
            ]

        status = MemoryStatus()
        status.size = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.available)
    elif sys.platform == "linux":
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemAvailable:"):
                    available = int(line.split()[1]) * 1024
                    group = Path("/sys/fs/cgroup")
                    limit = group / "memory.max"
                    if limit.exists() and (value := limit.read_text().strip()) != "max":
                        available = min(
                            available, int(value) - int((group / "memory.current").read_text())
                        )
                    return available
        except (OSError, ValueError, IndexError):
            return 0
    return 0


def _worker_limit(paths: list[Path], requested: int | None) -> int:
    if requested is not None and (type(requested) is not int or requested < 1):
        raise ValueError("workers must be a positive integer.")
    cpus = os.process_cpu_count() if sys.version_info >= (3, 13) else os.cpu_count()
    limit = min(len(paths), requested or 2, cpus or 1)
    if limit <= 1:
        return 1
    # Reserve space for the host, decoded audio, filter copies and FFT workspaces.
    budget = _available_bytes() - 512 * _MIB
    per_worker = 512 * _MIB
    if budget < 2 * per_worker:
        return 1
    for path in paths:
        try:
            with path.open("rb") as stream, sf.SoundFile(stream) as source:
                per_worker = max(per_worker, 128 * _MIB + len(source) * source.channels * 24)
        except (OSError, sf.SoundFileError, ValueError):
            continue  # Report a bad input in its original position.
    return max(1, min(limit, budget // per_worker))


def analyze_batch(
    paths: Iterable[str | PathLike[str]],
    *,
    settings: Settings | None = None,
    workers: int | None = None,
    cache_dir: str | PathLike[str] | None = None,
) -> list[BatchResult]:
    """Analyze local files in input order with independent error reporting.

    Parameters
    ----------
    paths : iterable of str or path-like
        One path per input recording, including any duplicates.
    settings : Settings or None
        Shared detection settings, with the same defaults as `analyze`.
    workers : int or None
        Positive upper bound on concurrent files. One runs sequentially.
        Default at most two, subject to available processors and memory.
    cache_dir : str or path-like or None
        Optional trusted local result directory shared by all files.

    Returns
    -------
    list of BatchResult
        One record per input, including errors for unreadable files.

    Raises
    ------
    ValueError
        If the worker limit is invalid.

    Examples
    --------
    >>> results = analyze_batch(["first.mp3", "second.mp3"], workers=2)
    """
    sources = [Path(p) for p in paths]
    limit = _worker_limit(sources, workers)
    options = settings or Settings.model_validate({})

    def process(path: Path) -> BatchResult:
        try:
            return BatchResult(path, analyze_file(path, options, cache_dir, parallel=False), None)
        except (OSError, ValueError) as error:
            return BatchResult(path, None, str(error))

    if limit == 1:
        return [process(p) for p in sources]
    with ThreadPoolExecutor(max_workers=limit) as pool:
        return list(pool.map(process, sources))
