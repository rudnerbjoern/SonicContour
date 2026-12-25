# SPDX-License-Identifier: GPL-3.0-only
"""Reference checks and isolation for optional CPU tempo comparisons."""

import json
import math
import os
import platform
import subprocess
from contextlib import nullcontext
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
from numpy.typing import NDArray
from scipy.signal import resample_poly

from benchmarks.tempo import runner
from benchmarks.tempo.__main__ import main
from benchmarks.tempo.baseline import METHODS, External, Prediction
from benchmarks.tempo.ellis import candidates, ellis, envelope
from benchmarks.tempo.external import Measurement, WorkerError, prediction, tick_grid
from benchmarks.tempo.report import Aggregates, Results
from benchmarks.tempo.synthetic import RATE, fixtures, render
from soniccontour import PCMSource


def direct(onsets: NDArray[np.float64]) -> tuple[float, float] | None:
    # Independent time-domain dot products and scalar evaluation of Ellis 5–8.
    strength = [0.0]
    for lag in range(1, min(1001, len(onsets))):
        weight = math.exp(-0.5 * (math.log2(lag / 125) / 0.9) ** 2)
        strength.append(weight * float(onsets[lag:] @ onsets[:-lag]))
    best = 0.0
    pair = None
    for factor in (2, 3):
        for i in range(1, len(strength)):
            j = factor * i
            if j + 1 >= len(strength):
                break
            if factor == 2:
                added = (strength[j - 1] + 2 * strength[j] + strength[j + 1]) / 4
            else:
                added = 0.33 * sum(strength[j - 1 : j + 2])
            if strength[i] + added > best:
                best = strength[i] + added
                a, b = sorted((i, j), key=strength.__getitem__, reverse=True)
                pair = 15000 / a, 15000 / b
    return pair


def test_ellis_equations() -> None:
    for ref, recipe in fixtures(True):
        source = PCMSource(render(ref, recipe), RATE)
        expected = direct(envelope(source))
        pred = ellis(source)
        if recipe.style == "silence":
            assert expected is None and pred.status == "unknown"
        else:
            assert expected and (pred.catalog, *pred.alternatives) == expected
        assert not pred.local and not pred.ticks
    assert candidates(np.zeros(2)) is None
    isolated = np.zeros(2000)
    isolated[125] = 1
    assert candidates(isolated) is None
    isolated[1500] = 1
    assert candidates(isolated) is None  # beyond the four-second support
    isolated[250] = 1e-16
    expected = direct(isolated)
    assert expected is not None and candidates(isolated) == expected
    for gap in (3, 721, 1000):
        tied = np.zeros(2000)
        tied[[125, 125 + gap]] = 1.0
        assert candidates(tied) == direct(tied)
    for period in (50, 80, 125, 200):
        train = np.zeros(2000)
        train[::period] = 1.0
        assert candidates(train) == direct(train)


def test_tick_support_and_scores() -> None:
    ticks = (0.5, 1.0, 1.5, 2.5, 3.0, 4.5)
    assert tick_grid(ticks, 4.0) == (None, 120, 120, 120, 120, 80, None, None)
    assert tick_grid((), 1.0) == (None, None)
    assert tick_grid((0.0, 0.5), 1.0) == (120, None)
    with pytest.raises(ValueError):
        tick_grid((0.0, 0.5, 0.5), 1.0)
    measured = Measurement(bpm=120, compute_s=1.0, ticks=ticks, confidence=4.2)
    result = prediction("multifeature", measured, 4.0)
    assert result.confidence == 4.2 and result.quality is None and result.ticks == ticks
    assert result.tick_local and not result.local
    with pytest.raises(ValueError):
        prediction("degara", measured, 4.0)
    with pytest.raises(ValueError):
        prediction("percival", measured, 4.0)
    assert prediction("percival", Measurement(bpm=0, compute_s=0.0), 2.0).status == "unknown"
    with pytest.raises(ValueError):
        Measurement(bpm=float("nan"), compute_s=0.0)


