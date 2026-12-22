# SPDX-License-Identifier: GPL-3.0-only
"""Coordinate analysis without retaining the source audio in the result."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING

from ._device import Compute, Device, DeviceError, accelerator
from .cache import CacheEntry
from .models import AudioFile, Key, Settings, Tempo, Track

# Cache hits and playback work without importing the numerical stack.
if TYPE_CHECKING:
    from .audio import AudioArray, FeatureArray
    from .energy import EnergyWindows


@dataclass(frozen=True, slots=True, eq=False)
class _Features:
    power: AudioArray
    onset: FeatureArray
    chroma: FeatureArray
    key: Key

    def timing(
        self, info: AudioFile, settings: Settings, compute: Compute | None = None
    ) -> tuple[Tempo, EnergyWindows]:
        from .contours import tempo_contour
        from .energy import energy_windows
        from .tempo import tempo, window_beats

        duration = info.duration_s
        measured, periods, mode = tempo(
            self.onset, duration, settings, power=self.power, compute=compute
        )
        beats = window_beats(self.onset, self.power, settings, measured)
        return (
            tempo_contour(self.onset, measured, duration, settings),
            energy_windows(
                self.power,
                self.onset,
                self.chroma,
                periods,
                mode,
                beats,
                integrated_lufs=info.integrated_lufs,
            ),
        )


def _tempo_options(
    settings: Settings,
) -> tuple[float, float, float | None, tuple[float, float] | None]:
    return settings.tempo_percent, settings.tempo_seconds, settings.bpm, settings.bpm_range


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class PreparedTrack:
    """Snapshot of measured features for repeated analysis of the same recording.

    Create with `prepare`. The snapshot retains neither the recording nor decoded samples.
    """

    _file: AudioFile
    _features: _Features
    _settings: Settings
    _tempo: Tempo
    _windows: EnergyWindows

    def analyze(self, settings: Settings | None = None) -> Track:
        """Apply detection settings to a snapshot without file access.

        Parameters
        ----------
        settings : Settings or None
            Complete replacement settings. Omit to use the preparation settings.
            Changing tempo options recomputes tempo and beat-dependent windows.

        Returns
        -------
        Track
            A new analysis in original file seconds.

        Examples
        --------
        >>> result = prepared.analyze(Settings(min_change=1.5))
        """
        return self._analyze(settings)

    def _analyze(
        self,
        settings: Settings | None,
        *,
        rescore: Callable[
            [AudioFile, AudioArray, FeatureArray, FeatureArray, FeatureArray],
            tuple[FeatureArray, FeatureArray],
        ]
        | None = None,
    ) -> Track:
        """Apply settings and optionally rescore energy windows in memory."""
        from .energy import summarize

        options = Settings.model_validate((settings or self._settings).model_dump())
        bpm, windows = self._tempo, self._windows
        if _tempo_options(options) != _tempo_options(self._settings):
            bpm, windows = self._features.timing(self._file, options)
        features = self._features
        scores = (
            rescore(self._file, features.power, features.onset, features.chroma, windows.frames)
            if rescore
            else None
        )
        return Track(
            schema_version="1.0",
            file=self._file,
            settings=options,
            bpm=bpm,
            key=features.key,
            energy=summarize(
                features.power, windows, self._file.duration_s, options, scores=scores
            ),
        )


def _features(data: AudioArray, rate: int, rms: float) -> _Features:
    from .audio import downmix, rhythm_features
    from .tonality import keys, tonal_features

    audio = downmix(data, rate, rms)
    power, onset = rhythm_features(audio)
    chroma, bass = tonal_features(audio)
    return _Features(power, onset, chroma, keys(chroma, bass, len(data) / rate))


def prepare_snapshot(
    path: Path,
    settings: Settings,
    *,
    parallel: bool,
    compute: Compute | None = None,
    on_audio: Callable[[AudioArray], None] | None = None,
) -> PreparedTrack:
    """Prepare a snapshot and optionally inspect the original read-only channels once."""
    import soundfile as sf

    from .audio import decode, measure

    try:
        data, rate, rms, stream = decode(path)
        # Native-rate loudness and the downmixed feature extraction are independent.
        # Batch workers own their parallelism and avoid nested thread pools.
        data.flags.writeable = False
        if compute is not None:
            from .audio import batches, measured_file, rhythm_from_spectra
            from .tonality import keys, tonal_from_spectra

            output = compute(data, rate, rms)
            if isinstance(output, tuple):
                loudness, rhythm, tonal = output
                info = measured_file(path, data, rate, rms, stream, loudness)
                power, onset = rhythm_from_spectra(batches(rhythm))
                chroma, bass = tonal_from_spectra(batches(tonal))
                features = _Features(power, onset, chroma, keys(chroma, bass, len(data) / rate))
                del output, rhythm, tonal
            else:
                assert output is None or isinstance(output, float)
                info = measured_file(path, data, rate, rms, stream, output)
                features = _features(data, rate, rms)
                compute = None
            if on_audio:
                on_audio(data)
        elif parallel and len(data) >= rate:
            with ThreadPoolExecutor(max_workers=1) as pool:
                measurement = pool.submit(measure, path, data, rate, rms, stream)
                features = _features(data, rate, rms)
                if on_audio:
                    on_audio(data)
                info = measurement.result()
        else:
            info = measure(path, data, rate, rms, stream)
            features = _features(data, rate, rms)
            if on_audio:
                on_audio(data)
        bpm, windows = features.timing(info, settings, compute)
    except (OSError, sf.SoundFileError) as error:
        raise ValueError(f"Could not read audio file ({path}): {error}") from error
    return PreparedTrack(info, features, settings, bpm, windows)


def prepare(
    path: str | PathLike[str], settings: Settings | None = None, *, device: Device = "auto"
) -> PreparedTrack:
    """Decode and measure one local audio file for repeated threshold adjustments.

    Parameters
    ----------
    path : str or path-like
        Input audio file. The snapshot is independent of later file changes.
    settings : Settings or None
        Initial analysis settings, including any preferred tempo in BPM.
    device : {"auto", "cpu", "cuda"}
        Auto keeps individual tracks on the CPU. CUDA requires the optional cuda extra.

    Returns
    -------
    PreparedTrack
        In-memory features and beat-dependent measurements.

    Raises
    ------
    ValueError
        If the input cannot be decoded or the requested device is unavailable.

    Examples
    --------
    >>> prepared = prepare("song.mp3")
    >>> track = prepared.analyze()
    """
    with accelerator(device, automatic=False) as compute:
        try:
            return prepare_snapshot(
                Path(path), settings or Settings.model_validate({}), parallel=True, compute=compute
            )
        except DeviceError as error:
            raise ValueError(str(error)) from error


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
    cache_dir: str | PathLike[str] | None = None,
    device: Device = "auto",
) -> Track:
    """Analyze a local audio file without modifying it.

    Parameters
    ----------
    path : str or path-like
        Path to the audio file. Tags are optional.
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
    cache_dir : str or path-like or None
        Optional trusted local directory for validated results. Disabled by default.
    device : {"auto", "cpu", "cuda"}
        Auto uses CPU for individual tracks. CUDA requires the optional cuda extra
        and can produce small rounding differences.

    Returns
    -------
    Track
        Audio measurements, tempo, tonality and energy in source time.

    Raises
    ------
    ValueError
        If decoding fails, a setting is invalid or the requested device is unavailable.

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
    with accelerator(device, automatic=False) as compute:
        return analyze_file(Path(path), settings, cache_dir, parallel=True, compute=compute)


def analyze_file(
    path: Path,
    settings: Settings,
    cache_dir: str | PathLike[str] | None,
    *,
    parallel: bool,
    compute: Compute | None = None,
    fallback: bool = False,
) -> Track:
    entry = (
        CacheEntry.locate(path, Path(cache_dir), settings, cuda=compute is not None)
        if cache_dir is not None
        else None
    )
    if entry:
        hit = entry.load()
        if hit is not None:
            return hit
    try:
        track = prepare_snapshot(path, settings, parallel=parallel, compute=compute).analyze()
    except DeviceError as error:
        if not fallback:
            raise ValueError(str(error)) from error
        return analyze_file(path, settings, cache_dir, parallel=parallel)
    if entry:
        entry.save(track)
    return track
