# SPDX-License-Identifier: GPL-3.0-only
"""Device selection and numerical equivalence on generated recordings."""

import os
import sys
from collections.abc import Iterator
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf
from scipy import signal

from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import (
    PCMSource,
    Settings,
    _device_pipe,
    analyze,
    analyze_batch,
    analyze_pcm,
    audio,
    prepare,
    shutdown,
    warmup,
)
from soniccontour._device import Output, accelerator
from soniccontour.analyzer import analyze_file
from soniccontour.cli import main
from soniccontour.tempo import _correlations


@pytest.fixture(autouse=True)
def isolated_worker() -> Iterator[None]:
    shutdown()
    yield
    shutdown()


@pytest.fixture
def recording(tmp_path: Path) -> Path:
    path = tmp_path / "demo.wav"
    sf.write(path, bass_break(), SAMPLE_RATE)
    return path


def test_optional_imports(recording: Path) -> None:
    with (
        patch.dict(sys.modules, {"soniccontour._cuda": None}),
        patch("soniccontour._device.find_spec", return_value=True),
    ):
        assert analyze(recording, device="cpu") == analyze(recording)
        with accelerator("auto") as compute:
            assert compute is None
        with pytest.raises(ValueError, match="CUDA unavailable"):
            analyze(recording, device="cuda")
    with pytest.raises(ValueError, match="device"):
        analyze_batch([], device="invalid")


class _Reference:
    """Supply CPU reference arrays over the same interface as the device."""

    def warmup(self) -> None:
        pass

    def close(self) -> None:
        pass

    def __call__(
        self,
        data: audio.AudioArray | audio.FeatureArray,
        rate: int,
        rms: float,
    ) -> Output:
        if not rate:
            return np.stack(
                [signal.correlate(row, row, method="fft")[len(row) - 1 :] for row in data]
            )
        loudness = audio.pyln.Meter(rate).integrated_loudness(data)
        y = audio.downmix(np.asarray(data, dtype=np.float32), rate, rms)
        return (
            float(loudness),
            np.vstack(list(audio.spectra(y, 512, 120, 512))),
            np.vstack(list(audio.spectra(y, 4916, 2400, 8192))),
        )


