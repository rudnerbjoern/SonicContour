# SPDX-License-Identifier: GPL-3.0-only
"""Acceptance tests for adaptive batch resource estimates."""

import ctypes
from pathlib import Path
from unittest.mock import patch

import pytest

from soniccontour import _batch_resources as resources

_MIB = 1024**2


@pytest.mark.parametrize(
    "cpus,count,requested,expected",
    [
        (28, 48, None, 14),
        (5, 48, None, 2),
        (1, 48, None, 1),
        (None, 48, 4, 1),
        (28, 48, 24, 24),
        (28, 48, 32, 28),
        (28, 2, None, 2),
        (28, 0, None, 1),
    ],
)
def test_cpu_limit(cpus: int | None, count: int, requested: int | None, expected: int) -> None:
    with patch.object(resources, "os") as host:
        host.cpu_count.return_value = host.process_cpu_count.return_value = cpus
        assert resources.cpu_limit(count, requested) == expected


@pytest.mark.parametrize("requested", [0, -1, True])
def test_invalid_limit(requested: int) -> None:
    with pytest.raises(ValueError, match="positive integer"):
        resources.cpu_limit(0, requested)


@pytest.mark.parametrize("commit,expected", [(0, 0), (2, 2), (10, 8)])
def test_windows_commit(commit: int, expected: int) -> None:
    def fill(pointer: object) -> int:
        status = getattr(pointer, "_obj", None)
        assert status is not None and status.size == 64
        status.available = 8 * 1024**3
        status.available_commit = commit * 1024**3
        return 1

    with (
        patch.object(resources, "sys", platform="win32"),
        patch.object(ctypes, "windll", create=True) as dll,
    ):
        dll.kernel32.GlobalMemoryStatusEx.side_effect = fill
        assert resources.available_bytes() == expected * 1024**3


def test_file_estimate(tmp_path: Path) -> None:
    path = tmp_path / "input.wav"
    assert resources.inspect_file(path) == (512 * _MIB, 0.0)
    path.touch()
    assert resources.inspect_file(path) == (512 * _MIB, 0.0)
    with patch.object(resources.sf, "SoundFile") as reader:
        source = reader.return_value.__enter__.return_value
        source.channels = 2
        source.samplerate = 48000
        source.__len__.return_value = 15 * _MIB
        assert resources.inspect_file(path) == ((128 + 15 * 2 * 24) * _MIB, 327.68)
        source.channels = 1
        assert resources.inspect_file(path) == (512 * _MIB, 327.68)


def test_admission_under_pressure() -> None:
    short = 512 * _MIB
    long = 1024 * _MIB
    available = 2048 * _MIB
    assert resources.fits(short, long, available)
    assert not resources.fits(long, long, available)
    assert not resources.fits(short, long, available - 1)
    assert resources.fits(long, 0, available - 1)
    assert not resources.fits(short, 0, 0)
