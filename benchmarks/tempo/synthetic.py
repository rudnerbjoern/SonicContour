# SPDX-License-Identifier: GPL-3.0-only
"""Independent phase schedules and bounded, on-demand percussion fixtures."""

from itertools import pairwise
from math import ceil, sqrt
from typing import Literal

import numpy as np
from numpy.typing import NDArray

from .annotations import Point, Record, Reference, Span

RATE = 12000
SEED = 417
type Style = Literal[
    "click",
    "kick",
    "subdivision",
    "alternate",
    "syncopated",
    "silence",
    "noise",
    "pause",
    "missing",
    "accent",
    "jitter",
]


class Recipe(Record):
    seed: int
    style: Style
    sample_rate_hz: Literal[12000] = RATE
    version: Literal[1] = 1


def crossings(spans: tuple[Span, ...], division: int = 1) -> tuple[float, ...]:
    """Solve integral(BPM/60) = n/division without resetting phase at cuts."""
    phase = 0.0
    n = 0
    times: list[float] = []
    for span in spans:
        for a, b in pairwise(span.knots()):
            seconds = b.time - a.time
            slope = (b.bpm - a.bpm) / seconds
            end = phase + seconds * (a.bpm + b.bpm) / 120
            # Rationalized quadratic root also covers a zero slope.
            while n / division < end - 1e-12:
                area = 60 * max(0, n / division - phase)
                times.append(a.time + 2 * area / (a.bpm + sqrt(a.bpm**2 + 2 * slope * area)))
                n += 1
            phase = end
    return tuple(times)


def _hold(start: float, end: float, bpm: float, step: bool = False) -> Span:
    return Span(
        kind="step" if step else "stable", start_s=start, end_s=end, bpm=bpm, exhaustive=True
    )


