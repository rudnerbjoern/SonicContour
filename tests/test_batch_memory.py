# SPDX-License-Identifier: GPL-3.0-only
"""Test batch scheduling with deterministic memory budgets on each host OS."""

import ctypes
import sys
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from soniccontour import _batch_resources as resources
from soniccontour import batch

_MIB = 1024**2


def _check_workers(tmp_path: Path, platform: str, expected: int) -> None:
    """Observe the pool size without depending on CPU count or decoding audio."""
    system_files = {"/proc/meminfo": tmp_path / "meminfo", "/sys/fs/cgroup": tmp_path}

    def local_path(path: str | Path) -> Path:
        return path if isinstance(path, Path) else system_files[path]

    # Missing inputs use the minimum per-file estimate.
    paths = [tmp_path / f"missing-{i}.mp3" for i in range(10)]
    with (
        patch.object(resources, "sys", platform=platform, version_info=sys.version_info),
        patch.object(resources, "os") as host,
        patch.object(resources, "Path", local_path),
    ):
        host.cpu_count.return_value = host.process_cpu_count.return_value = 10
        assert batch._plan(paths, 10, "auto", None).limit == expected
        results = batch.analyze_batch(paths, workers=10)
    assert [row.path for row in results] == paths
    assert all(row.error and row.track is None for row in results)


@pytest.mark.parametrize("success", [True, False])
def test_windows_memory(tmp_path: Path, success: bool) -> None:
    """Use the 64-bit available count only when the system call succeeds."""

    def fill_status(pointer: object) -> int:
        # ctypes.byref retains the original structure on the argument object.
        status = getattr(pointer, "_obj", None)
        assert status is not None and status.size == ctypes.sizeof(status)
        status.total = 16 * 1024**3
        status.available = 5 * 1024**3
        status.available_commit = 8 * 1024**3
        return int(success)

    with patch.object(ctypes, "windll", create=True) as dll:
        dll.kernel32.GlobalMemoryStatusEx.side_effect = fill_status
        # 5 GiB allows nine workers after reserving 512 MiB for the host.
        _check_workers(tmp_path, "win32", 9 if success else 1)
        dll.kernel32.GlobalMemoryStatusEx.assert_called()


@pytest.mark.parametrize(
    "limit,current,workers",
    [
        (None, None, 7),
        ("max", None, 7),
        (8192, 512, 7),
        (2048, 512, 2),
        (2048, 2048, 1),
        (2048, None, 1),
    ],
)
def test_linux_memory_budget(
    tmp_path: Path, limit: int | str | None, current: int | None, workers: int
) -> None:
    """Container headroom can reduce the 4 GiB host budget, but cannot increase it."""
    (tmp_path / "meminfo").write_text(
        "MemTotal: 16777216 kB\nMemAvailable: 4194304 kB\n", encoding="ascii"
    )
    if limit is not None:
        value = str(limit * _MIB) if isinstance(limit, int) else limit
        (tmp_path / "memory.max").write_text(value + "\n", encoding="ascii")
    if current is not None:
        (tmp_path / "memory.current").write_text(str(current * _MIB), encoding="ascii")
    _check_workers(tmp_path, "linux", workers)


@pytest.mark.parametrize("contents", [None, "MemFree: 42 kB", "MemAvailable:", "MemAvailable: bad"])
def test_linux_unknown_memory(tmp_path: Path, contents: str | None) -> None:
    if contents is not None:
        (tmp_path / "meminfo").write_text(contents, encoding="ascii")
    _check_workers(tmp_path, "linux", 1)


@pytest.mark.parametrize("page_size", [4096, 16384])
def test_macos_memory(tmp_path: Path, page_size: int) -> None:
    """Free plus inactive pages provide 2 GiB. Active pages stay reserved."""
    lib = Mock()
    lib.getpagesize.return_value = page_size
    lib.mach_host_self.return_value = 11

    def report(host: int, flavor: int, pages: ctypes.Array[ctypes.c_uint], count: object) -> int:
        assert (host, flavor) == (11, 4)
        pages[0] = 512 * _MIB // page_size
        pages[1] = 4096 * _MIB // page_size
        pages[2] = 1536 * _MIB // page_size
        return 0

    lib.host_statistics64.side_effect = report
    with patch.object(resources, "_mach_api", return_value=(lib, 7)):
        _check_workers(tmp_path, "darwin", 3)
    assert lib.mach_port_deallocate.call_count == lib.mach_host_self.call_count
    lib.mach_port_deallocate.assert_called_with(7, 11)


def test_macos_unknown_memory(tmp_path: Path) -> None:
    lib = Mock()
    lib.mach_host_self.return_value = 11
    lib.host_statistics64.return_value = 1
    with patch.object(resources, "_mach_api", return_value=(lib, 7)):
        _check_workers(tmp_path, "darwin", 1)
    lib.mach_port_deallocate.assert_called_with(7, 11)
    with patch.object(resources, "_mach_api", side_effect=OSError):
        _check_workers(tmp_path, "darwin", 1)


@pytest.mark.skipif(sys.platform != "darwin", reason="Requires native Mach counters")
def test_native_macos_memory() -> None:
    assert resources.available_bytes() > 0


def test_unknown_platform(tmp_path: Path) -> None:
    _check_workers(tmp_path, "unknown", 1)
