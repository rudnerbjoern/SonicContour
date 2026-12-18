# SPDX-License-Identifier: GPL-3.0-only
"""Test batch scheduling with deterministic memory budgets on either host OS."""

import ctypes
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import pytest

from soniccontour import analyze_batch, batch

_MIB = 1024**2


def _check_workers(tmp_path: Path, platform: str, expected: int) -> None:
    """Observe the pool size without depending on CPU count or decoding audio."""
    system_files = {"/proc/meminfo": tmp_path / "meminfo", "/sys/fs/cgroup": tmp_path}

    def local_path(path: str | Path) -> Path:
        return path if isinstance(path, Path) else system_files[path]

    # Missing inputs exercise scheduling and still return one error per path.
    paths = [tmp_path / f"missing-{i}.mp3" for i in range(10)]
    with (
        patch.object(batch, "sys", platform=platform, version_info=sys.version_info),
        patch.object(batch, "os") as host,
        patch.object(batch, "Path", local_path),
        patch.object(batch, "ThreadPoolExecutor", wraps=ThreadPoolExecutor) as pool,
    ):
        host.cpu_count.return_value = host.process_cpu_count.return_value = 10
        results = analyze_batch(paths, workers=10)
        if expected == 1:
            pool.assert_not_called()
        else:
            pool.assert_called_once_with(max_workers=expected)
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
        return int(success)

    with patch.object(ctypes, "windll", create=True) as dll:
        dll.kernel32.GlobalMemoryStatusEx.side_effect = fill_status
        # 5 GiB allows nine workers after reserving 512 MiB for the host.
        _check_workers(tmp_path, "win32", 9 if success else 1)
        dll.kernel32.GlobalMemoryStatusEx.assert_called_once()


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


def test_unknown_platform(tmp_path: Path) -> None:
    _check_workers(tmp_path, "unknown", 1)
