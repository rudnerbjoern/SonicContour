# SPDX-License-Identifier: GPL-3.0-only
"""Internal, in-memory energy trials. Production settings and caches never select one."""

from dataclasses import replace
from math import isfinite

import numpy as np
from pydantic import Field, StrictBool, StrictFloat, field_validator

from .analyzer import PreparedTrack
from .audio import AudioArray, FeatureArray
from .energy import WindowTerms, feature_columns, window_terms
from .models import AudioFile, Model, Settings, Track

_BOOST = 1.10
FRACTIONS = (0.0, 0.25, 0.30, 0.35)


class Variant(Model):
    """Fixed calibration target in LUFS, correction fraction and 10% weight boosts."""

    target_lufs: StrictFloat = Field(ge=-100, le=10)
    fraction: StrictFloat = 0.0
    onset: StrictBool = False
    kick: StrictBool = False
    bass: StrictBool = False

    @field_validator("fraction")
    @classmethod
    def _trial_fraction(cls, value: float) -> float:
        if value not in FRACTIONS:
            raise ValueError(f"Expected a compensation fraction in {FRACTIONS}")
        return value

    def gain_db(self, measured: float | None) -> float:
        """A single dB offset for every nonsilent window in the recording."""
        if measured is None or not isfinite(measured):
            return 0.0
        return self.fraction * (self.target_lufs - measured)


def _adjust(terms: WindowTerms, variant: Variant, gain_db: float) -> WindowTerms:
    # Preserve the log floor on silent windows. Scaling the existing weighted
    # low-band terms keeps their spectral reference points unchanged.
    return replace(
        terms.with_gain(gain_db),
        onset=terms.onset * _BOOST if variant.onset else terms.onset,
        kick=terms.kick * _BOOST if variant.kick else terms.kick,
        sub=terms.sub * _BOOST if variant.bass else terms.sub,
        bass=terms.bass * _BOOST if variant.bass else terms.bass,
    )


def score(
    prepared: PreparedTrack, settings: Settings, variant: Variant
) -> tuple[Track, dict[str, float]]:
    """Compare a candidate on a prepared track without audio or cache file access.

    Diagnostics report gain in dB, fractions of short/long windows at the
    activity and absolute score limits, and event counts after projection.
    """
    diagnostics: dict[str, float] = {}

    def rescore(
        info: AudioFile,
        power: AudioArray,
        onset: FeatureArray,
        chroma: FeatureArray,
        frames: FeatureArray,
    ) -> tuple[FeatureArray, FeatureArray]:
        gain_db = variant.gain_db(info.integrated_lufs)
        diagnostics["gain_db"] = gain_db
        columns = feature_columns(power, onset, chroma)

        def trial(key: str, width: FeatureArray) -> FeatureArray:
            terms = window_terms(columns, width)
            original = terms.activity()
            levels, activity = _adjust(terms, variant, gain_db).score()
            diagnostics[key + "_activity_ceiling"] = float(np.mean(original >= 100))
            diagnostics[key + "_new_activity_ceiling"] = float(
                np.mean((original < 100) & (activity >= 100))
            )
            calibrated = levels + 0.7 * np.maximum(0.0, levels - 6.0)
            diagnostics[key + "_score_ceiling"] = float(np.mean(calibrated >= 10))
            diagnostics[key + "_score_floor"] = float(np.mean(calibrated <= 1))
            return levels

        return trial("short", frames), trial("long", frames * 4)

    # Keep the experiment's scoring hook off the public PreparedTrack API.
    track = prepared._analyze(settings, rescore=rescore)  # pyright: ignore[reportPrivateUsage]
    changes = track.energy.changes
    diagnostics["collapsed_events"] = float(sum(c.delta == 0 for c in changes))
    diagnostics["reversed_events"] = float(
        sum(c.delta < 0 if c.direction == "up" else c.delta > 0 for c in changes)
    )
    return track, diagnostics
