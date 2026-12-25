# SPDX-License-Identifier: GPL-3.0-only
"""Shared input conversion for the benchmark challengers."""

import numpy as np
from numpy.typing import NDArray
from scipy import signal

from soniccontour import PCMSource


def mono(source: PCMSource, rate: int) -> NDArray[np.float32]:
    samples = source.samples.mean(axis=1, dtype=np.float32)
    return np.ascontiguousarray(
        signal.resample_poly(samples, rate, source.sample_rate_hz), dtype=np.float32
    )
