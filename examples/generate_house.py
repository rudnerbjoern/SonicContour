# SPDX-License-Identifier: GPL-3.0-only
"""Render an original 32-bar instrumental house demo from oscillators and seeded noise."""

import argparse
from functools import lru_cache
from pathlib import Path

import numpy as np
import soundfile as sf
from mutagen.id3 import ID3, TIT2, TPE1, ID3NoHeaderError
from numpy.typing import NDArray

type Signal = NDArray[np.float64]
TITLE = "Neon Tides"
BPM = 128
RATE = 48_000
BEAT = 60 / BPM
BARS = 32
# Score annotations, independent of the analyzer's estimates.
SECTIONS = (("Intro", 0), ("Chorus", 4), ("Build-up", 12), ("Drop", 20), ("Outro", 28))

# Bass roots and upper voicings in MIDI notes. Am9, Fmaj7, Dm9, Em7.
_CHORDS = (
    (33, (57, 60, 64, 71)),
    (29, (53, 57, 60, 64)),
    (38, (53, 57, 60, 64)),
    (40, (55, 59, 62, 64)),
)
# The hook anticipates the downbeat at the end of each two-bar phrase.
_HOOK = (
    ((0, 76), (0.75, 72), (1.5, 69), (2.5, 72), (3.25, 76)),
    ((0.5, 77), (1.25, 76), (2, 72), (3.5, 69)),
    ((0, 74), (0.75, 72), (1.5, 69), (2.75, 65), (3.5, 69)),
    ((0.5, 71), (1, 74), (1.75, 71), (2.5, 67), (3.5, 71)),
)
_TAU = 2 * np.pi


def _time(seconds: float) -> Signal:
    return np.arange(round(seconds * RATE), dtype=np.float64) / RATE


def _noise(t: Signal, seed: int, low: int, high: int) -> Signal:
    """Band-limit noise before applying the drum or sweep envelope."""
    samples = np.random.default_rng(seed).standard_normal(len(t))
    bins = np.fft.rfftfreq(len(t), 1 / RATE)
    band = np.fft.rfft(samples) * ((bins > low) & (bins < high))
    return np.fft.irfft(band, n=len(t))


@lru_cache(maxsize=96)
def _voice(note: int, kind: str) -> Signal:
    """Synthesize one reusable, click-free note of the specified instrument."""
    length = {"bass": 0.227, "keys": 0.52, "pluck": 0.39, "pad": 2.12, "lead": 0.44}[kind]
    t = _time(length)
    phase = _TAU * 440 * 2 ** ((note - 69) / 12) * t
    attack, decay = 0.004, 7.5
    if kind == "bass":
        attack, decay = 0.006, 3.2
        tone = np.tanh(1.7 * np.sin(phase) + 0.47 * np.sin(phase * 2) + 0.22 * np.sin(phase * 3))
    elif kind == "keys":
        # Electric piano attack gives way to a softer fundamental.
        tone = np.sin(phase + 2.2 * np.sin(phase * 2.006) * np.exp(-19 * t))
        tone += 0.32 * np.sin(phase * 2) + 0.2 * np.sin(phase * 3.004)
    elif kind == "pluck":
        tone = np.sin(phase + 1.4 * np.sin(phase * 2) * np.exp(-14 * t))
        tone += 0.43 * np.sin(phase * 1.004) + 0.28 * np.sin(phase * 2.01)
    else:
        attack, decay = (0.18, 0.4) if kind == "pad" else (0.009, 4.8)
        tone = np.zeros_like(t)
        for detune in (0.995, 1.003):
            for partial in range(1, 6 if kind == "pad" else 11):
                tone += 0.5 * np.sin(phase * detune * partial) / partial
    fade = 0.28 if kind == "pad" else 0.042
    envelope = (1 - np.exp(-t / attack)) * np.exp(-t * decay)
    return tone * envelope * np.minimum(1, (length - t) / fade)


def _kit() -> dict[str, Signal]:
    t = _time(0.44)
    # Pitch envelope descends rapidly into a 54 Hz kick body.
    kick = np.sin(_TAU * (54 * t + 3.8 * (1 - np.exp(-53 * t))))
    kick = np.tanh(1.8 * kick) * np.exp(-8.8 * t) + 0.32 * _noise(t, 3, 1400, 8500) * np.exp(
        -450 * t
    )
    clap = _noise(t, 4, 850, 8800)
    bursts = sum(np.exp(-260 * np.abs(t - offset)) for offset in (0.004, 0.015, 0.026))
    clap *= bursts + 0.46 * np.exp(-16 * t)
    snare = 0.52 * np.sin(_TAU * (182 * t + 0.7 * (1 - np.exp(-80 * t)))) * np.exp(-25 * t)
    snare += _noise(t, 5, 600, 11000) * np.exp(-23 * t)
    hat = _noise(t, 6, 6300, 15500)
    edge = np.minimum(1, t * 1900) * np.minimum(1, (0.44 - t) * 55)
    return {
        "kick": kick * edge,
        "clap": clap * edge,
        "snare": snare * edge,
        "open": hat * np.exp(-16 * t) * edge,
        "tick": hat * np.exp(-72 * t) * edge,
    }


