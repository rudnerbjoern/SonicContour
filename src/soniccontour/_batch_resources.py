# SPDX-License-Identifier: GPL-3.0-only
"""Resource estimates for concurrent file analysis."""

import ctypes
import os
import sys
from pathlib import Path

import soundfile as sf

_MIB = 1024**2
# Leave headroom for other applications and temporary allocations by the parent.
_HOST_RESERVE = 512 * _MIB
_MINIMUM_FILE = 512 * _MIB


def cpu_limit(count: int, requested: int | None) -> int:
    """Use half the logical CPUs by default, with a minimum of one execution slot."""
    if requested is not None and (type(requested) is not int or requested < 1):
        raise ValueError("workers must be a positive integer.")
    cpus = os.process_cpu_count() if sys.version_info >= (3, 13) else os.cpu_count()
    logical = cpus or 1
    # Leave room for other work and avoid assuming SMT siblings are independent cores.
    return max(1, min(count, logical, requested or logical // 2))


def _mach_api() -> tuple[ctypes.CDLL, int]:
    """Load the macOS system library and the current task's Mach port."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib")
    return lib, ctypes.c_uint.in_dll(lib, "mach_task_self_").value


def _macos_available() -> int:
    """Estimate reclaimable physical memory without counting swap."""
    try:
        lib, task = _mach_api()
        # mach/host_info.h defines HOST_VM_INFO64 = 4 and HOST_INFO_MAX
        # as 1024 integer slots. The count is in slots, not bytes.
        stats = (ctypes.c_uint * 1024)()
        count = ctypes.c_uint(len(stats))
        host = lib.mach_host_self()
        if not host:
            return 0
        try:
            if lib.host_statistics64(host, 4, stats, ctypes.byref(count)) or count.value < 3:
                return 0
            # vm_statistics64 starts with free, active and inactive pages.
            # Free already includes speculative pages. Use the host page size.
            return (stats[0] + stats[2]) * max(0, lib.getpagesize())
        finally:
            lib.mach_port_deallocate(task, host)
    except (AttributeError, OSError, ValueError):
        return 0


def available_bytes() -> int:
    """Report available RAM constrained by commit or container headroom, zero if unknown."""
    if sys.platform == "darwin":
        return _macos_available()
    if sys.platform == "win32":

        class MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("size", ctypes.c_uint32),
                ("load", ctypes.c_uint32),
                ("total", ctypes.c_uint64),
                ("available", ctypes.c_uint64),
                ("total_commit", ctypes.c_uint64),
                ("available_commit", ctypes.c_uint64),
                ("other", ctypes.c_uint64 * 3),
            ]

        status = MemoryStatus()
        status.size = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return min(int(status.available), int(status.available_commit))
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
                    return max(0, available)
        except (OSError, ValueError, IndexError):
            return 0
    return 0


def inspect_file(path: Path) -> tuple[int, float]:
    """Estimate working bytes and duration in seconds from a recording header."""
    try:
        with path.open("rb") as stream, sf.SoundFile(stream) as source:
            frames = len(source)
            # Include 128 MiB for interpreter and libraries, then 24 bytes per sample
            # for decoded audio, filter copies and FFT workspaces. Small inputs
            # still need room for temporary arrays and worker startup.
            estimate = 128 * _MIB + frames * source.channels * 24
            duration = frames / source.samplerate if source.samplerate > 0 else 0.0
            return max(_MINIMUM_FILE, estimate), duration
    except (OSError, sf.SoundFileError, ValueError, OverflowError):
        # The analyzer will report the input error in its original position.
        return _MINIMUM_FILE, 0.0


def fits(required: int, reserved: int, available: int) -> bool:
    """Check a candidate against current free bytes and outstanding reservations."""
    return required + reserved + _HOST_RESERVE <= available
