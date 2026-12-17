# SPDX-License-Identifier: GPL-3.0-only
"""Source measurements and independent, reduced-rate musical analysis."""

import math
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol, runtime_checkable

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from mutagen import MutagenError
from mutagen.mp3 import MP3
from numpy.typing import NDArray
from scipy import fft, ndimage, signal

from .models import AudioFile

# All music features use a shared working rate and a 10 ms rhythm grid.
RATE = 12000
FPS = 100
CHROMA_FPS = 5
_SPECTRUM_BATCH = 512
_RHYTHM_FRAME = 512
# Ignore DC and aggregate FFT bins into seven bands from bass to treble.
_BAND_EDGES = (1, 4, 7, 13, 30, 65, 130)
_BAND_WEIGHTS = (0.65, 0.75, 0.8, 0.6, 0.6, 0.8, 1.0)

type AudioArray = NDArray[np.float32]
type FeatureArray = NDArray[np.float64]


@runtime_checkable
class _TagReader(Protocol):
    """Minimal ID3 query supported by Mutagen's dynamically populated tags."""

    def get(self, key: str, default: str, /) -> object: ...


def _db(amplitude: float) -> float | None:
    return round(20 * math.log10(amplitude), 3) if amplitude > 0 else None


def read_audio(path: Path) -> tuple[AudioFile, AudioArray]:
    """Decode an MP3 without modifying the source.

    Parameters
    ----------
    path : Path
        Local MP3 file.

    Returns
    -------
    AudioFile
        Measurements at the native sample rate. Only title and artist
        are read from descriptive tags.
    ndarray
        Mono float32 samples at the analysis rate, in source order.

    Raises
    ------
    ValueError
        If the input contains no usable MP3 audio.
    OSError
        If the file cannot be opened.
    soundfile.SoundFileError
        If decoding fails.
    """
    data, rate, rms = decode(path)
    return measure(path, data, rate, rms), downmix(data, rate, rms)


def decode(path: Path) -> tuple[AudioArray, int, float]:
    """Read the native channels once and measure their joint RMS."""
    with path.open("rb") as stream, sf.SoundFile(stream) as audio:
        if audio.subtype != "MPEG_LAYER_III":
            raise ValueError(f"{path.name} is not an MP3 file.")
        rate = audio.samplerate
        data = audio.read(dtype="float32", always_2d=True)
    if not len(data) or not np.isfinite(data).all():
        raise ValueError(f"No decodable audio samples in {path.name}.")
    rms = math.sqrt(float(np.mean(np.square(data), dtype=np.float64)))
    return data, rate, rms


def measure(path: Path, data: AudioArray, rate: int, rms: float) -> AudioFile:
    """Measure loudness on the original channels independently of the musical features."""
    duration = len(data) / rate
    # Integrated loudness requires at least one 400 ms block.
    loudness = pyln.Meter(rate).integrated_loudness(data) if duration >= 0.4 else None
    bitrate, title, artist = None, None, None
    try:
        meta = MP3(path)
        # Mutagen fills codec-dependent info and tag classes dynamically.
        bits_per_s: object = getattr(meta.info, "bitrate", None)
        tags: object = getattr(meta, "tags", None)
        if isinstance(bits_per_s, (float, int)) and bits_per_s:
            bitrate = round(bits_per_s / 1000, 2)
        if isinstance(tags, _TagReader):
            title = str(tags.get("TIT2", "")) or None
            artist = str(tags.get("TPE1", "")) or None
    except MutagenError:
        pass  # Corrupt metadata need not prevent decoding.
    return AudioFile(
        name=path.name,
        title=title,
        artist=artist,
        duration_s=duration,
        sample_rate_hz=rate,
        channels=data.shape[1],
        bitrate_kbps=bitrate,
        rms_dbfs=_db(rms),
        peak_dbfs=_db(max(float(data.max()), -float(data.min()))),
        integrated_lufs=round(loudness, 3)
        if loudness is not None and math.isfinite(loudness)
        else None,
    )


def downmix(data: AudioArray, rate: int, rms: float) -> AudioArray:
    """Average stereo channels without a per-frame reduction or cancellation."""
    mono = data[:, 0]
    if data.shape[1] == 2:
        mid = (mono + data[:, 1]) * 0.5
        if np.mean(mid**2) >= 0.02 * rms**2:
            mono = mid
    divisor = math.gcd(rate, RATE)
    return signal.resample_poly(mono, RATE // divisor, rate // divisor)


def spectra(y: AudioArray, size: int, hop: int, nfft: int) -> Iterator[AudioArray]:
    """Yield batches of centered, Hann-windowed magnitude spectra.

    Parameters
    ----------
    y : ndarray
        Mono samples at the analysis rate.
    size, hop, nfft : int
        Positive window length, frame spacing and transform length in samples.

    Yields
    ------
    ndarray
        Float32 magnitudes with shape (frames, nfft // 2 + 1).
    """
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(y, (size // 2, size // 2)), size)[
        ::hop
    ]
    window = np.hanning(size).astype("float32")
    for start in range(0, len(frames), _SPECTRUM_BATCH):
        yield np.abs(fft.rfft(frames[start : start + _SPECTRUM_BATCH] * window, n=nfft))


def rhythm_features(y: AudioArray) -> tuple[AudioArray, FeatureArray]:
    """Measure spectral power and positive flux on the rhythm grid.

    Parameters
    ----------
    y : ndarray
        Mono samples at the analysis rate.

    Returns
    -------
    ndarray
        Float32 band powers with shape (frames, 7).
    ndarray
        One float64 onset strength per frame.
    """
    # Positive spectral changes in seven frequency bands, plus band powers.
    powers: list[AudioArray] = []
    flux_batches: list[AudioArray] = []
    previous = None
    for mag in spectra(y, _RHYTHM_FRAME, RATE // FPS, _RHYTHM_FRAME):
        # One-sided power normalization for a 512-sample Hann window.
        band_power = np.add.reduceat(mag**2, _BAND_EDGES, axis=1) / (256 * 192)
        powers.append(np.asarray(band_power, dtype=np.float32))
        compressed = np.log1p(5 * mag)
        if previous is None:
            previous = compressed[:1]
        delta = np.diff(compressed, prepend=previous, axis=0)
        previous = compressed[-1:]
        flux_batches.append(np.add.reduceat(np.maximum(delta, 0), _BAND_EDGES, axis=1))
    flux = np.vstack(flux_batches)
    flux /= np.maximum(np.percentile(flux, 97, axis=0), 0.1)
    onset = np.minimum(flux, 3) @ np.array(_BAND_WEIGHTS)
    onset = np.maximum(0, onset - ndimage.uniform_filter1d(onset, 15))
    return np.vstack(powers), onset
