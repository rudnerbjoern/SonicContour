# SPDX-License-Identifier: GPL-3.0-only
"""Ellis (2007), sections 3.1 and 3.2. Global estimation only."""

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from soniccontour import PCMSource

from .baseline import Prediction
from .preprocess import mono

type Vector = NDArray[np.float64]
FPS = 250


def _filters() -> Vector:
    # 40 overlapping triangular bands equally spaced on the HTK Mel scale.
    edges: Vector = 700 * np.expm1(np.linspace(0.0, float(np.log1p(4000 / 700)), 42))
    hz = np.fft.rfftfreq(256, 1 / 8000)
    slopes: Vector = (hz - edges[:-1, None]) / np.diff(edges)[:, None]
    return np.maximum(0, np.minimum(slopes[:-1], 1 - slopes[1:]))


def envelope(source: PCMSource) -> Vector:
    audio = mono(source, 8000)
    if len(audio) < 288:
        return np.empty(0)
    frames = np.lib.stride_tricks.sliding_window_view(audio, 256)[::32]
    bands = _filters()
    # Bound temporary spectral storage on long inputs.
    mel = np.empty((len(frames), len(bands)))
    for i in range(0, len(frames), 2048):
        magnitude = np.abs(np.fft.rfft(frames[i : i + 2048] * np.hanning(256)))
        mel[i : i + 2048] = magnitude @ bands.T
    db = 20 * np.log10(np.maximum(mel, max(1e-12, float(mel.max()) * 1e-4)))
    flux = np.maximum(0, np.diff(db, axis=0)).sum(axis=1)
    # One-pole DC blocker at ~0.4 Hz and 20 ms FWHM smoothing.
    centered = signal.lfilter([1.0, -1.0], [1.0, -0.99], flux)
    kernel = signal.windows.gaussian(21, std=0.020 * FPS / np.sqrt(8 * np.log(2)))
    smoothed = signal.convolve(centered, kernel, mode="same")
    scale = float(np.std(smoothed))
    return smoothed / scale if scale else np.zeros_like(smoothed)


def candidates(onsets: Vector) -> tuple[float, float] | None:
    """Return both metrical levels from equations 5–8, stronger raw TPS first."""
    limit = min(4 * FPS, len(onsets) - 1)
    if limit < 3 or not onsets.any():
        return None
    # Direct products preserve exact zeros and the tie rules on sparse signals.
    # Only the first four seconds of lags are needed, even for long recordings.
    products: Vector = np.array(
        [np.einsum("i,i->", onsets[k:], onsets[:-k]) for k in range(1, limit + 1)], dtype=np.float64
    )
    lag = np.arange(1, limit + 1)
    weight = np.exp(-0.5 * (np.log2(lag / (0.5 * FPS)) / 0.9) ** 2)
    tps = np.concatenate(([0.0], weight * products))
    best = 0.0
    pair = None
    for factor, center, side in ((2, 0.5, 0.25), (3, 0.33, 0.33)):
        # Require complete support including the right neighbor of the slower lag.
        fast = np.arange(1, (limit - 1) // factor + 1)
        if not len(fast):
            continue
        slow = fast * factor
        scores = tps[fast] + center * tps[slow] + side * (tps[slow - 1] + tps[slow + 1])
        pos = int(np.argmax(scores))
        if scores[pos] > best:
            best = float(scores[pos])
            a, b = int(fast[pos]), int(slow[pos])
            if tps[b] > tps[a]:
                a, b = b, a
            pair = 60 * FPS / a, 60 * FPS / b
    return pair


def ellis(source: PCMSource) -> Prediction:
    pair = candidates(envelope(source))
    if pair is None:
        return Prediction(estimator="ellis", status="unknown")
    return Prediction(estimator="ellis", status="ok", catalog=pair[0], alternatives=(pair[1],))
