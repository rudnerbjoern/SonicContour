# SPDX-License-Identifier: GPL-3.0-only
"""Generate a tagged recording with a known four-beat bass break."""

import argparse
from pathlib import Path

import numpy as np
import soundfile as sf
from mutagen.id3 import ID3, TIT2, TPE1, ID3NoHeaderError
from numpy.typing import NDArray

SAMPLE_RATE = 12_000


def bass_break(beats: int = 4) -> NDArray[np.float64]:
    """Synthesize a 22-second test signal at 120 BPM.

    Parameters
    ----------
    beats : int
        Number of half-second beats without bass, starting at 8.17 seconds.

    Returns
    -------
    numpy.ndarray
        A single channel of floating-point samples at 12 kHz.
    """
    t = np.arange(22 * SAMPLE_RATE) / SAMPLE_RATE
    bass = np.where((t >= 8.17) & (t < 8.17 + beats * 0.5), 0, 0.22)
    return (
        0.06 * np.sin(2 * np.pi * 440 * t)
        + bass * np.sin(2 * np.pi * 75 * t)
        + 0.09 * np.exp(-30 * (t % 0.5)) * np.sin(2 * np.pi * 1000 * t)
    )


def write_demo(path: Path) -> None:
    """Create the example MP3 with title and artist tags for the OSC simulation.

    Parameters
    ----------
    path : Path
        New MP3 file to write.

    Raises
    ------
    FileExistsError
        If the file already exists.
    """
    with path.open("xb") as target:
        sf.write(target, bass_break(), SAMPLE_RATE, format="MP3")
    try:
        tags = ID3(path)
    except ID3NoHeaderError:
        tags = ID3()
    tags.add(TIT2(text=["Four-beat break"]))
    tags.add(TPE1(text=["SonicContour"]))
    tags.save(path)


def main() -> None:
    """Parse an output path and write the synthetic example."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.output.suffix.lower() != ".mp3":
        parser.error("Choose a filename ending in .mp3.")
    try:
        write_demo(args.output)
    except OSError as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
