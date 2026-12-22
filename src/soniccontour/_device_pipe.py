# SPDX-License-Identifier: GPL-3.0-only
"""Exchange numerical arrays over the existing private batch pipes."""

import mmap
import sys
from collections.abc import Generator, Sequence
from contextlib import contextmanager
from typing import IO

import numpy as np

from ._device import Compute, DeviceError, Output
from .audio import CHROMA_FPS, FPS, RATE, AudioArray, FeatureArray
from .models import Model


class _Job(Model):
    rows: int
    columns: int
    rate: int
    rms: float
    mapping: str | None

    @property
    def shapes(self) -> list[tuple[int, int]]:
        if not self.rate:
            return [(self.rows, self.columns)]
        length = (self.rows * RATE + self.rate - 1) // self.rate
        return [(length // (RATE // FPS) + 1, 257), (length // (RATE // CHROMA_FPS) + 1, 4097)]


class _Reply(Model):
    loudness: float | None = None
    error: str | None = None
    scalar: bool = False


@contextmanager
def _mapping(job: _Job) -> Generator[mmap.mmap | None, None, None]:
    # Windows pagefile-backed mappings avoid copying full tracks through pipes.
    # On POSIX use pipes, including in containers with small /dev/shm limits.
    if sys.platform == "win32" and job.mapping:
        size = max(job.rows * job.columns, sum(r * c for r, c in job.shapes))
        try:
            mapping = mmap.mmap(-1, size * (4 if job.rate else 8), tagname=job.mapping)
        except (OSError, MemoryError) as error:
            # The child has not sent a header yet, so local CPU retry is safe.
            raise DeviceError("Cannot allocate shared memory for CUDA transfer.") from error
        with mapping as shared:
            yield shared
    else:
        yield None


def _read(
    stream: IO[bytes] | mmap.mmap, shape: tuple[int, int], native: bool
) -> AudioArray | FeatureArray:
    raw = stream.read(shape[0] * shape[1] * (4 if native else 8))
    if native:
        return np.frombuffer(raw, dtype=np.float32).reshape(shape)
    return np.frombuffer(raw, dtype=np.float64).reshape(shape)


def request(data: AudioArray | FeatureArray, rate: int, rms: float) -> Output:
    """Ask the parent for a single GPU operation while retaining the CPU input."""
    mapping = None
    if sys.platform == "win32":
        from uuid import uuid4

        mapping = uuid4().hex
    job = _Job(
        rows=data.shape[0],
        columns=data.shape[1],
        rate=rate,
        rms=rms,
        mapping=mapping,
    )
    with _mapping(job) as shared:
        writer = sys.stdout.buffer
        raw = memoryview(np.ascontiguousarray(data)).cast("B")
        if shared:
            shared.write(raw)
        writer.write(b"@" + job.model_dump_json().encode() + b"\n")
        if not shared:
            writer.write(raw)
        writer.flush()
        reply = _Reply.model_validate_json(sys.stdin.buffer.readline())
        if reply.error:
            raise DeviceError(reply.error)
        if reply.scalar:
            return reply.loudness
        if shared:
            shared.seek(0)
        arrays = [_read(shared or sys.stdin.buffer, shape, bool(rate)) for shape in job.shapes]
    if not rate:
        return np.asarray(arrays[0], dtype=np.float64)
    return (
        reply.loudness,
        np.asarray(arrays[0], dtype=np.float32),
        np.asarray(arrays[1], dtype=np.float32),
    )


def respond(header: bytes, reader: IO[bytes], writer: IO[bytes], compute: Compute) -> None:
    """Serve a child's request using the batch's shared accelerator."""
    job = _Job.model_validate_json(header)
    with _mapping(job) as shared:
        shape = (job.rows, job.columns)
        data: AudioArray | FeatureArray
        if shared and job.rate:
            data = np.ndarray(shape, dtype=np.float32, buffer=shared)
        else:
            data = _read(shared or reader, shape, bool(job.rate))
        try:
            output = compute(data, job.rate, job.rms)
        except DeviceError as error:
            writer.write(_Reply(error=str(error)).model_dump_json().encode() + b"\n")
        else:
            arrays: Sequence[AudioArray | FeatureArray]
            if isinstance(output, tuple):
                loudness = output[0]
                arrays = [output[1], output[2]]
            elif isinstance(output, np.ndarray):
                loudness, arrays = None, [output]
            else:
                loudness, arrays = output, []
            if shared:
                shared.seek(0)
                for array in arrays:
                    shared.write(memoryview(np.ascontiguousarray(array)).cast("B"))
            writer.write(
                _Reply(loudness=loudness, scalar=not arrays).model_dump_json().encode() + b"\n"
            )
            if not shared:
                for array in arrays:
                    writer.write(memoryview(np.ascontiguousarray(array)).cast("B"))
        writer.flush()
