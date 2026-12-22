# SPDX-License-Identifier: GPL-3.0-only
"""Exercise the library benchmark with short synthetic recordings."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from examples import benchmark
from examples.batch_benchmark import main, measure, process_file, verify


@pytest.mark.parametrize("platform,unit", [("darwin", 1024**2), ("linux", 1024)])
def test_peak_memory_units(platform: str, unit: int) -> None:
    resource = SimpleNamespace(
        RUSAGE_SELF=0, getrusage=lambda _: SimpleNamespace(ru_maxrss=32 * unit)
    )
    with (
        patch.object(benchmark, "sys", platform=platform),
        patch.dict(sys.modules, resource=resource),
    ):
        assert benchmark.peak_mib() == 32


def test_listening_benchmark(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "tone.wav"
    sf.write(path, np.zeros(44100), 44100)
    benchmark.measure(path, tmp_path, 0, 1)
    assert json.loads(capsys.readouterr().out)["listening_reanalysis_ms"] >= 0


def test_worker_results(tmp_path: Path) -> None:
    paths = [tmp_path / "one.mp3", tmp_path / "two.mp3"]
    for path in paths:
        sf.write(path, np.zeros(44100), 44100)
    first = measure(paths, 1)
    second = measure(paths, 2)
    assert first["digest"] == second["digest"]
    results = [process_file(path)[0] for path in paths]
    assert verify(paths, results)[1] == first["digest"]
    with pytest.raises(RuntimeError, match="order"):
        verify(paths, results[::-1])
    assert measure(paths, None)["digest"] == first["digest"]
    assert first["limit"] == 1
    assert second["tracks"] == 2
    assert second["audio_s"] == pytest.approx(2, abs=0.1)
    with pytest.raises(RuntimeError, match="Batch failed"):
        measure([tmp_path / "missing.mp3"], 1)


def test_trials(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "private.mp3"
    path.touch()
    args = ["benchmark", str(tmp_path), "--count", "1", "--workers", "1", "2", "--repeat", "2"]
    trials = [json.dumps({"seconds": t, "digest": "same"}) for t in (3, 1, 3, 5)]
    with (
        patch.object(sys, "argv", args),
        patch("subprocess.check_output", side_effect=trials) as run,
    ):
        main()
    assert [call.args[0][-1] for call in run.call_args_list] == ["1", "2", "2", "1"]
    assert all(json.loads(call.kwargs["input"]) == [str(path)] for call in run.call_args_list)
    output = capsys.readouterr().out
    assert path.name not in output and "digest" not in output
    assert json.loads(output.splitlines()[-1]) == {"workers": 2, "median_s": 2, "speedup": 2}
    trials[1] = json.dumps({"seconds": 1, "digest": "changed"})
    with patch.object(sys, "argv", args), patch("subprocess.check_output", side_effect=trials):
        with pytest.raises(RuntimeError, match="JSON changed"):
            main()
