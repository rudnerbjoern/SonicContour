# SPDX-License-Identifier: GPL-3.0-only
"""Optional lighting interface. Defer the control models until first use."""

from typing import TYPE_CHECKING

from .models import Track

if TYPE_CHECKING:
    from ._lighting import LightingChange as LightingChange
    from ._lighting import LightingEnergy as LightingEnergy
    from ._lighting import LightingPoint as LightingPoint
    from ._lighting import LightingState as LightingState
    from ._lighting import LightingTrack as LightingTrack
    from ._lighting import LightingTrend as LightingTrend


def __getattr__(name: str) -> object:
    """Keep the original module imports available for saved control types."""
    if name in {
        "LightingChange",
        "LightingEnergy",
        "LightingPoint",
        "LightingState",
        "LightingTrack",
        "LightingTrend",
        "Stage",
        "Percentage",
    }:
        from . import _lighting

        return getattr(_lighting, name)
    raise AttributeError(name)


def lighting(track: Track, *, hysteresis: float = 0.2) -> "LightingTrack":
    """Build a seek-safe, whole-number lighting view without decoding the recording.

    Parameters
    ----------
    track : Track
        Full-precision analysis from analyze or Track.from_json.
    hysteresis : float, optional
        Extra margin in levels around each half-step, in [0, 0.5).
        A margin of 0.2 switches 6 to 7 at 6.7 and 7 to 6 at 6.3.

    Returns
    -------
    LightingTrack
        Precomputed controls and nonzero changes with the source timing.

    Raises
    ------
    ValueError
        If the margin is nonfinite or outside the supported range.

    Examples
    --------
    >>> controls = lighting(track, hysteresis=0.2)
    >>> level = controls.at(5.0).level
    """
    from ._lighting import build_controls

    return build_controls(track, hysteresis=hysteresis)