def test_all_shared_inputs_and_isolated_errors(tmp_path: Path) -> None:
    def fake(
        source: PCMSource, method: External, process: object
    ) -> tuple[Prediction, float, float]:
        assert process and source.title is None
        if method == "percival":
            raise RuntimeError("PRIVATE")
        return (
            prediction(method, Measurement(bpm=120, compute_s=0.1, ticks=(0.0, 0.5, 1.0)), 2.0),
            0.01,
            0.1,
        )

    with (
        patch.object(runner, "OUTPUT", tmp_path),
        patch.object(runner, "worker", return_value=nullcontext(object())),
        patch.object(runner, "external", side_effect=fake),
        patch.object(runner, "render", wraps=render) as gen,
    ):
        folder = runner.run("smoke", estimator="all")
    assert gen.call_count == 8
    digests = set()
    for method in METHODS:
        root = folder / method
        results = Results.model_validate_json((root / "items.json").read_bytes())
        digests.add(
            tuple((r.reference.item, r.input_sha256, r.annotation_sha256) for r in results.rows)
        )
        summary = Aggregates.model_validate_json((root / "aggregates.json").read_bytes()).full
        assert summary.count == 8 and summary.steady.within_05.total == 2
        if method == "percival":
            assert summary.failures == 8 and summary.steady.within_05.hits == 0
        else:
            assert summary.failures == 0
        if method != "soniccontour":
            assert not summary.steps and not summary.ramps and summary.average.coverage.total == 0
            assert not any(r.transitions for r in results.rows)
            assert bool(summary.stable.coverage.total) == results.capabilities.tick_derived
        assert "PRIVATE" not in (root / "items.json").read_text(encoding="utf-8")
    assert len(digests) == 1
    with patch.object(runner, "worker", side_effect=WorkerError), pytest.raises(SystemExit) as exc:
        main(["--suite", "smoke", "--estimator", "all"])
    assert exc.value.code == 2


# Invoke unconfigured reference algorithms directly, bypassing our process,
# serialization, parameter choices, resampler wrapper and prediction adapter.
REFERENCE = """
import json,sys
import numpy as np
import essentia.standard as es
for line in sys.stdin.buffer:
    x=np.frombuffer(sys.stdin.buffer.read(int(line)),np.float32)
    print(json.dumps(es.PercivalBpmEstimator()(x)),flush=True)
    for name in ('multifeature','degara'):
        bpm,ticks,confidence,_,_=es.RhythmExtractor2013(method=name)(x)
        print(json.dumps([bpm,ticks.tolist(),confidence]),flush=True)
"""


@pytest.mark.skipif(
    "TEMPO_REFERENCE_PYTHON" not in os.environ, reason="Optional Essentia reference"
)
def test_essentia_direct(tmp_path: Path) -> None:
    python = os.environ["TEMPO_REFERENCE_PYTHON"]
    with patch.object(runner, "OUTPUT", tmp_path):
        folder = runner.run("smoke", estimator="all", python=python)
    outputs = {
        m: Results.model_validate_json((folder / m / "items.json").read_bytes()).rows
        for m in METHODS
    }
    cmd = [python, "-I", "-c", REFERENCE]
    if platform.system() == "Windows":
        cmd = ["wsl.exe", "--exec", *cmd]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as proc:
        assert proc.stdin and proc.stdout
        for i, (ref, recipe) in enumerate(fixtures(True)):
            audio = resample_poly(render(ref, recipe)[:, 0], 147, 40).astype(np.float32).tobytes()
            proc.stdin.write(f"{len(audio)}\n".encode() + audio)
            proc.stdin.flush()
            percival = outputs["percival"][i].prediction
            assert not percival.failure and percival.catalog == (
                json.loads(proc.stdout.readline()) or None
            )
            for m in ("multifeature", "degara"):
                bpm, ticks, score = json.loads(proc.stdout.readline())
                result = outputs[m][i].prediction
                assert (
                    not result.failure
                    and result.catalog == (bpm or None)
                    and result.ticks == tuple(ticks)
                )
                assert result.confidence == (score if m == "multifeature" else None)
