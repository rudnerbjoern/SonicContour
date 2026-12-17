# SPDX-License-Identifier: GPL-3.0-only
"""Subset of pyloudnorm's meter interface used by the decoder."""

import numpy as np
from numpy.typing import NDArray

class Meter:
    def __init__(self, rate: int) -> None: ...
    def integrated_loudness(self, data: NDArray[np.float32]) -> float: ...
