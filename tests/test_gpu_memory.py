# SPDX-License-Identifier: GPL-3.0-only
"""GPU memory budgets are testable without a CUDA runtime or NVIDIA driver."""

from unittest.mock import Mock, patch

import pytest

from soniccontour import _gpu_memory
from soniccontour._gpu_memory import pool_limit, windows_free

GIB = 1024**3
PCI_ID = "0000:0B:00.0"


@pytest.mark.parametrize(
    ("cuda_free", "driver_free", "budget"),
    [
        (GIB, None, 2 * GIB // 3),
        (6 * GIB, None, 4 * GIB),
        (6 * GIB, 9 * GIB // 2, 3 * GIB),
        (3 * GIB, 5 * GIB, 2 * GIB),
        (11 * GIB, 15 * GIB // 2, 5 * GIB),
        (24 * GIB, None, 16 * GIB),
    ],
)
def test_pool_budget(cuda_free: int, driver_free: int | None, budget: int) -> None:
    assert pool_limit(cuda_free, driver_free) == budget


@pytest.mark.parametrize("free,driver", [(GIB - 1, None), (6 * GIB, GIB - 1), (6 * GIB, 0)])
def test_reject_insufficient_free_memory(free: int, driver: int | None) -> None:
    with pytest.raises(RuntimeError, match="Less than 1 GiB"):
        pool_limit(free, driver)


def test_optional_driver_unavailable() -> None:
    with patch.object(_gpu_memory.ctypes, "CDLL", side_effect=OSError):
        assert windows_free(PCI_ID) is None


@pytest.mark.parametrize("failure", ["init", "lookup", "query", None])
def test_driver_memory_and_cleanup(failure: str | None) -> None:
    driver = Mock()
    driver.nvmlInit_v2.return_value = int(failure == "init")
    driver.nvmlDeviceGetHandleByPciBusId_v2.return_value = int(failure == "lookup")
    driver.nvmlDeviceGetMemoryInfo.return_value = int(failure == "query")
    memory = _gpu_memory._Memory()
    memory.free = 7 * GIB
    with (
        patch.object(_gpu_memory.ctypes, "CDLL", return_value=driver),
        patch.object(_gpu_memory, "_Memory", return_value=memory),
    ):
        assert windows_free(PCI_ID) == (None if failure else 7 * GIB)
    if failure == "init":
        driver.nvmlShutdown.assert_not_called()
    else:
        assert driver.nvmlDeviceGetHandleByPciBusId_v2.call_args.args[0] == PCI_ID.encode()
        driver.nvmlShutdown.assert_called_once_with()