def test_device_protocol(recording: Path, tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    expected = analyze(recording, device="cpu", cache_dir=cache)
    with patch.dict(sys.modules, {"soniccontour._cuda": SimpleNamespace(Cuda=_Reference)}):
        prepared = prepare(recording, device="cuda")
        assert prepared.analyze().to_json() == expected.to_json()
        assert analyze(recording, device="cuda", cache_dir=cache) == expected
        assert len(list(cache.glob("*.cache"))) == 2
        paths = [recording, tmp_path / "missing", recording]
        with (
            patch("soniccontour.batch.cpu_limit", return_value=2),
            patch("soniccontour.batch._available_bytes", return_value=4 * 1024**3),
            patch("soniccontour.batch.analyze_file", side_effect=AssertionError),
        ):
            results = analyze_batch(paths, device="cuda", backend="process")
        assert [r.track for r in results] == [expected, None, expected]
        assert results[1].error
        with (
            patch("soniccontour._device.find_spec", return_value=True),
            accelerator("auto") as run,
        ):
            assert (
                analyze_file(
                    recording, Settings.model_validate({}), None, parallel=False, compute=run
                )
                == expected
            )


def test_device_failure(recording: Path) -> None:
    with (
        patch.dict(sys.modules, {"soniccontour._cuda": SimpleNamespace(Cuda=_Reference)}),
        patch.object(_Reference, "__call__", side_effect=MemoryError("full")),
    ):
        with pytest.raises(ValueError, match="CUDA computation failed"):
            prepare(recording, device="cuda")
        with accelerator("cuda") as run:
            assert analyze_file(
                recording,
                Settings.model_validate({}),
                None,
                parallel=False,
                compute=run,
                fallback=True,
            ) == analyze(recording, device="cpu")
        results = analyze_batch([recording] * 2, workers=2, backend="process", device="cuda")
        assert all(r.error and "CUDA computation failed" in r.error for r in results)


def test_auto_retries_gpu_errors_on_cpu(
    recording: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    expected = analyze(recording, device="cpu")
    source = PCMSource(bass_break().astype(np.float32)[:, None], SAMPLE_RATE)
    pcm = analyze_pcm(source, device="cpu")
    cache = tmp_path / "cache"
    with (
        patch.dict(sys.modules, {"soniccontour._cuda": SimpleNamespace(Cuda=_Reference)}),
        patch("soniccontour._device.find_spec", return_value=True),
        patch.object(_Reference, "__call__", side_effect=MemoryError("full")) as compute,
    ):
        assert prepare(recording).analyze() == expected
        assert analyze(recording, cache_dir=cache) == expected
        assert analyze_pcm(source) == pcm
        assert analyze_batch([recording], workers=1)[0].track == expected
        monkeypatch.setattr(sys, "argv", ["soniccontour", str(recording)])
        main()
        assert "schema_version" in capsys.readouterr().out
        assert compute.call_count == 5
        with pytest.raises(ValueError, match="CUDA computation failed"):
            analyze(recording, device="cuda", cache_dir=cache)
        assert analyze(recording, device="cpu", cache_dir=cache) == expected
        assert len(list(cache.glob("*.cache"))) == 1


def test_local_correlations() -> None:
    windows = [np.arange(size, dtype=np.float64) for size in (3, 6, 6, 4)]
    results = _correlations(windows, 6, _Reference())
    assert results[0] is results[-1] is None
    assert results[1] is not None
    centered = windows[1] - windows[1].mean()
    np.testing.assert_allclose(results[1], np.correlate(centered, centered, "full")[5:])


@pytest.mark.parametrize("failure", [OSError, MemoryError])
def test_mapping_failure(recording: Path, failure: type[Exception]) -> None:
    expected = analyze(recording, device="cpu")
    options = Settings.model_validate({})
    with (
        patch.object(_device_pipe, "sys", platform="win32") as pipes,
        patch.object(_device_pipe.mmap, "mmap", side_effect=failure),
    ):
        with pytest.raises(ValueError, match="shared memory for CUDA"):
            analyze_file(recording, options, None, parallel=False, compute=_device_pipe.request)
        assert (
            analyze_file(
                recording,
                options,
                None,
                parallel=False,
                compute=_device_pipe.request,
                fallback=True,
            )
            == expected
        )
        pipes.stdout.buffer.write.assert_not_called()


def test_portable_pipe() -> None:
    """Serve a batch of correlations with no Windows shared mapping."""
    values = np.arange(12, dtype=np.float64).reshape(2, 6)
    payload = BytesIO()
    response = BytesIO()
    header = b'{"rows":2,"columns":6,"rate":0,"rms":0,"mapping":null}'
    _device_pipe.respond(header, BytesIO(values.tobytes()), response, _Reference())
    response.seek(0)
    with patch.object(_device_pipe, "sys", platform="linux") as pipes:
        pipes.stdin.buffer = response
        pipes.stdout.buffer = payload
        actual = _device_pipe.request(values, 0, 0)
    assert isinstance(actual, np.ndarray)
    np.testing.assert_allclose(actual, _Reference()(values, 0, 0))
    assert payload.getvalue().split(b"\n", 1)[1] == values.tobytes()


def test_cli_device(
    recording: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(sys, "argv", ["soniccontour", str(recording), "--device", "cpu"])
    main()
    assert "schema_version" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["soniccontour", "--schema", "--device", "auto"])
    with pytest.raises(SystemExit, match="2"):
        main()


@pytest.mark.skipif(
    os.environ.get("SONICCONTOUR_TEST_CUDA") != "1",
    reason="Requires NVIDIA CUDA and the cuda extra",
)
def test_real_cuda(recording: Path, tmp_path: Path) -> None:
    assert warmup(background=True, idle_timeout_s=None).result(timeout=180)
    assert warmup("cuda", idle_timeout_s=None)
    samples = bass_break()
    inverted = tmp_path / "inverted.wav"
    sf.write(inverted, np.column_stack([samples, -samples]), SAMPLE_RATE)
    silence = tmp_path / "silent.wav"
    sf.write(silence, np.zeros(44100), 44100)
    short = tmp_path / "short.wav"
    sf.write(short, samples[:1000], SAMPLE_RATE)
    paths = [recording, inverted, silence, short]
    cpu = analyze_batch(paths, device="cpu", workers=1)
    assert analyze(recording) == analyze(recording, device="cuda")
    for backend in ("thread", "process"):
        actual = analyze_batch(paths, device="cuda", workers=2, backend=backend)
        assert analyze_batch(paths, workers=2, backend=backend) == actual
        for ref, result in zip(cpu, actual, strict=True):
            assert ref.track and result.track
            a, b = ref.track, result.track
            assert a.file.integrated_lufs == b.file.integrated_lufs
            assert a.bpm == b.bpm
            assert a.key == b.key
            assert [(e.kind, e.start_s, e.end_s) for e in a.energy.changes] == [
                (e.kind, e.start_s, e.end_s) for e in b.energy.changes
            ]
            assert len(a.energy.flow) == len(b.energy.flow)
            for x, y in zip(a.energy.flow, b.energy.flow, strict=True):
                assert x.level == pytest.approx(y.level, abs=0.002)
                assert x.activity == pytest.approx(y.activity, abs=0.02)
                assert x.relative == pytest.approx(y.relative, abs=0.03)
