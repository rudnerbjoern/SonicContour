# SPDX-License-Identifier: GPL-3.0-only
"""Lazy, process-local CUDA worker shared by concurrent analysis calls."""

import math
import threading
from collections.abc import Callable, Generator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from importlib.util import find_spec
from typing import TYPE_CHECKING, Literal, overload

if TYPE_CHECKING:
    from ._cuda import Cuda
    from .audio import AudioArray, FeatureArray

type Device = Literal["auto", "cpu", "cuda"]
type Compute = Callable[[AudioArray | FeatureArray, int, float], Output]
type Output = tuple[float | None, AudioArray, AudioArray] | FeatureArray
_ERRORS = (ImportError, OSError, RuntimeError, ValueError, MemoryError)
_IDLE_SECONDS = 60.0


class DeviceError(RuntimeError):
    """The requested CUDA operation could not be completed."""


class _Worker:
    """Only the executor thread touches the CuPy allocator and FFT plans."""

    def __init__(self) -> None:
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="soniccontour-cuda")
        self.cuda: Cuda | None = None
        self.warmed = False
        self.prime_failed = False

    def initialize(self, device: Device, prime: bool) -> bool:
        try:
            if self.cuda is None:
                from ._cuda import Cuda

                self.cuda = Cuda()
            if prime and not self.warmed:
                self.cuda.warmup()
                self.prime_failed = False
                self.warmed = True
            return True
        except _ERRORS as error:
            if prime:
                self.prime_failed = True
            if device == "cuda":
                raise ValueError(
                    f"CUDA unavailable. Check the cuda extra and NVIDIA driver. {error}"
                ) from error
            return False

    def compute(self, data: "AudioArray | FeatureArray", rate: int, rms: float) -> Output:
        assert self.cuda is not None
        try:
            return self.cuda(data, rate, rms)
        except _ERRORS as error:
            raise DeviceError(f"CUDA computation failed: {error}") from error

    def close(self) -> None:
        try:
            if self.cuda is not None:
                self.pool.submit(self.cuda.close).result()
        finally:
            self.pool.shutdown()


class _Runtime:
    """Keep the worker alive until the last active caller releases it."""

    def __init__(self) -> None:
        self.condition = threading.Condition()
        self.worker: _Worker | None = None
        self.users = 0
        self.stopping = False
        self.timeout: float | None = _IDLE_SECONDS
        self.timer: threading.Timer | None = None

    def acquire(
        self, device: Device, *, prime: bool = False, timeout: float | None = _IDLE_SECONDS
    ) -> tuple[_Worker, Future[bool]]:
        with self.condition:
            self.condition.wait_for(lambda: not self.stopping)
            if self.timer:
                self.timer.cancel()
                self.timer = None
            if self.worker is None:
                self.worker = _Worker()
            if prime:
                self.timeout = timeout
            if self.worker.warmed:
                ready: Future[bool] = Future()
                ready.set_result(True)
            else:
                ready = self.worker.pool.submit(self.worker.initialize, device, prime)
            self.users += 1
            return self.worker, ready

    def release(self) -> None:
        with self.condition:
            self.users -= 1
            if self.users:
                return
            self.condition.notify_all()
            if self.stopping:
                return
            if self.worker is not None and (self.worker.cuda is None or self.worker.prime_failed):
                self._close()
            elif self.timeout is not None:
                self.timer = threading.Timer(self.timeout, self._expire)
                self.timer.daemon = True
                self.timer.start()

    def _expire(self) -> None:
        with self.condition:
            # A cancelled timer may already be waiting for this lock.
            if self.timer is threading.current_thread() and not self.users:
                self._close()

    def _close(self) -> None:
        if self.timer:
            self.timer.cancel()
            self.timer = None
        worker, self.worker = self.worker, None
        self.timeout = _IDLE_SECONDS
        if worker:
            worker.close()

    def shutdown(self) -> None:
        with self.condition:
            self.condition.wait_for(lambda: not self.stopping)
            self.stopping = True
            try:
                self.condition.wait_for(lambda: self.users == 0)
                self._close()
            finally:
                self.stopping = False
                self.condition.notify_all()


