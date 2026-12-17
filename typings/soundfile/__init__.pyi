# SPDX-License-Identifier: GPL-3.0-only
"""Small subset of the SoundFile API used by this package and its fixtures."""

from os import PathLike
from types import TracebackType
from typing import BinaryIO, Literal, Self

import numpy as np
from numpy.typing import ArrayLike, NDArray

class SoundFileError(Exception): ...

class SoundFile:
    def __init__(self, file: BinaryIO) -> None: ...
    def __enter__(self) -> Self: ...
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None: ...
    @property
    def subtype(self) -> str: ...
    @property
    def samplerate(self) -> int: ...
    @property
    def channels(self) -> int: ...
    def read(self, *, dtype: Literal["float32"], always_2d: bool) -> NDArray[np.float32]: ...

def write(file: str | PathLike[str], data: ArrayLike, samplerate: int) -> None: ...
