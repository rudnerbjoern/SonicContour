# SPDX-License-Identifier: GPL-3.0-only
"""Source measurements and independent, reduced-rate musical analysis."""

import math
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pyloudnorm as pyln
import soundfile as sf
from numpy.typing import NDArray
from scipy import fft, ndimage, signal

from ._formats import StreamInfo, stream_info
from ._integrity import ending_issue, inspect_container
from ._mp3 import inspect_mp3
from .models import AudioFile, Integrity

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


def _db(amplitude: float) -> float | None:
    return round(20 * math.log10(amplitude), 3) if amplitude > 0 else None


def read_audio(path: Path) -> tuple[AudioFile, AudioArray]:
    """Decode an audio file without modifying the source.

    Parameters
    ----------
    path : Path
        Local audio file.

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
        If the input contains no usable audio.
    OSError
        If the file cannot be opened.
    soundfile.SoundFileError
        If decoding fails.
    """
    data, rate, rms, info = decode(path)
    return measure(path, data, rate, rms, info), downmix(data, rate, rms)


class _SequentialReader(sf.SoundFile):
    """Keep SoundFile from seeking past the last block of an unindexed stream."""

    def seekable(self) -> bool:
        return False


def _read_blocks(audio: _SequentialReader) -> tuple[AudioArray, bool]:
    """Return decoded blocks and whether the decoder stopped with an error."""
    blocks: list[AudioArray] = []
    partial = False
    try:
        while True:
            # Keep the last read small in case the decoder discards a whole block.
            data = audio.read(1024, dtype="float32", always_2d=True)
            if not len(data):
                break
            blocks.append(data)
            if len(data) < 1024:
                break
    except sf.SoundFileError:
        if not blocks:
            raise
        partial = True
    if not blocks:
        raise ValueError("No audio could be recovered.")
    return np.concatenate(blocks), partial


def decode(path: Path) -> tuple[AudioArray, int, float, StreamInfo]:
    """Measure native channels and attach source warnings to usable samples."""
    with path.open("rb") as stream:
        partial = False
        with sf.SoundFile(stream) as audio:
            info = stream_info(path, audio)
            rate = audio.samplerate
            # libsndfile reports INT64_MAX for FLAC without a sample count.
            if len(audio) == (1 << 63) - 1:
                data = None
            else:
                try:
                    data = audio.read(dtype="float32", always_2d=True)
                except sf.SoundFileError:
                    data = None
        if data is None:
            stream.seek(0)
            with _SequentialReader(stream) as retry:
                data, partial = _read_blocks(retry)
        if info.format == "MP3":
            integrity = inspect_mp3(stream, rate)
        else:
            integrity = inspect_container(stream, info.format, len(data), rate)
        if partial:
            issues = integrity.issues if integrity else ()
            if not any(issue.severity == "high" for issue in issues):
                tail = ending_issue("partial_decode", len(data) / rate, None)
                integrity = Integrity(status="warning", issues=(*issues, tail))
        info = replace(info, integrity=integrity)
    return data, rate, native_rms(data, path.name), info


def native_rms(data: AudioArray, name: str, *, pcm: bool = False) -> float:
    """Check all native channels and compute their joint RMS before downmixing."""
    # Allow peaks above full scale but leave float32 headroom for coherent
    # FFT sums (up to 4916 samples), squared magnitudes and band sums.
    if not len(data):
        raise ValueError(f"No decodable audio samples in {name}.")
    if pcm:
        if not (float(data.min()) >= -1e12 and float(data.max()) <= 1e12):
            raise ValueError("PCM samples must be finite with magnitude at most 1e12.")
    elif not np.isfinite(data).all():
        raise ValueError(f"No decodable audio samples in {name}.")
    return math.sqrt(float(np.mean(np.square(data), dtype=np.float64)))


def measure(
    path: Path | str, data: AudioArray, rate: int, rms: float, info: StreamInfo
) -> AudioFile:
    """Measure loudness on the original channels independently of the musical features."""
    duration = len(data) / rate
    # Integrated loudness requires at least one 400 ms block.
    loudness = pyln.Meter(rate).integrated_loudness(data) if duration >= 0.4 else None
    return measured_file(path, data, rate, rms, info, loudness)


def measured_file(
    path: Path | str,
    data: AudioArray,
    rate: int,
    rms: float,
    info: StreamInfo,
    loudness: float | None,
) -> AudioFile:
    """Combine native sample statistics and optional integrated LUFS."""
    duration = len(data) / rate
    return AudioFile(
        name=path.name if isinstance(path, Path) else path,
        title=info.title,
        artist=info.artist,
        duration_s=duration,
        sample_rate_hz=rate,
        channels=data.shape[1],
        bitrate_kbps=info.bitrate_kbps,
        format=info.format,
        codec=info.codec,
        bit_depth=info.bit_depth,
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
    return rhythm_from_spectra(spectra(y, _RHYTHM_FRAME, RATE // FPS, _RHYTHM_FRAME))


def batches(matrix: AudioArray) -> Iterator[AudioArray]:
    for start in range(0, len(matrix), _SPECTRUM_BATCH):
        yield matrix[start : start + _SPECTRUM_BATCH]


def rhythm_from_spectra(magnitudes: Iterator[AudioArray]) -> tuple[AudioArray, FeatureArray]:
    # Positive spectral changes in seven frequency bands, plus band powers.
    powers: list[AudioArray] = []
    flux_batches: list[AudioArray] = []
    previous = None
    for mag in magnitudes:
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
