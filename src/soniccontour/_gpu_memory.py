# SPDX-License-Identifier: GPL-3.0-only
"""Size a CUDA worker's memory pool from free device bytes at startup."""

import ctypes

_GIB = 1024**3


def pool_limit(cuda_free: int, driver_free: int | None) -> int:
    """Keep at least one third free for the desktop, other apps and FFT workspaces."""
    free = cuda_free if driver_free is None else min(cuda_free, driver_free)
    if free < _GIB:
        raise RuntimeError("Less than 1 GiB of free GPU memory.")
    return free * 2 // 3


class _Memory(ctypes.Structure):
    """NVML's v1 nvmlMemory_t reports device-wide counts in bytes."""

    _fields_ = [
        ("total", ctypes.c_ulonglong),
        ("free", ctypes.c_ulonglong),
        ("used", ctypes.c_ulonglong),
    ]


def windows_free(pci_bus_id: str) -> int | None:
    """Query the same adapter even when CUDA devices have been reordered."""
    try:
        # LOAD_LIBRARY_SEARCH_SYSTEM32 restricts lookup to the Windows driver directory.
        nvml = ctypes.CDLL("nvml.dll", winmode=0x00000800)
        shutdown = nvml.nvmlShutdown
        if nvml.nvmlInit_v2() != 0:
            return None
        try:
            handle = ctypes.c_void_p()
            if nvml.nvmlDeviceGetHandleByPciBusId_v2(
                pci_bus_id.encode("ascii"), ctypes.byref(handle)
            ):
                return None
            memory = _Memory()
            if nvml.nvmlDeviceGetMemoryInfo(handle, ctypes.byref(memory)):
                return None
            return memory.free
        finally:
            shutdown()
    except (AttributeError, OSError):
        # NVML is optional. CUDA's own free-memory reading still bounds the pool.
        return None
