# SPDX-License-Identifier: GPL-3.0-only
"""Exercise generated PCM, the public adapter and isolated local reports."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from benchmarks.tempo import __main__ as cli
from benchmarks.tempo import runner
from benchmarks.tempo.annotations import Manifest, Span
from benchmarks.tempo.baseline import estimate
from benchmarks.tempo.report import Aggregates, Results
from benchmarks.tempo.runner import Runtime
from benchmarks.tempo.synthetic import RATE, crossings, fixtures, render
from soniccontour import PCMSource, analyze_pcm


def test_independent_analytic_phase() -> None:
    # First 10 seconds at 90 BPM contribute 15 cycles. Acceleration is 3 BPM/s.
    spans = (
        Span(kind="stable", start_s=0, end_s=10, bpm=90),
        Span(kind="ramp", start_s=10, end_s=30, bpm=90, end_bpm=150),
        Span(kind="step", start_s=30, end_s=35, bpm=120),
    )
    times = crossings(spans)
    assert len(times) == 65 and times[15] == 10 and times[55] == 30 and times[-1] == 34.5
    for i, t in enumerate(times[15:55]):
        assert 1.5 * (t - 10) + 0.025 * (t - 10) ** 2 == pytest.approx(i)
    for ref, recipe in fixtures(False):
        if ref.genre == "ramp" and ref.spans[1].points:
            pcm = render(ref, recipe)
            for i, t in enumerate(ref.beats):
                phase = 0.0
                for span in ref.spans:
                    for left, right in zip(span.knots()[:-1], span.knots()[1:], strict=True):
                        if t > left.time:
                            length = min(t, right.time) - left.time
                            slope = (right.bpm - left.bpm) / (right.time - left.time)
                            phase += (left.bpm * length + 0.5 * slope * length**2) / 60
                assert phase == pytest.approx(i, abs=1e-9)
                assert pcm[round(t * RATE), 0] > 0.9


def test_all_generated_attacks_and_controls() -> None:
    cases = fixtures(False)
    manifest = Manifest(version=1, items=tuple(r for r, _ in cases))
    assert len(cases) >= 100 and all(case in cases for case in fixtures(True))
    assert Manifest.model_validate_json(manifest.model_dump_json()) == manifest
    digests: set[bytes] = set()
    for ref, recipe in cases:
        pcm = render(ref, recipe)
        assert pcm.dtype == np.float32 and pcm.shape == (round(ref.duration_s * RATE), 1)
        digests.add(hashlib.sha256(pcm.tobytes()).digest())
        style = recipe.style
        if style == "noise":
            assert 0.035 < float(np.std(pcm)) < 0.045
            continue
        if style == "silence":
            assert not pcm.any()
            continue
        beats = ref.beats
        if style in ("syncopated", "subdivision"):
            assert ref.spans[0].bpm
            beats = tuple(np.arange(0, ref.duration_s, 30 / ref.spans[0].bpm))
        scheduled = [
            round(t * RATE)
            for i, t in enumerate(beats)
            if not (style == "pause" and 17 <= t < 23 or style == "missing" and i % 7 == 3)
        ]
        # Every non-silent block has a discrete attack after exact digital silence.
        active = pcm[:, 0] != 0
        starts = np.flatnonzero(active & ~np.r_[False, active[:-1]])
        np.testing.assert_array_equal(starts, scheduled)
        assert np.all(pcm[starts, 0] > 0.15)
    assert len(digests) == len(cases)


def test_native_adapter_parity() -> None:
    for ref, recipe in fixtures(True):
        source = PCMSource(render(ref, recipe), RATE)
        direct = analyze_pcm(source, device="cpu")
        pred = estimate(source)
        assert pred.catalog == direct.summary().bpm
        assert pred.main == direct.bpm.main and pred.average == direct.bpm.average
        assert pred.alternatives == direct.bpm.alternatives and pred.quality == direct.bpm.quality
        assert [x.model_dump() for x in pred.changes] == [
            x.model_dump() for x in direct.bpm.changes
        ]
        assert [x.model_dump() for x in pred.ramps] == [
            x.model_dump(exclude={"kind"}) for x in direct.bpm.ramps
        ]
        assert pred.local == tuple(direct.bpm.at(i / 2) for i in range(round(2 * ref.duration_s)))
        if recipe.style == "silence":
            assert pred.status == "unknown" and not any(pred.local)


def test_repeat_cpu_cli(tmp_path: Path) -> None:
    with patch.object(runner, "OUTPUT", tmp_path):
        for _ in range(2):
            cli.main(["--suite", "smoke", "--device", "cpu"])
    a, b = sorted(tmp_path.iterdir())
    for name in ("items.json", "aggregates.json", "report.md"):
        assert (a / name).read_bytes() == (b / name).read_bytes()
    results = Results.model_validate_json((a / "items.json").read_bytes())
    summary = Aggregates.model_validate_json((a / "aggregates.json").read_bytes())
    runtime = Runtime.model_validate_json((a / "runtime.json").read_bytes())
    assert summary.full.count == len(results.rows) == len(runtime.timings) == len(fixtures(True))
    assert (
        summary.full.failures == 0
        and results.device == "cpu"
        and not results.capabilities.beat_times
    )
    assert all(r.input_sha256 for r in results.rows)
    assert results.settings["tempo_seconds"] is None and results.settings["bpm"] is None


def test_annotated_cli_preserves_failures_and_privacy(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    secret = "PRIVATE_TITLE"
    path = tmp_path / f"{secret}.wav"
    ref, recipe = fixtures(True)[0]
    sf.write(path, render(ref, recipe), RATE)
    bad = tmp_path / f"{secret}.broken"
    bad.write_bytes(b"bad")
    short = tmp_path / "short.wav"
    sf.write(short, np.zeros(500), RATE)
    manifest = tmp_path / "manifest.json"
    files = tmp_path / "files.json"
    rows = [
        ref.model_copy(update={"item": f"t{i}", "source": "excerpt", "split": "pilot"})
        for i in range(5)
    ]
    manifest.write_text(Manifest(version=1, items=tuple(rows)).model_dump_json())
    files.write_text(
        json.dumps({"t1": bad.name, "t2": short.name, "t3": str(path), "t4": path.name})
    )
    args = ["--suite", "annotated", "--files", str(files), "--manifest", str(manifest)]
    with (
        patch.object(runner, "OUTPUT", tmp_path / "runs"),
        patch.object(
            runner,
            "estimate",
            side_effect=[RuntimeError(str(path)), estimate(PCMSource(render(ref, recipe), RATE))],
        ) as call,
    ):
        cli.main(args)
    assert call.call_count == 2
    for invocation in call.call_args_list:
        (source,) = invocation.args
        assert source.name == "pcm" and source.title is None and not invocation.kwargs
    (folder,) = (tmp_path / "runs").iterdir()
    outcomes = Results.model_validate_json((folder / "items.json").read_bytes())
    assert [r.prediction.failure for r in outcomes.rows] == [
        "missing-input",
        "decode",
        "duration",
        "analysis",
        None,
    ]
    summary = Aggregates.model_validate_json((folder / "aggregates.json").read_bytes())
    assert summary.full.steady.coverage.fraction == 0.2
    assert summary.full.steady.within_05.fraction == 0.2
    for artifact in folder.iterdir():
        content = artifact.read_text(encoding="utf-8")
        assert secret not in content and str(tmp_path) not in content
    manifest.write_text(secret)
    for invalid in (
        args,
        ["--suite", "smoke", "--files", str(path)],
        ["--device", "auto", "--suite", "smoke"],
        ["--suite", "annotated"],
    ):
        with pytest.raises(SystemExit) as exc:
            cli.main(invalid)
        assert exc.value.code == 2
    captured = capsys.readouterr()
    assert secret not in captured.err + captured.out
