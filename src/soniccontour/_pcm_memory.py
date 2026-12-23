# SPDX-License-Identifier: GPL-3.0-only
"""Scope each shared PCM mapping to one admitted process task."""

import mmap
import os
import sys
from collections.abc import Generator
from contextlib import contextmanager
from multiprocessing.shared_memory import SharedMemory

import numpy as np

from .pcm import PCMSource, Reference, metadata_for, sample_view, shared_offset


@contextmanager
def publish(source: PCMSource) -> Generator[Reference]:
    """Borrow caller memory or copy once after scheduler admission."""
    metadata = metadata_for(source)
    data = sample_view(source)
    offset = shared_offset(source, data)
    block = source.shared_memory
    owned = block is None
    if block is None:
        block = SharedMemory(create=True, size=data.nbytes)
    try:
        if owned:
            if sys.platform == "linux":
                # A sparse tmpfs mapping can SIGBUS on first write in containers.
                # Reserve pages before copying, so ENOSPC triggers local retry.
                fd = os.open("/dev/shm/" + block.name, os.O_RDWR)
                try:
                    os.posix_fallocate(fd, 0, data.nbytes)
                finally:
                    os.close(fd)
            np.copyto(np.ndarray(data.shape, dtype=np.float32, buffer=block.buf), data)
        yield Reference(
            block=block.name,
            frames=len(data),
            channels=data.shape[1],
            offset=offset,
            metadata=metadata,
        )
    finally:
        if owned:
            try:
                block.unlink()
            finally:
                block.close()


@contextmanager
def _borrow(name: str) -> Generator[memoryview | mmap.mmap]:
    # Standalone subprocesses must never register another process's segment
    # with their own resource tracker. Even an attach failure must leave unlink to the owner.
    if sys.platform == "win32":
        block = SharedMemory(name)
    else:
        # CPython POSIX extension is unavailable to Windows type checkers.
        import _posixshmem  # pyright: ignore[reportMissingModuleSource]

        fd = _posixshmem.shm_open("/" + name.lstrip("/"), os.O_RDONLY, 0)
        try:
            with mmap.mmap(fd, os.fstat(fd).st_size, access=mmap.ACCESS_READ) as mapping:
                yield mapping
        finally:
            os.close(fd)
        return
    try:
        assert block.buf is not None
        yield block.buf
    finally:
        block.close()


@contextmanager
def attach(ref: Reference) -> Generator[PCMSource]:
    """Keep the worker mapping open until all readers have finished."""
    with _borrow(ref.block) as buffer:
        data = np.ndarray(
            (ref.frames, ref.channels), dtype=np.float32, buffer=buffer, offset=ref.offset
        )
        data.flags.writeable = False
        yield PCMSource(data, **ref.metadata.model_dump())
