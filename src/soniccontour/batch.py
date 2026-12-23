# SPDX-License-Identifier: GPL-3.0-only
"""Ordered offline analysis with bounded file-level concurrency."""

from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from contextlib import ExitStack
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import Literal

from ._batch_pool import ProcessPool, WorkerError
from ._batch_resources import available_bytes as _available_bytes
from ._batch_resources import cpu_limit, fits, inspect_file, working_bytes
from ._device import Compute, Device, accelerator
from .analyzer import analyze_file, pcm_snapshot
from .models import Settings, Track
from .pcm import PCMSource, label, metadata_for, require_pcm, sample_view

type _Input = Path | PCMSource

type BatchBackend = Literal["auto", "thread", "process"]


@dataclass(frozen=True, slots=True)
class BatchResult:
    """One input path and either its analysis or a readable error message."""

    path: Path
    track: Track | None
    error: str | None


@dataclass(frozen=True, slots=True)
class _Plan:
    limit: int
    processes: bool
    sizes: list[int]


def _use_processes(
    backend: BatchBackend, count: int, duration_s: float, cache_dir: Path | None
) -> bool:
    # Avoid paying interpreter startup costs for short jobs or likely cache hits.
    return backend == "process" or (
        backend == "auto" and cache_dir is None and count >= 8 and duration_s >= 480
    )


def _cost(source: _Input) -> tuple[int, float]:
    if isinstance(source, Path):
        return inspect_file(source)
    try:
        data = sample_view(source)
        rate = metadata_for(source).sample_rate_hz
    except ValueError:
        return working_bytes(0, 0), 0.0
    return working_bytes(len(data), data.shape[1]), len(data) / rate


def _plan(
    paths: Sequence[_Input], requested: int | None, backend: BatchBackend, cache_dir: Path | None
) -> _Plan:
    if backend not in ("auto", "thread", "process"):
        raise ValueError("backend must be auto, thread or process.")
    limit = cpu_limit(len(paths), requested)
    if limit == 1:
        return _Plan(1, False, [])
    available = _available_bytes()
    if not available:
        return _Plan(1, False, [])
    files = [_cost(path) for path in paths]
    sizes = [size for size, _ in files]
    processes = _use_processes(backend, len(paths), sum(d for _, d in files), cache_dir)
    if not processes and requested is None:
        limit = min(limit, 2)
    return _Plan(_capacity(sizes, limit, available), processes, sizes)


def _capacity(sizes: list[int], limit: int, available: int) -> int:
    """Bound the pool by the cheapest concurrent set. Admission checks actual files."""
    reserved = 0
    for index, size in enumerate(sorted(sizes)[:limit]):
        if not fits(size, reserved, available):
            return max(1, index)
        reserved += size
    return limit


def _dispatch(
    paths: Sequence[_Input], plan: _Plan, submit: Callable[[_Input], Future[BatchResult]]
) -> list[BatchResult | None]:
    """Drain running work on infrastructure failure. Leave unfinished slots for retry."""
    results: list[BatchResult | None] = [None] * len(paths)
    active: dict[Future[BatchResult], int] = {}
    reserved = 0
    cursor = 0
    failed = False
    while active or (not failed and cursor < len(paths)):
        available = _available_bytes()
        while not failed and cursor < len(paths) and len(active) < plan.limit:
            size = plan.sizes[cursor]
            # Always allow one recording to make progress, even on an unknown budget.
            if active and not fits(size, reserved, available):
                break
            active[submit(paths[cursor])] = cursor
            reserved += size
            cursor += 1
        completed, _ = wait(active, return_when=FIRST_COMPLETED)
        for future in completed:
            index = active.pop(future)
            reserved -= plan.sizes[index]
            try:
                results[index] = future.result()
            except WorkerError:
                failed = True
    return results


def analyze_batch(
    paths: Iterable[str | PathLike[str]],
    *,
    settings: Settings | None = None,
    workers: int | None = None,
    cache_dir: str | PathLike[str] | None = None,
    backend: BatchBackend = "auto",
    device: Device = "auto",
) -> list[BatchResult]:
    """Analyze local files in input order with independent error reporting.

    Parameters
    ----------
    paths : iterable of str or path-like
        One path per input recording, including any duplicates.
    settings : Settings or None
        Shared detection settings, with the same defaults as `analyze`.
    workers : int or None
        Positive concurrency ceiling. One runs sequentially. Defaults to half
        the logical CPUs for processes and at most two threads. Available
        memory and CPU count can reduce concurrency.
    cache_dir : str or path-like or None
        Optional trusted local result directory shared by all files.
    backend : {"auto", "thread", "process"}
        Auto uses processes for at least eight inputs totaling at least
        480 seconds without a cache directory. Otherwise it uses threads.
        Processes are reused within the call. If a child fails, unfinished
        inputs are retried sequentially in the caller.
    device : {"auto", "cpu", "cuda"}
        Auto accelerates loudness in large uncached process batches when
        available and in smaller uncached batches after warmup(). Auto retries
        on CPU if acceleration fails. Explicit CUDA also
        accelerates resampling, spectra and local tempo correlations. It requires
        the optional cuda extra. GPU results may differ slightly in rounding.

    Returns
    -------
    list of BatchResult
        One record per input, including errors for unreadable files.

    Raises
    ------
    ValueError
        If a worker limit or execution mode is invalid or required CUDA is unavailable.

    Examples
    --------
    >>> results = analyze_batch(["first.mp3", "second.mp3"], workers=2)
    """
    with BatchSession() as session:
        return session.run(
            paths,
            settings or Settings.model_validate({}),
            workers,
            Path(cache_dir) if cache_dir is not None else None,
            backend,
            device,
        )


