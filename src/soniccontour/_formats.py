# SPDX-License-Identifier: GPL-3.0-only
"""Identify supported audio streams independently of filenames and optional tags."""

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, runtime_checkable

import soundfile as sf
from mutagen import FileType, MutagenError
from mutagen.aiff import AIFF
from mutagen.flac import FLAC
from mutagen.mp3 import MP3
from mutagen.oggvorbis import OggVorbis
from mutagen.wave import WAVE

from .models import AudioFormat, Integrity

_PCM_BITS = {
    "PCM_U8": 8,
    "PCM_S8": 8,
    "PCM_16": 16,
    "PCM_24": 24,
    "PCM_32": 32,
    "FLOAT": 32,
    "DOUBLE": 64,
}
_READERS: dict[AudioFormat, type[FileType]] = {
    "MP3": MP3,
    "WAV": WAVE,
    "AIFF": AIFF,
    "FLAC": FLAC,
    "OGG": OggVorbis,
}


@dataclass(frozen=True, slots=True)
class StreamInfo:
    """Source encoding and descriptive fields captured before decoding."""

    format: AudioFormat | None
    codec: str | None
    bit_depth: int | None
    bitrate_kbps: float | None
    title: str | None
    artist: str | None
    integrity: Integrity | None = None


@runtime_checkable
class _TagReader(Protocol):
    def get(self, key: str, default: str, /) -> object: ...


def _format(container: str, codec: str) -> AudioFormat:
    if container == "MP3" and codec == "MPEG_LAYER_III":
        return "MP3"
    if container in {"WAV", "WAVEX", "RF64"} and codec in _PCM_BITS:
        return "WAV"
    if container == "AIFF" and codec in _PCM_BITS:
        return "AIFF"
    if container == "FLAC":
        return "FLAC"
    if container == "OGG" and codec == "VORBIS":
        return "OGG"
    raise ValueError(f"Unsupported audio format: {container}/{codec}.")


def stream_info(path: Path, audio: sf.SoundFile) -> StreamInfo:
    """Read native tags and prefer embedded ID3 labels where present."""
    fmt = _format(audio.format, audio.subtype)
    if audio.channels not in (1, 2):
        raise ValueError("Only mono and stereo recordings are supported.")
    codec = "FLAC" if fmt == "FLAC" else audio.subtype
    depth = _PCM_BITS.get(audio.subtype)
    title, artist = audio.title or None, audio.artist or None
    bitrate = None
    if fmt in ("WAV", "AIFF") and depth is not None:
        bitrate = audio.samplerate * audio.channels * depth / 1000
    try:
        meta = _READERS[fmt](path)
        if fmt == "FLAC":
            bits: object = getattr(meta.info, "bits_per_sample", None)
            if isinstance(bits, int) and bits > 0:
                depth = bits
        if bitrate is None:
            bits_per_s: object = getattr(meta.info, "bitrate", None)
            if isinstance(bits_per_s, (float, int)) and bits_per_s > 0:
                bitrate = round(bits_per_s / 1000, 2)
        tags: object = getattr(meta, "tags", None)
        if fmt in ("MP3", "WAV", "AIFF") and isinstance(tags, _TagReader):
            title = str(tags.get("TIT2", "")) or title
            artist = str(tags.get("TPE1", "")) or artist
    except MutagenError:
        pass  # An unreadable metadata block need not prevent decoding.
    return StreamInfo(fmt, codec, depth, bitrate, title, artist)
