# SPDX-License-Identifier: GPL-3.0-only
"""Lifecycle checks for music library imports split into multiple batches."""

import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

import numpy as np
import pytest
import soundfile as sf

from soniccontour import analyze_batch, shutdown, warmup
from soniccontour._device import accelerator


@pytest.fixture
def gpu() -> Iterator[Mock]:
    shutdown()
    factory = Mock()
    factory.return_value.return_value = -12.0
    with (
        patch.dict(sys.modules, {"soniccontour._cuda": SimpleNamespace(Cuda=factory)}),
        patch("soniccontour._device.find_spec", return_value=True),
    ):
        try:
            yield factory
        finally:
            shutdown()


def test_small_chunks_reuse_one_worker(gpu: Mock, tmp_path: Path) -> None:
    song = tmp_path / "synthetic.wav"
    sf.write(song, np.zeros(44100), 44100)
    assert analyze_batch([song])[0].track
    gpu.assert_not_called()
    assert warmup(background=True, idle_timeout_s=None).result(timeout=5)
    assert warmup(idle_timeout_s=None)
    for _ in range(3):
        result = analyze_batch([song], workers=1)[0]
        assert result.track and result.track.file.integrated_lufs == -12.0
    assert analyze_batch([song], device="cpu")[0].track
    assert analyze_batch([song], cache_dir=tmp_path / "cache")[0].track
    gpu.assert_called_once()
    assert gpu.return_value.call_count == 3
    assert all(c.kwargs["loudness_only"] for c in gpu.return_value.call_args_list)
    assert warmup("cuda")
    assert warmup()
    assert gpu.return_value.warmup.call_args_list == [
        call(loudness_only=True),
        call(loudness_only=False),
    ]
    shutdown()
    shutdown()
    gpu.return_value.close.assert_called_once()
    assert warmup("cuda")
    assert gpu.call_count == 2


def test_background_and_shutdown(gpu: Mock) -> None:
    started = threading.Event()
    proceed = threading.Event()

    def prime(*, loudness_only: bool) -> None:
        started.set()
        assert proceed.wait(5)

    gpu.return_value.warmup.side_effect = prime
    ready = warmup(background=True)
    assert started.wait(5) and not ready.done()
    with ThreadPoolExecutor(1) as callers:
        done = callers.submit(shutdown)
        try:
            assert not done.done()
            gpu.return_value.close.assert_not_called()
        finally:
            proceed.set()
        assert ready.result(timeout=5)
        done.result(timeout=5)
    gpu.return_value.close.assert_called_once()


def test_active_analysis_holds_worker(gpu: Mock) -> None:
    closed = threading.Event()
    gpu.return_value.close.side_effect = closed.set
    with ThreadPoolExecutor(1) as callers:
        with accelerator("cuda", automatic=False) as compute:
            assert compute
            done = callers.submit(shutdown)
            assert not closed.wait(0.05)
        done.result(timeout=5)
    assert closed.is_set()


def test_idle_timeout_and_restart(gpu: Mock) -> None:
    closed = threading.Event()
    gpu.return_value.close.side_effect = closed.set
    assert warmup(idle_timeout_s=0.05)
    assert closed.wait(5)
    assert warmup(idle_timeout_s=None)
    assert gpu.call_count == 2


def test_optional_device_and_errors(gpu: Mock) -> None:
    assert not warmup("cpu")
    with patch("soniccontour._device.find_spec", return_value=None):
        assert not warmup(background=True).result()
    gpu.assert_not_called()
    gpu.side_effect = RuntimeError("no driver")
    assert not warmup()
    with pytest.raises(ValueError, match="CUDA unavailable"):
        warmup("cuda", background=True).result(timeout=5)


def test_failed_warmup_releases_partial_resources(gpu: Mock) -> None:
    gpu.return_value.warmup.side_effect = MemoryError("insufficient memory")
    assert not warmup(idle_timeout_s=None)
    gpu.return_value.close.assert_called_once()
    gpu.return_value.warmup.side_effect = None
    assert warmup()
    assert gpu.call_count == 2


@pytest.mark.parametrize("seconds", [0, -1, float("nan"), float("inf"), True])
def test_invalid_timeout(seconds: float) -> None:
    with pytest.raises(ValueError, match="idle_timeout_s"):
        warmup(idle_timeout_s=seconds)
