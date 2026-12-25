# SPDX-License-Identifier: GPL-3.0-only
"""Small subset of the SoundFile API used by this package and its fixtures."""

from os import PathLike
from types import TracebackType
from typing import BinaryIO, Literal, Self, overload

import numpy as np
from numpy.typing import ArrayLike, NDArray

class SoundFileError(Exception): ...

class SoundFile:
    @overload
    def __init__(self, file: BinaryIO) -> None: ...
    @overload
    def __init__(
        self,
        file: PathLike[str],
        *,
        mode: Literal["w"],
        samplerate: int,
        channels: int,
        format: str,
        subtype: str,
    ) -> None: ...
    def write(self, data: ArrayLike) -> None: ...
    def __len__(self) -> int: ...
    def seekable(self) -> bool: ...
    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...
    @property
    def format(self) -> str: ...
    title: str
    artist: str
    @property
    def subtype(self) -> str: ...
    @property
    def samplerate(self) -> int: ...
    @property
    def channels(self) -> int: ...
    def read(
        self, frames: int = ..., *, dtype: Literal["float32"], always_2d: bool
    ) -> NDArray[np.float32]: ...

def write(
    file: str | PathLike[str] | BinaryIO,
    data: ArrayLike,
    samplerate: int,
    *,
    format: str | None = ...,
    subtype: str | None = ...,
    bitrate_mode: Literal["CONSTANT", "AVERAGE", "VARIABLE"] | None = ...,
    compression_level: float | None = ...,
) -> None: ...
