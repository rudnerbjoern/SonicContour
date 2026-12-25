# SPDX-License-Identifier: GPL-3.0-only
"""Offline music analysis and playback queries."""

from typing import TYPE_CHECKING

from ._device import shutdown, warmup
from .analyzer import PreparedTrack, analyze, analyze_pcm, prepare, prepare_pcm
from .batch import (
    BatchReport,
    BatchResult,
    IntegritySummary,
    analyze_batch,
    analyze_pcm_batch,
    summarize_integrity,
)
from .lighting import lighting
from .models import (
    Change,
    EnergyTrend,
    Integrity,
    IntegrityIssue,
    Settings,
    State,
    TempoPoint,
    TempoRamp,
    Track,
    TrackSummary,
)
from .pcm import PCMSource

if TYPE_CHECKING:
    from .lighting import LightingChange, LightingState, LightingTrack, LightingTrend


def __getattr__(name: str) -> object:
    """Resolve the legacy lighting type exports only on demand."""
    if name in {"LightingChange", "LightingState", "LightingTrack", "LightingTrend"}:
        from . import _lighting

        return getattr(_lighting, name)
    raise AttributeError(name)


__all__ = [
    "PCMSource",
    "analyze_pcm",
    "prepare_pcm",
    "analyze_pcm_batch",
    "warmup",
    "shutdown",
    "BatchResult",
    "BatchReport",
    "IntegritySummary",
    "summarize_integrity",
    "analyze_batch",
    "Change",
    "EnergyTrend",
    "Integrity",
    "IntegrityIssue",
    "LightingTrend",
    "TempoPoint",
    "TempoRamp",
    "Settings",
    "State",
    "Track",
    "TrackSummary",
    "PreparedTrack",
    "prepare",
    "analyze",
    "LightingTrack",
    "LightingState",
    "LightingChange",
    "lighting",
]