class BatchSession(ExitStack):
    """Own one reusable CPU pool for a sequence of non-overlapping requests."""

    def __init__(self) -> None:
        super().__init__()
        self.pool: ProcessPool | ThreadPoolExecutor | None = None
        self.capacity = 0

    def _pool(self, plan: _Plan) -> ProcessPool | ThreadPoolExecutor:
        if (
            self.pool is None
            or self.capacity < plan.limit
            or isinstance(self.pool, ProcessPool) != plan.processes
        ):
            self.close()
            self.pool = (
                self.enter_context(ProcessPool(plan.limit))
                if plan.processes
                else self.enter_context(ThreadPoolExecutor(max_workers=plan.limit))
            )
            self.capacity = plan.limit
        return self.pool

    def run(
        self,
        paths: Iterable[str | PathLike[str]],
        options: Settings,
        workers: int | None,
        directory: Path | None,
        backend: BatchBackend,
        device: Device,
    ) -> list[BatchResult]:
        sources = [Path(p) for p in paths]
        return self.run_sources(sources, options, workers, directory, backend, device)

    def run_sources(
        self,
        sources: Sequence[_Input],
        options: Settings,
        workers: int | None,
        directory: Path | None,
        backend: BatchBackend,
        device: Device,
    ) -> list[BatchResult]:
        plan = _plan(sources, workers, backend, directory)
        automatic = plan.processes and plan.limit > 1 and directory is None and len(sources) >= 8
        with accelerator(
            device, automatic=automatic, small_batch=bool(sources) and directory is None
        ) as compute:
            try:
                return self._run_batch(sources, plan, options, directory, compute, device == "auto")
            except BaseException:
                self.close()
                self.pool = None
                raise

    def _run_batch(
        self,
        sources: Sequence[_Input],
        plan: _Plan,
        options: Settings,
        directory: Path | None,
        compute: Compute | None,
        fallback: bool,
    ) -> list[BatchResult]:
        def process(source: _Input) -> BatchResult:
            path = source if isinstance(source, Path) else label(source)
            try:
                if isinstance(source, PCMSource):
                    track = pcm_snapshot(
                        source, options, parallel=False, compute=compute, fallback=fallback
                    ).analyze()
                else:
                    track = analyze_file(
                        source,
                        options,
                        directory,
                        parallel=False,
                        compute=compute,
                        fallback=fallback,
                    )
                return BatchResult(path, track, None)
            except (OSError, ValueError) as error:
                return BatchResult(path, None, str(error))

        if plan.limit == 1:
            return [process(p) for p in sources]
        pool = self._pool(plan)
        if isinstance(pool, ThreadPoolExecutor):
            rows = _dispatch(sources, plan, lambda path: pool.submit(process, path))
        else:
            rows = _dispatch(
                sources,
                plan,
                lambda path: pool.submit(
                    path, options, directory, compute=compute, fallback=fallback
                ),
            )
        if None in rows:
            self.close()
            self.pool = None
        return [row if row is not None else process(sources[i]) for i, row in enumerate(rows)]


def analyze_pcm_batch(
    sources: Iterable[PCMSource],
    *,
    settings: Settings | None = None,
    workers: int | None = None,
    backend: BatchBackend = "auto",
    device: Device = "auto",
) -> list[BatchResult]:
    """Analyze borrowed recordings with ordered, independent results.

    Parameters
    ----------
    sources : iterable of PCMSource
        Keep every input alive and unchanged through return. Process workers
        borrow shared blocks or receive one shared copy per active recording.
    settings : Settings or None
        Detection options shared by all recordings.
    workers : int or None
        Positive concurrency ceiling. One selects sequential execution.
    backend : {"auto", "thread", "process"}
        Auto selects processes from eight recordings totaling 480 seconds.
        CPU and available memory may reduce concurrency.
    device : {"auto", "cpu", "cuda"}
        Same GPU selection and automatic CPU retry as analyze_batch.

    Returns
    -------
    list of BatchResult
        Input order, with path derived from name and either track or error.

    Raises
    ------
    ValueError
        For invalid execution options or unavailable required CUDA.

    Examples
    --------
    >>> rows = analyze_pcm_batch([PCMSource(samples, 48000)], workers=1)
    """
    valid: list[PCMSource] = []
    errors: dict[int, BatchResult] = {}
    for index, source in enumerate(sources):
        try:
            valid.append(require_pcm(source))
        except ValueError as error:
            errors[index] = BatchResult(Path("pcm"), None, str(error))
    with BatchSession() as session:
        rows = session.run_sources(
            valid, settings or Settings.model_validate({}), workers, None, backend, device
        )
    if not errors:
        return rows
    results = iter(rows)
    return [errors[i] if i in errors else next(results) for i in range(len(rows) + len(errors))]
