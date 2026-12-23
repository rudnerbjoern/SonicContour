# SPDX-License-Identifier: GPL-3.0-only
"""Run batch tasks in persistent interpreters with isolated BLAS settings."""

import os
import subprocess
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import AbstractContextManager, suppress
from pathlib import Path
from types import TracebackType
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from ._device import Compute, DeviceError
from .models import Model, Settings, Track
from .pcm import PCMSource, Reference, label

if TYPE_CHECKING:
    from .batch import BatchResult


class WorkerError(RuntimeError):
    """The host cannot start a child or the child stopped responding correctly."""


class Request(Model):
    """One line of JSON on the private input pipe."""

    path: Path
    pcm: Reference | None = None
    settings: Settings
    cache_dir: Path | None
    accelerated: bool = False
    fallback: bool = False


# A valid analysis is an object. File errors are plain JSON strings.
reply = TypeAdapter(Track | str)


class _Connection(threading.local):
    child: subprocess.Popen[bytes] | None = None


class ProcessPool(AbstractContextManager["ProcessPool"]):
    """One blocking pipe per thread keeps each child busy with at most one file."""

    def __init__(self, workers: int) -> None:
        self._threads = ThreadPoolExecutor(max_workers=workers)
        self._connection = _Connection()
        self._children: list[subprocess.Popen[bytes]] = []

    def submit(
        self,
        path: Path | PCMSource,
        settings: Settings,
        cache_dir: Path | None,
        *,
        compute: Compute | None = None,
        fallback: bool = False,
    ) -> Future["BatchResult"]:
        if isinstance(path, PCMSource):
            return self._threads.submit(self._run_pcm, path, settings, compute, fallback)
        task = Request(
            path=path,
            settings=settings,
            cache_dir=cache_dir,
            accelerated=compute is not None,
            fallback=fallback,
        )
        return self._threads.submit(self._run, task, compute)

    def _run_pcm(
        self, source: PCMSource, settings: Settings, compute: Compute | None, fallback: bool
    ) -> "BatchResult":
        from ._pcm_memory import publish
        from .batch import BatchResult

        try:
            with publish(source) as ref:
                task = Request(
                    path=label(source),
                    pcm=ref,
                    settings=settings,
                    cache_dir=None,
                    accelerated=compute is not None,
                    fallback=fallback,
                )
                return self._run(task, compute, source)
        except ValueError as error:
            return BatchResult(label(source), None, str(error))
        except (OSError, MemoryError, OverflowError) as error:
            raise WorkerError("Shared memory unavailable.") from error

    def _run(
        self, task: Request, compute: Compute | None, source: PCMSource | None = None
    ) -> "BatchResult":
        from .batch import BatchResult

        try:
            child = self._connection.child
            if child is None:
                # A frozen host's executable would relaunch the application.
                if not sys.executable or getattr(sys, "frozen", False):
                    raise WorkerError("No standalone Python interpreter available.")
                # Set the environment before NumPy loads without mutating the caller.
                child = subprocess.Popen(
                    [sys.executable, "-P", "-m", "soniccontour._batch_worker"],
                    env={**os.environ, "OPENBLAS_NUM_THREADS": "1"},
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                )
                self._children.append(child)
                self._connection.child = child
            assert child.stdin is not None and child.stdout is not None
            child.stdin.write(task.model_dump_json().encode() + b"\n")
            child.stdin.flush()
            line = child.stdout.readline()
            while line.startswith(b"@") and compute is not None:
                from ._device_pipe import respond

                respond(line[1:], child.stdout, child.stdin, compute, source)
                line = child.stdout.readline()
            result = reply.validate_json(line)
        except (OSError, ValueError, DeviceError, MemoryError) as error:
            raise WorkerError("Batch worker unavailable or returned invalid data.") from error
        if isinstance(result, str):
            return BatchResult(task.path, None, result)
        return BatchResult(task.path, result, None)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._threads.shutdown(cancel_futures=exc_type is not None)
        # Signal EOF to every worker before waiting so interpreter exits overlap.
        for child in self._children:
            assert child.stdin is not None and child.stdout is not None
            with suppress(OSError):
                child.stdin.close()
            child.stdout.close()
        for child in self._children:
            child.wait()
