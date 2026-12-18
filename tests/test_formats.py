# SPDX-License-Identifier: GPL-3.0-only
"""Compare the same synthetic score across supported audio encodings."""

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import Track, analyze, lighting, prepare


@pytest.mark.parametrize(
    "container,subtype,depth",
    [
        ("MP3", "MPEG_LAYER_III", None),
        ("WAV", "PCM_16", 16),
        ("WAV", "PCM_24", 24),
        ("WAV", "PCM_32", 32),
        ("WAV", "FLOAT", 32),
        ("FLAC", "PCM_24", 24),
        ("AIFF", "PCM_16", 16),
        ("OGG", "VORBIS", None),
    ],
)
def test_recording_formats(tmp_path: Path, container: str, subtype: str, depth: int | None) -> None:
    # No extension hint. The listening room also uses a neutral temporary name.
    path = tmp_path / "recording.audio"
    with sf.SoundFile(
        path, mode="w", samplerate=SAMPLE_RATE, channels=1, format=container, subtype=subtype
    ) as stream:
        if container != "MP3":
            stream.title = "Four beats"
            stream.artist = "SonicContour"
        # Keep individual Vorbis encoder writes small, even for long fixtures.
        samples = bass_break()
        for start in range(0, len(samples), SAMPLE_RATE):
            stream.write(samples[start : start + SAMPLE_RATE])
    original = path.read_bytes()
    track = analyze(path)
    assert path.read_bytes() == original
    info = track.file
    assert info.format == container
    assert info.codec == ("FLAC" if container == "FLAC" else subtype)
    assert info.bit_depth == depth
    assert info.bitrate_kbps is not None and info.bitrate_kbps > 0
    if container != "MP3":
        assert (info.title, info.artist) == ("Four beats", "SonicContour")
    assert (info.sample_rate_hz, info.channels) == (SAMPLE_RATE, 1)
    assert info.duration_s == pytest.approx(22, abs=0.05)
    assert track.bpm.average == pytest.approx(120, abs=0.25)
    assert track.key.name == "D major"
    assert track.energy.global_level == pytest.approx(4.5, abs=0.3)
    down, up = track.energy.changes
    assert (down.direction, up.direction) == ("down", "up")
    assert down.time == pytest.approx(8.17, abs=0.25)
    assert up.time == pytest.approx(10.17, abs=0.25)
    assert Track.from_json(track.to_json()) == track
    assert lighting(track).file == info


def test_stereo_pcm_and_cache(tmp_path: Path) -> None:
    path = tmp_path / "stereo.WAV"
    samples = bass_break()
    sf.write(path, np.column_stack((samples, samples)), SAMPLE_RATE, subtype="PCM_24")
    cache = tmp_path / "cache"
    track = analyze(path, cache_dir=cache)
    assert track.file.channels == 2
    assert track.file.bitrate_kbps == SAMPLE_RATE * 2 * 24 / 1000
    assert analyze(path, cache_dir=cache) == prepare(path).analyze() == track


@pytest.mark.parametrize(
    "container,codec,channels,reason",
    [
        ("WAV", "ULAW", 1, "Unsupported audio format"),
        ("AU", "PCM_16", 1, "Unsupported audio format"),
        ("WAV", "PCM_16", 3, "mono and stereo"),
    ],
)
def test_unsupported_streams(
    tmp_path: Path, container: str, codec: str, channels: int, reason: str
) -> None:
    path = tmp_path / "wrong.wav"
    sf.write(path, np.zeros((SAMPLE_RATE, channels)), SAMPLE_RATE, format=container, subtype=codec)
    with pytest.raises(ValueError, match=reason):
        analyze(path)
