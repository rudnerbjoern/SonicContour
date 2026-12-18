# SPDX-License-Identifier: GPL-3.0-only
"""Print a generated-only calibration benchmark as JSON. No listening scores are inferred."""

import json
import platform
from collections.abc import Iterator
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

import numpy as np
import soundfile as sf
from numpy.typing import NDArray

from examples.benchmark import peak_mib
from examples.calibration_metrics import compare, timing
from examples.generate_demo import SAMPLE_RATE, bass_break
from soniccontour import Settings, lighting, prepare
from soniccontour._experiment import FRACTIONS, Variant, score

type Signal = NDArray[np.float64]
type Mark = tuple[str, float, float]
_GAIN_DB = (0, -3, -6)
_TARGET_LUFS = -14.0  # Fixed demonstration target, independent of calibration or review data.
_MARGIN = 0.2


def _cases() -> Iterator[tuple[str, Signal, list[Mark]]]:
    """Independent sample schedules in seconds at 120 BPM. Keep source peaks below 1."""
    t = np.arange(38 * SAMPLE_RATE) / SAMPLE_RATE
    tone = np.sin(2 * np.pi * 440 * t)

    def pulses(period: float) -> Signal:
        return np.exp(-50 * (t % period)) * np.sin(2 * np.pi * 2000 * t)

    bass = np.sin(2 * np.pi * 78 * t) * (0.58 + 0.19 * np.sin(2 * np.pi * 4 * t))
    dense = bass + 0.2 * pulses(0.125)
    sparse = bass + 0.2 * pulses(0.5)
    ten = 10 * SAMPLE_RATE
    yield "sparse", sparse[:ten], []
    yield "dense", dense[:ten], []
    stereo = np.column_stack((dense[:ten], 0.9 * dense[:ten]))
    for db in _GAIN_DB:
        yield f"gain_{db}", stereo * 10 ** (db / 20), []
    yield "inverted", np.column_stack((dense[:ten], -dense[:ten])), []
    yield "bass_cut", bass_break(), [("step", 8.17, 8.17), ("step", 10.17, 10.17)]
    burst = dense * np.where((t >= 4) & (t < 6), 1, 0.07)
    yield "four_beats", burst[:ten], [("step", 4, 4), ("step", 6, 6)]
    # A quiet six-second lead-in, 22-second build in dB, plateau and hard cut.
    envelope = 10 ** (-1.2 * (1 - np.clip((t - 6) / 22, 0, 1)))
    yield (
        "build_drop",
        dense * np.where(t < 32, envelope, 0.06),
        [("ramp", 6, 28), ("step", 32, 32)],
    )
    peak = 0.8 * np.tanh(3 * np.sin(2 * np.pi * 65 * t) + 0.4 * tone + 3 * pulses(0.125))
    yield "plateau", peak[:ten], []
    yield "tone", 0.6 * tone[:ten], []
    yield "quiet", 0.001 * dense[:ten], []
    yield "silence", np.zeros(SAMPLE_RATE), []
    yield "short", dense[: SAMPLE_RATE // 5], []


def _variants() -> dict[str, Variant]:
    # The synthetic sweep includes every fraction. Listener data choose the actual challenger.
    return {
        f"{round(100 * fraction)}/{cue}": Variant(
            target_lufs=_TARGET_LUFS,
            fraction=fraction,
            onset=cue in ("onset", "all"),
            kick=cue in ("kick", "all"),
            bass=cue in ("bass", "all"),
        )
        for fraction in FRACTIONS
        for cue in ("base", "onset", "kick", "bass", "all")
    }


def _trial(
    path: Path, marks: list[Mark], variants: dict[str, Variant]
) -> tuple[dict[str, object], dict[str, float], list[float], list[float]]:
    settings = Settings.model_validate({"bpm": 120})
    prepared = prepare(path, settings)
    control = prepared.analyze()
    rows: dict[str, object] = {}
    levels: dict[str, float] = {}
    scoring: list[float] = []
    comparison: list[float] = []
    for name, variant in variants.items():
        start = perf_counter()
        track, details = score(prepared, settings, variant)
        measured = perf_counter()
        report = compare(control, track, _MARGIN)
        end = perf_counter()
        if name == "0/base":
            if track.to_json() != control.to_json() or lighting(track) != lighting(control):
                raise ValueError(f"Zero-adjustment mismatch for {path.name}")
        else:
            scoring.append((measured - start) * 1000)
            comparison.append((end - measured) * 1000)
        if not report["detector_identical"]:
            raise ValueError(f"Detector mismatch for {path.name} with {name}")
        levels[name] = track.energy.global_level
        row: dict[str, object] = {
            "global": track.energy.global_level,
            "min": track.energy.minimum,
            "max": track.energy.maximum,
            "diagnostics": details,
            "stages": report["candidate"],
            "detector_identical": report["detector_identical"],
            "lighting_identical": report["lighting_identical"],
            "trends_changed": report["trends_changed"],
            "added": len(report["added"]),
            "lost": len(report["lost"]),
            "shifted": len(report["shifted"]),
        }
        if marks:
            row["visible_timing"] = timing(track, _MARGIN, marks, [(0, track.file.duration_s)])
        rows[name] = row
    return (
        {
            "duration_s": control.file.duration_s,
            "lufs": control.file.integrated_lufs,
            "reference": marks,
            "control_exact": True,
            "events": [[e.kind, e.start_s, e.end_s] for e in control.energy.changes],
            "trials": rows,
        },
        levels,
        scoring,
        comparison,
    )


def benchmark() -> dict[str, object]:
    """Score each MP3 against its own decoded control and summarize global gain spread."""
    variants = _variants()
    cases: dict[str, object] = {}
    gains: dict[str, dict[str, float]] = {}
    scoring: list[float] = []
    comparison: list[float] = []
    with TemporaryDirectory() as folder:
        for name, samples, marks in _cases():
            path = Path(folder) / (name + ".mp3")
            sf.write(path, samples, SAMPLE_RATE)
            cases[name], levels, score_times, comparison_times = _trial(path, marks, variants)
            if name.startswith("gain_"):
                gains[name] = levels
            scoring.extend(score_times)
            comparison.extend(comparison_times)
    spread: dict[str, float] = {}
    for key in variants:
        values = [row[key] for row in gains.values()]
        spread[key] = round(max(values) - min(values), 3)
    return {
        "platform": platform.system(),
        "python": platform.python_version(),
        "sample_rate": SAMPLE_RATE,
        "bpm": 120,
        "hysteresis": _MARGIN,
        "target_lufs": _TARGET_LUFS,
        "variants": {name: v.model_dump() for name, v in variants.items()},
        "gain_spread": spread,
        "score_ms": round(median(scoring), 3),
        "compare_ms": round(median(comparison), 3),
        "peak_mib": peak_mib(),
        "cases": cases,
    }


if __name__ == "__main__":
    print(json.dumps(benchmark(), allow_nan=False, indent=2))
