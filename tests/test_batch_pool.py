# SPDX-License-Identifier: GPL-3.0-only
"""Acceptance checks for isolated, reusable batch interpreters."""

import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from soniccontour import Settings, analyze_batch
from soniccontour._batch_pool import ProcessPool, WorkerError


def test_reuse_and_isolation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """One child handles errors, full analyses and cached duplicates without changing the host."""
    path = tmp_path / "Música 🎶.wav"
    sf.write(path, np.zeros(44100), 44100)
    cache = tmp_path / "résultats"
    settings = Settings.model_validate({"bpm": 132, "interval_s": 0.1})
    reference = analyze_batch([path], settings=settings, workers=1)[0]
    assert reference.track is not None
    monkeypatch.setenv("OPENBLAS_NUM_THREADS", "4")
    with (
        patch("subprocess.Popen", wraps=subprocess.Popen) as spawn,
        ProcessPool(1) as pool,
    ):
        missing = pool.submit(tmp_path / "missing.wav", settings, None).result(timeout=30)
        assert missing.track is None and missing.error
        assert pool.submit(path, settings, cache).result(timeout=30) == reference
        assert len(list(cache.glob("*.cache"))) == 1
        assert pool.submit(path, settings, cache).result(timeout=30) == reference
        assert os.environ["OPENBLAS_NUM_THREADS"] == "4"
        spawn.assert_called_once()
        assert spawn.call_args.kwargs["env"]["OPENBLAS_NUM_THREADS"] == "1"
    assert os.environ["OPENBLAS_NUM_THREADS"] == "4"


def test_failed_spawn(tmp_path: Path) -> None:
    with patch("subprocess.Popen", side_effect=OSError), ProcessPool(2) as pool:
        with pytest.raises(WorkerError):
            pool.submit(tmp_path, Settings.model_validate({}), None).result(timeout=5)


def test_frozen_host(tmp_path: Path) -> None:
    with (
        patch("sys.frozen", True, create=True),
        patch("subprocess.Popen") as spawn,
        ProcessPool(1) as pool,
    ):
        with pytest.raises(WorkerError):
            pool.submit(tmp_path, Settings.model_validate({}), None).result(timeout=5)
        spawn.assert_not_called()


@pytest.mark.parametrize("reply", [b"", b"bad json\n"])
def test_worker_failure_and_cleanup(tmp_path: Path, reply: bytes) -> None:
    with patch("subprocess.Popen") as spawn, ProcessPool(1) as pool:
        child = spawn.return_value
        child.stdout.readline.return_value = reply
        with pytest.raises(WorkerError):
            pool.submit(tmp_path, Settings.model_validate({}), None).result(timeout=5)
    child.wait.assert_called()


def test_worker_stream(tmp_path: Path) -> None:
    """A missing file must leave the pipe usable for the next request."""
    from io import BytesIO

    from soniccontour import _batch_worker
    from soniccontour._batch_pool import Request, reply

    path = tmp_path / "tone.wav"
    sf.write(path, np.zeros(44100), 44100)
    settings = Settings.model_validate({})
    tasks = [
        Request(path=p, settings=settings, cache_dir=None) for p in (tmp_path / "missing", path)
    ]
    source = BytesIO(b"".join(task.model_dump_json().encode() + b"\n" for task in tasks))
    target = BytesIO()
    with patch.object(_batch_worker, "sys") as channels:
        channels.stdin.buffer = source
        channels.stdout.buffer = target
        _batch_worker.main()
    error, result = [reply.validate_json(line) for line in target.getvalue().splitlines()]
    assert isinstance(error, str)
    assert result == analyze_batch([path], workers=1)[0].track
