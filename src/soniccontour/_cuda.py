# SPDX-License-Identifier: GPL-3.0-only
"""Optional CuPy kernels for native loudness, resampling, spectra and local tempo."""

import math
import sys

import cupy as cp  # pyright: ignore[reportMissingModuleSource]
import cupyx.scipy.signal as signal  # pyright: ignore[reportMissingModuleSource]
import numpy as np
import pyloudnorm as pyln

from ._device import Output
from ._gpu_memory import pool_limit, windows_free
from .audio import CHROMA_FPS, FPS, RATE, AudioArray, FeatureArray


def device_name() -> str:
    """Return the default CUDA device label for the local listening room."""
    raw = cp.cuda.runtime.getDeviceProperties(0).get("name")
    return raw.decode(errors="replace") if isinstance(raw, bytes) else "NVIDIA GPU"


def _loudness(samples: cp.ndarray, rate: int) -> float | None:
    """Apply the meter's K weighting and BS.1770 gates for mono or stereo."""
    frames = samples.shape[0]
    if frames < 0.4 * rate:
        return None
    filtered = samples.T.copy()
    for stage in pyln.Meter(rate)._filters.values():
        filtered = signal.lfilter(cp.asarray(stage.b), cp.asarray(stage.a), filtered).astype(
            "float32"
        )
    # Match pyloudnorm's 400 ms windows, 75% overlap and final partial block.
    count = round((frames / rate - 0.4) / 0.1) + 1
    step = np.arange(count) * 0.25
    starts = (0.4 * step * rate).astype(np.int64)
    stops = np.minimum(frames, (0.4 * (step + 1) * rate).astype(np.int64))
    energy = cp.cumsum(cp.square(filtered), axis=1, dtype="float64")
    before = cp.where(cp.asarray(starts) > 0, energy[:, cp.asarray(starts - 1)], 0)
    blocks = (energy[:, cp.asarray(stops - 1)] - before).sum(axis=0).get() / (0.4 * rate)
    # Absolute gate at -70 LUFS, then 10 LU below the surviving mean power.
    absolute = 10 ** ((-70 + 0.691) / 10)
    first = blocks[blocks >= absolute]
    if not first.size:
        return None
    final = first[first > max(absolute, float(first.mean()) / 10)]
    return -0.691 + 10 * math.log10(float(final.mean())) if final.size else None


def _spectra(y: cp.ndarray, size: int, hop: int, nfft: int) -> AudioArray:
    """Bound FFT workspace while keeping many windows in each launch."""
    padded = cp.pad(y, (size // 2, size // 2))
    count = 1 + y.size // hop
    stride = padded.itemsize
    frames = cp.lib.stride_tricks.as_strided(
        padded, shape=(count, size), strides=(hop * stride, stride)
    )
    window = cp.asarray(np.hanning(size).astype(np.float32))
    result = np.empty((count, nfft // 2 + 1), dtype=np.float32)
    # Up to four million FFT input points per launch.
    chunk = 2**22 // nfft
    for start in range(0, count, chunk):
        transform = cp.fft.rfft(frames[start : start + chunk] * window, n=nfft)
        result[start : start + chunk] = cp.abs(transform).get()
    return result


class Cuda:
    """Own a bounded device memory pool on the session's dedicated thread."""

    def __init__(self) -> None:
        free, _ = cp.cuda.runtime.memGetInfo()
        # On Windows, CUDA can report more than the device-wide free VRAM.
        driver_free = windows_free(cp.cuda.Device().pci_bus_id) if sys.platform == "win32" else None
        limit = pool_limit(free, driver_free)
        self.pool = cp.cuda.MemoryPool()
        self.pool.set_limit(size=limit)
        cp.fft.config.get_plan_cache().set_size(4)

    def close(self) -> None:
        cp.fft.config.get_plan_cache().clear()
        self.pool.free_all_blocks()

    def warmup(self, *, loudness_only: bool) -> None:
        """Prime common music rates with synthetic stereo and one full tempo window."""
        for rate in (44100, 48000):
            samples = np.zeros((rate, 2), dtype=np.float32)
            samples[0] = 0.1
            self(samples, rate, 0.1 / math.sqrt(rate), loudness_only=loudness_only)
        if not loudness_only:
            # Default local tempo windows span 5.6 seconds on the 100 Hz grid.
            self(np.zeros((1, 560), dtype=np.float64), 0, 0.0, loudness_only=False)

    def __call__(
        self, data: AudioArray | FeatureArray, rate: int, rms: float, *, loudness_only: bool
    ) -> Output:
        try:
            with cp.cuda.using_allocator(self.pool.malloc):
                return self._run(data, rate, rms, loudness_only)
        except cp.cuda.compiler.CompileException as error:
            raise RuntimeError("CUDA kernel compilation failed.") from error

    def _run(
        self, data: AudioArray | FeatureArray, rate: int, rms: float, loudness_only: bool
    ) -> Output:
        samples = cp.asarray(data, blocking=True)
        if not rate:
            width = data.shape[1]
            freq = cp.fft.rfft(samples, n=2 * width)
            ac = cp.fft.irfft(freq * freq.conj(), n=2 * width)
            return np.asarray(ac[:, :width].get(), dtype=np.float64)
        loudness = _loudness(samples, rate)
        if loudness_only:
            return loudness
        mono = samples[:, 0]
        if data.shape[1] == 2:
            mid = (mono + samples[:, 1]) * 0.5
            if float(cp.mean(cp.square(mid))) >= 0.02 * rms**2:
                mono = mid
        divisor = math.gcd(rate, RATE)
        y = signal.resample_poly(mono, RATE // divisor, rate // divisor).astype("float32")
        return (
            loudness,
            _spectra(y, 512, RATE // FPS, 512),
            _spectra(y, 4916, RATE // CHROMA_FPS, 8192),
        )
