# SPDX-License-Identifier: GPL-3.0-only
"""Compare complete analyses of generated, identically decoded audio."""

import os
from dataclasses import replace
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

import numpy as np
import pytest
import soundfile as sf

from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import (
    PCMSource,
    Settings,
    analyze,
    analyze_pcm,
    analyze_pcm_batch,
    batch,
    prepare_pcm,
    shutdown,
    warmup,
)
from soniccontour._batch_pool import ProcessPool, Request, WorkerError
from soniccontour._device import DeviceError
from soniccontour._pcm_memory import attach, publish
from soniccontour.audio import AudioArray


def tone(rate: int = 44100) -> AudioArray:
    t = np.arange(rate * 2) / rate
    return (0.25 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)[:, None]


def decoded(path: Path) -> PCMSource:
    data, rate = sf.read(path, dtype="float32", always_2d=True)
    return PCMSource(
        data,
        rate,
        name=path.name,
        format="WAV",
        codec="FLOAT",
        bit_depth=32,
        bitrate_kbps=rate * 32 * data.shape[1] / 1000,
    )


@pytest.mark.parametrize("rate,stereo", [(SAMPLE_RATE, False), (44100, True), (48000, False)])
def test_complete_analysis(tmp_path: Path, rate: int, stereo: bool) -> None:
    path = tmp_path / "source.wav"
    samples = bass_break() if rate == SAMPLE_RATE else tone(rate)
    if stereo:
        samples = np.column_stack((samples, -samples))
    sf.write(path, samples, rate, subtype="FLOAT")
    source = decoded(path)
    original = source.samples.copy()
    expected = analyze(path)
    options = Settings(interval_s=0.25, bpm=110)
    changed = analyze(path, **options.model_dump())
    with patch.object(Path, "open", side_effect=AssertionError("unexpected file access")):
        assert analyze_pcm(source).to_json() == expected.to_json()
        snapshot = prepare_pcm(source)
    np.testing.assert_array_equal(source.samples, original)
    assert source.samples.flags.writeable
    source.samples.fill(0)
    assert snapshot.analyze().to_json() == expected.to_json()
    assert snapshot.analyze(options).to_json() == changed.to_json()


def test_external_and_strided() -> None:
    samples = tone()[::-2]
    samples.flags.writeable = False
    source = PCMSource(samples, 22050, name="song.m4a", codec="AAC", title="Test", artist="Artist")
    track = analyze_pcm(source)
    assert track.file.format is None and track.file.codec == "AAC"
    assert track.file.title == "Test" and track.file.artist == "Artist"
    assert track == analyze_pcm(replace(source, samples=samples.copy()))
    assert not samples.flags.writeable
    short = analyze_pcm(PCMSource(np.full((100, 1), 1.25, np.float32), 48000))
    assert short.file.integrated_lufs is None and short.file.peak_dbfs > 0


def test_validation() -> None:
    good = PCMSource(tone(), 44100)
    invalid = [
        replace(good, samples=data)
        for data in (
            np.empty((0, 1), np.float32),
            np.zeros(2, np.float32),
            np.zeros((2, 3), np.float32),
            np.zeros((2, 1)),
            np.ma.array(tone(), mask=True),
            *(np.full((2, 1), v, np.float32) for v in (np.nan, np.inf, -np.inf, 1e18)),
        )
    ]
    invalid.extend(replace(good, sample_rate_hz=rate) for rate in (0, -1, True, 44100.5, 99999999))
    invalid.extend(
        [replace(good, name=""), replace(good, bit_depth=-1), replace(good, bitrate_kbps=np.nan)]
    )
    for item in invalid:
        with pytest.raises(ValueError):
            analyze_pcm(item)
    with patch.object(batch, "analyze_file", side_effect=AssertionError):
        rows = analyze_pcm_batch([good, Path("wrong"), *invalid, good], workers=1)
    assert rows[0].track and rows[-1] == rows[0]
    assert all(r.error and r.track is None for r in rows[1:-1])
    assert rows.integrity_summary.total_inputs == len(rows)
    assert rows.integrity_summary.failed_inputs == len(rows) - 2
    assert rows.integrity_summary.warned_inputs == rows.integrity_summary.total_issues == 0


@pytest.mark.parametrize("backend", ["thread", "process"])
def test_order_and_ownership(backend: batch.BatchBackend) -> None:
    data = tone()
    block = SharedMemory(create=True, size=data.nbytes + 16)
    try:
        view = np.ndarray(data.shape, dtype=np.float32, buffer=block.buf, offset=16)
        view[:] = data
        caller = PCMSource(view, 44100, name="caller", shared_memory=block)
        copied = PCMSource(data[::-1], 44100, name="copy")
        invalid = replace(copied, samples=np.full((2, 1), np.nan, np.float32))
        inputs = [caller, invalid, copied, caller]
        expected = analyze_pcm_batch(inputs, workers=1)
        with pytest.raises(ValueError, match="inside"):
            analyze_pcm(replace(caller, samples=data))
        with publish(caller) as ref:
            assert ref.block == block.name and ref.offset == 16
        with (
            patch.object(batch, "cpu_limit", return_value=2),
            patch.object(batch, "_available_bytes", return_value=4 * 1024**3),
            patch.object(batch, "pcm_snapshot", side_effect=AssertionError)
            if backend == "process"
            else patch.object(batch, "ProcessPool", side_effect=AssertionError),
        ):
            actual = analyze_pcm_batch(inputs, workers=2, backend=backend, device="cpu")
        assert actual == expected and actual[1].error and actual[2].track
        np.testing.assert_array_equal(view, data)
        SharedMemory(block.name).close()
    finally:
        block.unlink()
        block.close()