_runtime = _Runtime()


def cuda_memory() -> tuple[int, int]:
    """Return total VRAM and the running worker's startup pool limit in bytes."""
    with _runtime.condition:
        worker = _runtime.worker
        if worker is None or worker.cuda is None or not worker.warmed:
            raise RuntimeError("CUDA worker is not ready.")
        return worker.cuda.total_bytes, worker.cuda.pool_limit_bytes


def _eligible(device: Device) -> bool:
    if device not in ("auto", "cpu", "cuda"):
        raise ValueError("device must be auto, cpu or cuda.")
    return device == "cuda" or (device == "auto" and find_spec("cupy") is not None)


@contextmanager
def accelerator(device: Device) -> Generator[Compute | None, None, None]:
    """Share the same CUDA operations for automatic and explicit GPU analysis."""
    if not _eligible(device):
        yield None
        return
    worker, ready = _runtime.acquire(device)
    try:

        def execute(data: "AudioArray | FeatureArray", rate: int, rms: float) -> Output:
            future = worker.pool.submit(worker.compute, data, rate, rms)
            try:
                return future.result()
            except BaseException:
                # A caller may close borrowed PCM as soon as the call unwinds.
                if not future.cancel():
                    future.exception()
                raise

        yield execute if ready.result() else None
    finally:
        _runtime.release()


@overload
def warmup(
    device: Device = "auto",
    *,
    background: Literal[False] = False,
    idle_timeout_s: float | None = _IDLE_SECONDS,
) -> bool: ...


@overload
def warmup(
    device: Device = "auto",
    *,
    background: Literal[True],
    idle_timeout_s: float | None = _IDLE_SECONDS,
) -> Future[bool]: ...


def warmup(
    device: Device = "auto",
    *,
    background: bool = False,
    idle_timeout_s: float | None = _IDLE_SECONDS,
) -> bool | Future[bool]:
    """Prepare a shared CUDA worker before processing a music library.

    Parameters
    ----------
    device : {"auto", "cpu", "cuda"}
        Auto and CUDA prime loudness, resampling, spectra and local tempo kernels.
        Auto permits CPU fallback. CUDA requires a GPU. CPU is a no-op.
    background : bool
        Return a future immediately. Call its result() to wait or receive errors.
    idle_timeout_s : float or None
        Positive idle seconds before automatic release, default 60. Use None
        to keep the worker until shutdown. The latest warm-up sets this policy.

    Returns
    -------
    bool or Future[bool]
        True when CUDA is ready, False when using CPU.

    Raises
    ------
    ValueError
        For invalid options or if required CUDA initialization fails.

    Examples
    --------
    >>> ready = warmup(background=True)
    >>> using_cuda = ready.result()
    >>> shutdown()
    """
    if idle_timeout_s is not None and (
        isinstance(idle_timeout_s, bool)
        or not math.isfinite(idle_timeout_s)
        or not 0 < idle_timeout_s <= threading.TIMEOUT_MAX
    ):
        raise ValueError("idle_timeout_s must be a positive supported timeout or None.")
    if not _eligible(device):
        completed: Future[bool] = Future()
        completed.set_result(False)
        return completed if background else False
    _, ready = _runtime.acquire(device, prime=True, timeout=idle_timeout_s)

    def finish() -> bool:
        try:
            return ready.result()
        finally:
            _runtime.release()

    if not background:
        return finish()
    # Resolve user callbacks outside the GPU thread so they can start analyses.
    result: Future[bool] = Future()
    result.set_running_or_notify_cancel()

    def deliver() -> None:
        try:
            available = finish()
        except BaseException as error:
            result.set_exception(error)
        else:
            result.set_result(available)

    try:
        threading.Thread(target=deliver, name="soniccontour-warmup").start()
    except RuntimeError:
        finish()
        raise
    return result


def shutdown() -> None:
    """Wait for active GPU calls and release SonicContour's CUDA resources.

    Safe to call repeatedly. A later analysis can initialize a fresh worker.
    This leaves the host application's CUDA context and disk caches intact.

    Examples
    --------
    >>> shutdown()
    """
    _runtime.shutdown()
