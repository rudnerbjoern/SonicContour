# SPDX-License-Identifier: GPL-3.0-only
"""Coordinate analysis without retaining the source audio in the result."""

from os import PathLike
from pathlib import Path

import soundfile as sf

from .audio import read_audio, rhythm_features
from .contours import tempo_contour
from .energy import energy
from .models import Settings, Track
from .tempo import tempo, window_beats
from .tonality import keys, tonal_features


def analyze(
    path: str | PathLike[str],
    *,
    interval_s: float = 1.0,
    min_change: float = 1.0,
    min_beats: float = 2.0,
    persistent_beats: float = 8.0,
    tempo_percent: float = 5.0,
    tempo_seconds: float = 8.0,
    bpm: float | None = None,
    bpm_range: tuple[float, float] | None = None,
) -> Track:
    """Analyze a local MP3 without modifying it.

    Parameters
    ----------
    path : str or path-like
        Path to the MP3 file. Tags are optional.
    interval_s : float, default 1
        Spacing of energy overview points in seconds, at least 0.01.
    min_change : float, default 1
        Minimum absolute change before output calibration, in (0, 9].
    min_beats : float, default 2
        Minimum positive effect duration in local beats.
    persistent_beats : float, default 8
        Sustained effect threshold in beats, at least min_beats.
    tempo_percent : float, default 5
        Minimum positive deviation from the stable tempo in percent.
    tempo_seconds : float, default 8
        Minimum positive duration of the new tempo in seconds.
    bpm : float or None
        Use a fixed tempo (30–300 BPM) instead of detecting tempo regions.
    bpm_range : tuple of float or None
        Prefer supported pulses in an ascending interval within 65–250 BPM.
        Use either a range or a fixed tempo.

    Returns
    -------
    Track
        Audio measurements, tempo, tonality and energy in source time.

    Raises
    ------
    ValueError
        If the input cannot be decoded as MP3 or a setting is invalid.

    Examples
    --------
    >>> track = analyze("song.mp3", interval_s=0.5)
    >>> first_changes = track.upcoming_changes(0.0, 10.0)
    """
    settings = Settings(
        interval_s=interval_s,
        min_change=min_change,
        min_beats=min_beats,
        persistent_beats=persistent_beats,
        tempo_percent=tempo_percent,
        tempo_seconds=tempo_seconds,
        bpm=bpm,
        bpm_range=bpm_range,
    )
    try:
        info, audio = read_audio(Path(path))
    except (OSError, sf.SoundFileError) as error:
        raise ValueError(f"Could not read MP3 file ({path}): {error}") from error

    power, onset = rhythm_features(audio)
    chroma, bass = tonal_features(audio)
    measured, periods, mode = tempo(onset, info.duration_s, settings, power=power)
    return Track(
        schema_version="1.0",
        file=info,
        settings=settings,
        bpm=tempo_contour(onset, measured, info.duration_s, settings),
        key=keys(chroma, bass, info.duration_s),
        energy=energy(
            power,
            onset,
            chroma,
            periods,
            mode,
            info.duration_s,
            settings,
            window_beats=window_beats(onset, power, settings, measured),
        ),
    )