def test_release_on_interrupt_and_worker_failure() -> None:
    source = PCMSource(tone(), 44100)
    with pytest.raises(KeyboardInterrupt), publish(source) as ref:
        raise KeyboardInterrupt
    with pytest.raises(FileNotFoundError):
        SharedMemory(ref.block)
    with (
        patch.object(batch, "cpu_limit", return_value=2),
        patch.object(batch, "_available_bytes", return_value=4 * 1024**3),
        patch("soniccontour._pcm_memory.SharedMemory", side_effect=OSError("full")),
    ):
        rows = analyze_pcm_batch([source] * 2, workers=2, backend="process")
    assert [row.track for row in rows] == [analyze_pcm(source)] * 2


def test_auto_device_retry() -> None:
    source = PCMSource(tone(), 44100)
    expected = analyze_pcm(source, device="cpu")
    with patch.object(batch, "accelerator") as accelerator:
        compute = accelerator.return_value.__enter__.return_value
        compute.side_effect = DeviceError("lost GPU")
        assert analyze_pcm_batch([source], workers=1)[0].track == expected
        assert "lost GPU" in analyze_pcm_batch([source], workers=1, device="cuda")[0].error
        assert compute.call_count == 2


@pytest.mark.skipif(os.environ.get("SONICCONTOUR_TEST_CUDA") != "1", reason="Requires NVIDIA CUDA")
def test_pcm_cuda(tmp_path: Path) -> None:
    path = tmp_path / "gpu.wav"
    sf.write(path, bass_break(), SAMPLE_RATE, subtype="FLOAT")
    source = decoded(path)
    try:
        assert warmup("cuda", idle_timeout_s=None)
        expected = analyze(path, device="cuda")
        assert analyze_pcm(source, device="cuda").to_json() == expected.to_json()
        for device in ("cuda", "auto"):
            with (
                patch.object(batch, "cpu_limit", return_value=2),
                patch.object(batch, "_available_bytes", return_value=4 * 1024**3),
                patch.object(batch, "pcm_snapshot", side_effect=AssertionError),
            ):
                results = analyze_pcm_batch(
                    [source] * 2, workers=2, backend="process", device=device
                )
            for row in results:
                assert row.track and row.track.to_json() == expected.to_json()
    finally:
        shutdown()


def test_threads_share_read_only_views_and_respect_budget() -> None:
    from soniccontour import audio

    data = tone()
    source = PCMSource(data, 44100)
    rendezvous = Barrier(2, timeout=10)
    original = audio.native_rms

    def observe(samples: AudioArray, name: str, *, pcm: bool = False) -> float:
        assert pcm and not samples.flags.writeable and np.shares_memory(samples, data)
        rendezvous.wait()
        return original(samples, name, pcm=pcm)

    with (
        patch.object(batch, "cpu_limit", return_value=4),
        patch.object(batch, "_available_bytes", return_value=1536 * 1024**2),
        patch.object(audio, "native_rms", observe),
    ):
        assert batch._plan([source] * 4, 4, "thread", None).limit == 2
        rows = analyze_pcm_batch([source] * 4, workers=4, backend="thread", device="cpu")
    assert all(r.track for r in rows)


def test_descriptor_and_cleanup_after_lost_reply() -> None:
    source = PCMSource(tone(), 44100)
    with patch("subprocess.Popen") as spawn, ProcessPool(1) as pool:
        child = spawn.return_value
        child.stdout.readline.return_value = b""
        with pytest.raises(WorkerError):
            pool.submit(source, Settings.model_validate({}), None).result(timeout=10)
        message = child.stdin.write.call_args.args[0]
        task = Request.model_validate_json(message)
        assert len(message) < 1024 and task.pcm and task.pcm.frames == len(source.samples)
        with pytest.raises(FileNotFoundError):
            SharedMemory(task.pcm.block)


def test_cpu_retry_inside_pcm_workers() -> None:
    source = PCMSource(tone(), 44100)
    expected = analyze_pcm(source)
    with (
        patch.object(batch, "cpu_limit", return_value=2),
        patch.object(batch, "_available_bytes", return_value=4 * 1024**3),
        patch.object(batch, "pcm_snapshot", side_effect=AssertionError),
        patch.object(batch, "accelerator") as accelerator,
    ):
        compute = accelerator.return_value.__enter__.return_value
        compute.side_effect = DeviceError("lost GPU")
        rows = analyze_pcm_batch([source] * 2, workers=2, backend="process")
        assert compute.call_count == 2
        for call in compute.call_args_list:
            assert np.shares_memory(call.args[0], source.samples)
    assert [r.track for r in rows] == [expected] * 2


def test_attached_mapping_is_read_only() -> None:
    source = PCMSource(tone(), 44100, name="mapped", codec="AAC")
    with publish(source) as ref:
        with attach(ref) as worker:
            assert worker.name == source.name and worker.codec == source.codec
            assert not worker.samples.flags.writeable
            np.testing.assert_array_equal(worker.samples, source.samples)
            del worker
        SharedMemory(ref.block).close()
    with pytest.raises(FileNotFoundError):
        SharedMemory(ref.block)


def test_closed_caller_mapping() -> None:
    data = tone()
    block = SharedMemory(create=True, size=data.nbytes)
    block.unlink()
    block.close()
    with pytest.raises(ValueError, match="open SharedMemory"):
        analyze_pcm(PCMSource(data, 44100, shared_memory=block))
