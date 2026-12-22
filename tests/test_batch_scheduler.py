# SPDX-License-Identifier: GPL-3.0-only
"""Acceptance checks for adaptive scheduling without machine-specific timings."""

from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

import pytest

from soniccontour import batch

_MIB = 1024**2


def test_automatic_backend() -> None:
    assert batch._use_processes("auto", 8, 480, None)
    assert not batch._use_processes("auto", 7, 5000, None)
    assert not batch._use_processes("auto", 32, 479, None)
    assert not batch._use_processes("auto", 32, 5000, Path("cache"))
    assert not batch._use_processes("thread", 32, 5000, None)
    assert batch._use_processes("process", 2, 1, Path("cache"))
    with pytest.raises(ValueError, match="backend"):
        batch.analyze_batch([], backend="invalid")


def test_file_weights_and_recovery() -> None:
    # One large recording must not prevent three smaller ones sharing the budget.
    sizes = [1536, 512, 512, 512, 512, 512, 512]
    paths = [Path(str(i)) for i in range(len(sizes))]
    plan = batch._Plan(3, True, [n * _MIB for n in sizes])
    launched: list[int] = []
    rounds: list[int] = []

    def submit(path: Path) -> Future[batch.BatchResult]:
        launched.append(int(path.name))
        future: Future[batch.BatchResult] = Future()
        future.set_result(batch.BatchResult(path, None, "test"))
        return future

    def available() -> int:
        rounds.append(len(launched))
        # Simulate another application using RAM after the first completion.
        return (0 if len(rounds) == 2 else 2048) * _MIB

    with patch.object(batch, "_available_bytes", available):
        results = batch._dispatch(paths, plan, submit)
    assert rounds == [0, 1, 2, 5]
    assert launched == list(range(len(paths)))
    assert [r.path for r in results] == paths


def test_broken_worker_retries_only_unfinished_files(tmp_path: Path) -> None:
    paths = [tmp_path / str(i) for i in range(5)]
    expected = batch.analyze_batch(paths, workers=1)
    first: Future[batch.BatchResult] = Future()
    first.set_result(expected[0])
    failed: Future[batch.BatchResult] = Future()
    failed.set_exception(batch.WorkerError("worker unavailable"))
    with (
        patch.object(batch, "_plan", return_value=batch._Plan(2, True, [512 * _MIB] * 5)),
        patch.object(batch, "_available_bytes", return_value=8 * 1024**3),
        patch.object(batch, "ProcessPool") as pool,
        patch.object(batch, "analyze_file", wraps=batch.analyze_file) as analyze,
    ):
        pool.return_value.__enter__.return_value.submit.side_effect = [first, failed]
        assert batch.analyze_batch(paths) == expected
        assert [c.args[0] for c in analyze.call_args_list] == paths[1:]


def test_auto_processes_are_used(tmp_path: Path) -> None:
    """Exercise the automatic path on generated inputs even on a single-core runner."""
    paths = [tmp_path / f"missing-{i}.wav" for i in range(8)]
    with (
        patch.object(batch, "cpu_limit", return_value=2),
        patch.object(batch, "_available_bytes", return_value=4 * 1024**3),
        patch.object(batch, "inspect_file", return_value=(512 * _MIB, 60.0)),
        patch.object(batch, "analyze_file", side_effect=AssertionError("unexpected fallback")),
    ):
        results = batch.analyze_batch(paths)
    assert [r.path for r in results] == paths
    assert all(r.error for r in results)