def _add(bus: Signal, beat: float, voice: Signal, gain: float, pan: float = 0) -> None:
    start = round(beat * BEAT * RATE)
    part = bus[start : start + len(voice)]
    mono = voice[: len(part)] * gain
    part[:, 0] += mono * (1 - pan)
    part[:, 1] += mono * (1 + pan)


def _drums(bus: Signal) -> None:
    kit = _kit()
    for beat in range(BARS * 4):
        bar = beat // 4
        if 12 <= bar < 20:
            # A quiet first phrase, then eighths, sixteenths and a short roll.
            if 52 <= beat < 79:
                # Reintroduce a muted low pulse as the snare subdivisions accelerate.
                progress = (beat - 52) / 26
                if beat < 78:
                    _add(bus, beat, kit["kick"], 0.035 + 0.38 * progress**1.5)
                hits = 1 if beat < 60 else 2 if beat < 72 else 4 if beat < 77 else 8
                for i in range(hits):
                    level = 0.055 + 0.24 * ((beat - 52) / 27) ** 2
                    _add(bus, beat + i / hits, kit["snare"], level * (1 if i == 0 else 0.7))
            continue
        if beat >= 126 or beat in (15, 47, 111):
            continue
        gain = 0.43 if bar < 4 else 0.8 if bar < 20 else 1.04 if bar < 28 else 0.56
        _add(bus, beat, kit["kick"], gain)
        if beat % 2 and bar >= 2:
            _add(bus, beat + 0.012, kit["clap"], 0.45 * gain, -0.09)
            _add(bus, beat, kit["snare"], 0.19 * gain, 0.08)
        if 1 <= bar < 31:
            _add(bus, beat + 0.5, kit["open"], 0.28 * gain, 0.22)
            _add(bus, beat + 0.78, kit["tick"], 0.17 * gain, -0.45)
        if 20 <= bar < 28:
            _add(bus, beat + 0.28, kit["tick"], 0.14, 0.46)
            _add(bus, beat, kit["tick"], 0.10, -0.25)
    for beat in (15, 47, 111):
        for i in range(3):
            _add(bus, beat + i * 0.25, kit["snare"], 0.14 + 0.07 * i, 0.25 * (i - 1))
    crash_t = _time(1.8)
    for beat in (16, 48, 80, 112):
        for side in (-1, 1):
            crash = _noise(crash_t, 10 + side, 3900, 14700) * np.exp(-3.8 * crash_t)
            _add(bus, beat, crash, 0.13 if beat == 80 else 0.065, side * 0.8)


def _music(bus: Signal) -> None:
    for bar in range(BARS):
        start = bar * 4
        chord = bar % 4 if bar < 31 else 0
        _, notes = _CHORDS[chord]
        chorus, build, drop = 4 <= bar < 12, 12 <= bar < 20, 20 <= bar < 28
        for i, note in enumerate(notes):
            pan = (i - 1.5) * 0.32
            pad = 0.075 if chorus or drop else 0.055 if build else 0.038
            _add(bus, start, _voice(note, "pad"), pad, pan)
            if build:
                _add(bus, start + i * 0.5, _voice(note + 12, "pluck"), 0.075, -pan)
            if bar < 2 or bar >= 30 or build:
                continue
            for offset, strength in ((0.5, 1), (1.25, 0.6), (2.5, 0.95), (3.5, 0.74)):
                gain = 0.14 if drop else 0.095 if chorus else 0.045
                _add(bus, start + offset, _voice(note, "keys"), gain * strength, pan)
        if chorus or drop:
            for offset, note in _HOOK[chord]:
                if offset >= 3 and bar in (11, 27):
                    continue
                _add(bus, start + offset, _voice(note, "pluck"), 0.18 if drop else 0.145)
                if drop:
                    _add(bus, start + offset, _voice(note, "lead"), 0.26, -0.12)
                    _add(bus, start + offset, _voice(note - 12, "lead"), 0.18, 0.16)
        elif bar in (2, 3, 28, 29):
            for offset, note in _HOOK[chord][:2]:
                _add(bus, start + offset, _voice(note, "pluck"), 0.085)
        if 16 <= bar < 20:
            for i in range(8):
                if bar == 19 and i >= 6:
                    break
                note = notes[(i + 1) % 4] + 12
                _add(bus, start + i * 0.5, _voice(note, "lead"), 0.065 + 0.035 * (bar - 16))

    # Stereo dotted-eighth echoes. A dry beat before the drop clears their tails.
    delay = round(0.75 * BEAT * RATE)
    for channel in (0, 1):
        for repeat in range(3, 0, -1):
            lag = delay * repeat + 720 * channel
            bus[lag:, channel] += bus[:-lag, channel] * (0.33**repeat)


