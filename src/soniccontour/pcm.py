# SPDX-License-Identifier: GPL-3.0-only
"""Borrow native-rate PCM without depending on an audio decoder."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import Field

from .models import AudioFormat, Model

if TYPE_CHECKING:
    from multiprocessing.shared_memory import SharedMemory

    from .audio import AudioArray


class Metadata(Model):
    name: str = Field(min_length=1)
    sample_rate_hz: int = Field(strict=True, ge=8000, le=768000)
    title: str | None
    artist: str | None
    format: AudioFormat | None
    codec: str | None
    bit_depth: int | None = Field(strict=True, gt=0)
    bitrate_kbps: float | None = Field(strict=True, gt=0)


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class PCMSource:
    """Borrow one recording. Validation runs when analysis starts.

    Parameters
    ----------
    samples : numpy.ndarray
        Finite native float32 samples shaped (frames, 1 or 2), full scale 1.
        Magnitudes above 1e12 exceed the supported spectral power range.
        Keep the array and its backing memory stable throughout analysis.
    sample_rate_hz : int
        Original sample rate in Hz (8000 to 768000).
    name : str
        Descriptive filename or identifier, never opened.
    title, artist : str or None
        Optional descriptive tags.
    format : {"MP3", "WAV", "AIFF", "FLAC", "OGG"} or None
        Container if represented by the result schema. Otherwise omit.
    codec : str or None
        Original encoding, including external codecs.
    bit_depth : int or None
        Positive source bits per sample.
    bitrate_kbps : float or None
        Positive source bitrate in decimal kilobits per second.
    shared_memory : multiprocessing.shared_memory.SharedMemory or None
        Caller-owned open mapping containing the C-contiguous array. Offsets
        are allowed. The caller remains responsible for close and unlink.

    Examples
    --------
    >>> source = PCMSource(samples, 44100, name="song.m4a", codec="AAC")
    """

    samples: AudioArray
    sample_rate_hz: int
    name: str = "pcm"
    title: str | None = None
    artist: str | None = None
    format: AudioFormat | None = None
    codec: str | None = None
    bit_depth: int | None = None
    bitrate_kbps: float | None = None
    shared_memory: SharedMemory | None = None


def _matches(value: object, kind: type) -> bool:
    return isinstance(value, kind)


def require_pcm(value: object) -> PCMSource:
    if not isinstance(value, PCMSource):
        raise ValueError("Expected a PCMSource.")
    return value


def label(source: PCMSource) -> Path:
    name = source.name
    return Path(name if _matches(name, str) and name else "pcm")


def metadata_for(source: PCMSource) -> Metadata:
    return Metadata.model_validate({key: getattr(source, key) for key in Metadata.model_fields})


def sample_view(source: PCMSource) -> AudioArray:
    import numpy as np

    data = source.samples
    if (
        not _matches(data, np.ndarray)
        or isinstance(data, np.ma.MaskedArray)
        or data.dtype != np.float32
    ):
        raise ValueError("PCM samples must be a float32 NumPy array.")
    if data.ndim != 2 or not len(data) or data.shape[1] not in (1, 2):
        raise ValueError("Expected PCM shape (positive frames, 1 or 2 channels).")
    view = np.asarray(data).view()
    view.flags.writeable = False
    return view


def shared_offset(source: PCMSource, data: AudioArray) -> int:
    from multiprocessing.shared_memory import SharedMemory

    import numpy as np

    block = source.shared_memory
    if block is None:
        return 0
    if not _matches(block, SharedMemory) or block.buf is None:
        raise ValueError("Expected an open SharedMemory block.")
    start = np.frombuffer(block.buf, dtype=np.uint8).ctypes.data
    offset = data.ctypes.data - start
    if not data.flags.c_contiguous or not 0 <= offset <= block.size - data.nbytes:
        raise ValueError("Expected contiguous samples inside shared_memory.")
    return offset


class Reference(Model):
    block: str
    frames: int = Field(gt=0)
    channels: int = Field(ge=1, le=2)
    offset: int = Field(ge=0)
    metadata: Metadata