def fixtures(smoke: bool) -> list[tuple[Reference, Recipe]]:
    cases: list[tuple[Reference, Recipe]] = []

    def add(
        group: str,
        spans: tuple[Span, ...],
        style: Style = "kick",
        *,
        ambiguous: bool = False,
        quick: bool = False,
    ) -> None:
        index = len(cases)
        rate = spans[0].bpm
        changing = any(s.kind in ("ramp", "step") for s in spans)
        beats = crossings(spans)
        if style == "jitter":
            rng = np.random.default_rng(SEED + index)
            beats = tuple(t + float(rng.uniform(-0.018, 0.018)) if t else t for t in beats)
        item = f"s{index:03}"
        cases.append(
            (
                Reference(
                    item=item,
                    family=item,
                    split="synthetic",
                    genre=group,
                    source="generated",
                    provenance="phase-v1",
                    method="analytic",
                    duration_s=spans[-1].end_s,
                    status="unmetered" if not rate else "ambiguous" if ambiguous else "clear",
                    stability="unknown" if not rate else "changing" if changing else "steady",
                    primary=None if changing or ambiguous else rate,
                    acceptable=(rate, rate * 2) if ambiguous and rate else (),
                    beats=beats,
                    spans=spans,
                ),
                Recipe(seed=SEED + index, style=style),
            )
        )
        if quick:
            selected.add(item)

    selected: set[str] = set()
    for bpm in (
        48,
        60,
        64.9,
        65,
        65.1,
        72,
        87,
        90.25,
        100,
        115.7,
        120,
        128,
        135.5,
        150,
        174,
        190,
        195,
        195.9,
        196,
        200,
        249.9,
        250,
        255,
    ):
        for style in ("click", "kick"):
            add("pulse", (_hold(0, 32, bpm),), style, quick=bpm == 128 and style == "click")
    for bpm in (87, 100, 116, 140, 174):
        for style in ("subdivision", "alternate", "syncopated"):
            ambiguity = style == "subdivision" and bpm in (87, 100)
            add(
                "meter",
                (_hold(0, 36, bpm),),
                style,
                ambiguous=ambiguity,
                quick=ambiguity and bpm == 87,
            )
    for a, b in ((100, 130), (150, 110), (87, 174), (174, 87), (120, 80), (100, 150)):
        add("step", (_hold(0, 18, a), _hold(18, 38, b, True)), quick=a == 100 and b == 130)
    for percent in (2, 3, 4.9, 5, 5.1, 7, 10):
        for length in (2, 4, 6, 7.9, 8, 8.1, 10, 15, 30):
            end = 18 + length
            add(
                "threshold",
                (
                    _hold(0, 18, 120),
                    _hold(18, end, 120 + 1.2 * percent, True),
                    _hold(end, end + 18, 120, True),
                ),
                quick=percent == 5 and length == 8,
            )
    for a, b in ((90, 150), (150, 90)):
        for length in (14.9, 15, 15.1, 30, 45):
            for curved in (False, True):
                end = 18 + length
                # A piecewise linear approximation of quadratic motion, integrated exactly.
                points = (
                    tuple(
                        Point(time=18 + length * i / 12, bpm=a + (b - a) * (i / 12) ** 2)
                        for i in range(1, 12)
                    )
                    if curved
                    else ()
                )
                spans = (
                    _hold(0, 18, a),
                    Span(
                        kind="ramp",
                        start_s=18,
                        end_s=end,
                        bpm=a,
                        end_bpm=b,
                        points=points,
                        exhaustive=True,
                    ),
                    _hold(end, end + 18, b),
                )
                if length == 45:
                    spans += (_hold(end + 18, end + 36, 120, True),)
                add("ramp", spans, quick=length == 30 and curved and a == 90)
    for style in ("noise", "silence"):
        add("control", (Span(kind="gap", start_s=0, end_s=32, exhaustive=True),), style, quick=True)
    for style in ("pause", "missing", "accent", "jitter"):
        add("control", (_hold(0, 40, 120),), style, quick=style == "jitter")
    # Isolate the recording-length gate while keeping motion fixed at 15 seconds.
    for duration in (29.9, 30, 30.1):
        add(
            "ramp",
            (
                _hold(0, 7.5, 90),
                Span(kind="ramp", start_s=7.5, end_s=22.5, bpm=90, end_bpm=135, exhaustive=True),
                _hold(22.5, duration, 135),
            ),
        )
    return [(ref, recipe) for ref, recipe in cases if not smoke or ref.item in selected]


def render(ref: Reference, recipe: Recipe) -> NDArray[np.float32]:
    """Render mono float32 at the nearest sample, with a 40 ms percussive tail."""
    size = round(ref.duration_s * RATE)
    pcm = np.zeros((size, 1), dtype=np.float32)
    style = recipe.style
    rng = np.random.default_rng(recipe.seed)
    if style == "noise":
        return rng.standard_normal((size, 1), dtype=np.float32) * np.float32(0.04)
    if style == "silence":
        return pcm
    t = np.arange(ceil(0.04 * RATE)) / RATE
    pulse = np.exp(-90 * t) * (
        0.65 * np.cos(2 * np.pi * 90 * t) + 0.05 * rng.standard_normal(len(t))
    )
    pulse[0] = 0.95
    if style == "click":
        pulse[1:] = 0
    times = ref.beats
    pattern = (1.0,)
    if style in ("subdivision", "syncopated"):
        times = crossings(ref.spans, 2)
        pattern = (1, 0.9) if style == "subdivision" else (1, 0.5, 0.9, 0.42, 0.3, 0.85, 0.85, 0.45)
    if style == "alternate":
        pattern = (1, 0.3)
    for i, time in enumerate(times):
        if (style == "pause" and 17 <= time < 23) or (style == "missing" and i % 7 == 3):
            continue
        gain = 0.2 if style == "accent" and time >= 20 and i % 2 else pattern[i % len(pattern)]
        start = round(time * RATE)
        window = pcm[start : start + len(pulse), 0]
        window[:] = gain * pulse[: len(window)]
    return pcm