def _bass_and_ducking(bus: Signal) -> None:
    """Add bass after the stereo delay to keep the low end centered."""
    for bar in range(BARS):
        start = bar * 4
        root = _CHORDS[bar % 4][0]
        chorus, build, drop = 4 <= bar < 12, 12 <= bar < 20, 20 <= bar < 28
        if build:
            # One quiet bar of space, then a rising offbeat bass ostinato.
            for beat in range(4):
                position = start + beat
                if 52 <= position < 78:
                    amount = (position - 52) / 26
                    _add(bus, position + 0.5, _voice(root, "bass"), 0.025 + 0.31 * amount)
        if chorus or drop or 28 <= bar < 30:
            for beat in range(4):
                if beat == 3 and bar in (11, 27):
                    continue
                gain = 0.51 if drop else 0.34 if chorus else 0.18
                _add(bus, start + beat + 0.5, _voice(root, "bass"), gain)
                if drop and beat in (0, 2):
                    _add(bus, start + beat + 0.25, _voice(root + 12, "bass"), 0.14)
                if beat == 3:
                    _add(bus, start + 3.78, _voice(root + 12, "bass"), gain * 0.35)
    # Duck the melodic bus on each kick and release into the offbeat bass.
    t = _time(BEAT)
    # Smooth the gain reduction over 8 ms to avoid clicks in held notes.
    duck = 1 - 0.84 * np.exp(-13 * t) * (1 - np.exp(-t / 0.002))
    duck[-384:] = np.linspace(duck[-384], 1, 384)
    for beat in (*range(48), *range(80, 126)):
        start = round(beat * BEAT * RATE)
        bus[start : start + len(t)] *= duck[:, None]


def _build_up(bus: Signal) -> None:
    """Open stereo noise and a pitched riser over the last four build bars."""
    t = _time(15 * BEAT)
    x = t / t[-1]
    envelope = x**2 * np.minimum(1, (t[-1] - t) / 0.012)
    whistle = np.sin(_TAU * 220 * t * (1 + x * 0.5))
    for side in (-1, 1):
        noise = _noise(t, 30 + side, 1800, 11200)
        _add(bus, 64, (0.16 * noise + 0.035 * whistle) * envelope, 1, side)
    # Leave a beat of space before the full kit returns in bar 21.
    end = round(80 * BEAT * RATE)
    silence = round(BEAT * RATE)
    bus[end - silence : end] *= np.exp(-26 * _time(BEAT))[:, None]


def write_house(path: Path) -> None:
    """Render Neon Tides as a tagged stereo MP3.

    Parameters
    ----------
    path : Path
        New MP3 file. The 60-second arrangement uses 128 beats per minute.

    Raises
    ------
    FileExistsError
        If the output path is already in use.

    Examples
    --------
    >>> write_house(Path("demo.mp3"))
    """
    mix = np.zeros((round(BARS * 4 * BEAT * RATE), 2), dtype=np.float64)
    _music(mix)
    _bass_and_ducking(mix)
    _drums(mix)
    _build_up(mix)
    # Soft saturation followed by headroom for MP3 reconstruction.
    mix = 0.81 * np.tanh(1.48 * mix)
    mix[-2 * RATE :] *= np.linspace(1, 0, 2 * RATE)[:, None]
    with path.open("xb") as target:
        sf.write(target, mix, RATE, format="MP3", bitrate_mode="VARIABLE", compression_level=0.18)
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.add(TIT2(text=[TITLE]))
    tags.add(TPE1(text=["SonicContour"]))
    tags.save(path)


def main() -> None:
    """Render a fresh copy from the project root."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != ".mp3":
        parser.error("Choose a new .mp3 filename.")
    write_house(args.output)


if __name__ == "__main__":
    main()
