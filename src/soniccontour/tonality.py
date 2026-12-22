# SPDX-License-Identifier: GPL-3.0-only
"""Pitch-class distributions and modulation tracking."""

from collections.abc import Iterator

import numpy as np
from numpy.typing import NDArray

from .audio import CHROMA_FPS, RATE, AudioArray, FeatureArray, spectra
from .models import Key, KeySection, Tonality

NOTES = tuple("C C# D Eb E F F# G Ab A Bb B".split())
WHEEL = tuple(
    ("8B 3B 10B 5B 12B 7B 2B 9B 4B 11B 6B 1B 5A 12A 7A 2A 9A 4A 11A 6A 1A 8A 3A 10A").split()
)


_REFERENCE_HZ = 440
_MIDI_A4 = 69
_SECTION_STEP_S = 2
_KEY_CONTEXT_S = 10
# Retain a modest global prior and prefer continuity through short chord changes.
_GLOBAL_PRIOR = 0.24
_STAY_BONUS = 1.95
_BASS_WEIGHT = 0.18


def tonal_features(y: AudioArray) -> tuple[FeatureArray, FeatureArray]:
    """Compute tuning-compensated pitch-class distributions.

    Parameters
    ----------
    y : ndarray
        Mono float32 samples at the analysis rate.

    Returns
    -------
    ndarray
        Twelve pitch-class weights per tonal frame, in chromatic order from C.
    ndarray
        Corresponding weights for peaks between 42 and 185 Hz.
    """
    return tonal_from_spectra(spectra(y, 4916, RATE // CHROMA_FPS, 8192))


def tonal_from_spectra(magnitudes: Iterator[AudioArray]) -> tuple[FeatureArray, FeatureArray]:
    # Track spectral peaks on a log-frequency axis and compensate global detuning.
    rows: list[NDArray[np.intp]] = []
    bins: list[FeatureArray] = []
    amplitudes: list[AudioArray] = []
    start = 0
    # Zero-pad a ~410 ms Hann window for precise interpolation of spectral peaks.
    for mag in magnitudes:
        m = mag[:, :1300]
        r, b = np.where(
            (m[:, 1:-1] > m[:, :-2])
            & (m[:, 1:-1] >= m[:, 2:])
            & (m[:, 1:-1] > 0.025 * m.max(axis=1, keepdims=True))
        )
        b += 1
        keep = b >= 28
        r, b = r[keep], b[keep]
        center = m[r, b]
        shift = (
            0.5
            * (m[r, b + 1] - m[r, b - 1])
            / np.maximum(1e-8, 2 * center - m[r, b - 1] - m[r, b + 1])
        )
        bins.append(b + shift)
        rows.append(r + start)
        amplitudes.append(center)
        start += len(mag)
    time = np.concatenate(rows)
    hz = np.concatenate(bins) * RATE / 8192
    midi = _MIDI_A4 + 12 * np.log2(hz / _REFERENCE_HZ)
    weight = np.concatenate(amplitudes) ** 0.8
    tune = np.angle(np.sum(weight * np.exp(2j * np.pi * midi))) / (2 * np.pi)
    pitch = np.rint(midi - tune)
    weight *= np.exp(-0.5 * ((midi - tune - pitch) / 0.32) ** 2)

    def profile(gain: FeatureArray | NDArray[np.bool_]) -> FeatureArray:
        chroma = np.zeros((start, 12))
        np.add.at(chroma, (time, pitch.astype(int) % 12), weight * gain)
        return chroma / np.maximum(chroma.sum(axis=1, keepdims=True), 1e-6)

    return profile(np.where(hz < 90, 0.55, 1.0)), profile((hz < 185) & (hz > 42))


def key_scores(chroma: FeatureArray, bass: FeatureArray) -> FeatureArray:
    """Compare chroma with transposed major and minor profiles.

    Parameters
    ----------
    chroma, bass : ndarray
        One distribution or a batch, with twelve pitch classes per row.

    Returns
    -------
    ndarray
        Evidence for twelve major keys followed by twelve minor keys.
    """
    # Independent major/minor templates; emphasize tonic, third, and fifth.
    major = [6.5, 1.4, 3.5, 1.6, 4.7, 3.6, 1.5, 5.2, 1.6, 3.7, 1.5, 2.9]
    minor = [6.6, 1.7, 3.5, 5.0, 1.6, 3.7, 1.5, 5.1, 3.5, 1.6, 3.6, 2.0]
    templates = np.stack([np.roll(t, i) for t in (major, minor) for i in range(12)])

    def norm(x: FeatureArray) -> FeatureArray:
        centered = x - x.mean(axis=-1, keepdims=True)
        return centered / np.maximum(np.linalg.norm(centered, axis=-1, keepdims=True), 1e-9)

    return norm(chroma) @ norm(templates).T + _BASS_WEIGHT * np.tile(norm(bass), 2)


def _label(index: int, score: float) -> Tonality:
    return Tonality(
        name=NOTES[index % 12] + (" major" if index < 12 else " minor"),
        camelot=WHEEL[index],
        quality=round(float(np.clip(score / (1 + _BASS_WEIGHT), 0, 1)), 3),
    )


def keys(chroma: FeatureArray, bass: FeatureArray, duration: float) -> Key:
    """Choose a primary key and smooth the sequence of local key estimates.

    Parameters
    ----------
    chroma, bass : ndarray
        Full-band and bass pitch-class distributions from tonal_features.
    duration : float
        Decoded track duration in seconds.

    Returns
    -------
    Key
        Primary key, alternatives and sustained sections where supported.
        An ambiguous global key can coexist with clear local sections.
    """
    profile = chroma.mean(axis=0)
    scores = key_scores(profile, bass.mean(axis=0))
    best, second, third = map(int, np.argsort(-scores)[:3])
    if duration < 2 or profile.max() > 0.83 or profile.sum() < 0.08:
        return Key(name=None, camelot=None, quality=0, alternatives=(), changes=())
    primary = _label(best, scores[best])
    alternatives = tuple(
        _label(i, scores[i]) for i in (second, third) if scores[i] >= max(0.35, scores[best] - 0.45)
    )
    # Prefer sustained local keys to changing chords, using overlapping 20 s windows.
    step = _SECTION_STEP_S
    centers = np.arange(0, duration, step) + step / 2

    def pooled(x: FeatureArray) -> FeatureArray:
        return np.stack(
            [
                x[
                    max(0, int((t - _KEY_CONTEXT_S) * CHROMA_FPS)) : int(
                        (t + _KEY_CONTEXT_S) * CHROMA_FPS
                    )
                ].mean(axis=0)
                for t in centers
            ]
        )

    evidence = key_scores(pooled(chroma), pooled(bass))
    local = evidence + _GLOBAL_PRIOR * scores
    dp = local[0].copy()
    back: list[NDArray[np.intp]] = []
    for row in local[1:]:
        options = dp[:, None] + np.eye(24) * _STAY_BONUS
        back.append(options.argmax(axis=0))
        dp = row + options.max(axis=0)
    path = [int(dp.argmax())]
    for prev in reversed(back):
        path.append(int(prev[path[-1]]))
    path.reverse()
    bounds = [0, *map(int, np.flatnonzero(np.diff(path)) + 1), len(path)]
    segments: list[KeySection] = []
    if len(bounds) > 2:
        for i, j in zip(bounds, bounds[1:], strict=False):
            index = path[i]
            tone = _label(index, evidence[i:j, index].mean())
            segments.append(
                KeySection(start_s=i * step, end_s=min(duration, j * step), **tone.model_dump())
            )
    # Two equally long, unrelated keys can cancel in the global profile.
    # Keep well-supported sections even if no single key describes the track.
    if scores[best] < 0.35 or np.std(profile) < 0.006:
        reliable = bool(segments) and all(s.quality >= 0.4 for s in segments)
        return Key(
            name=None,
            camelot=None,
            quality=0,
            alternatives=(),
            changes=tuple(segments) if reliable else (),
        )
    return Key(**primary.model_dump(), alternatives=alternatives, changes=tuple(segments))
