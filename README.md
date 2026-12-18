# SonicContour

[![Latest release](https://img.shields.io/github/v/release/rudnerbjoern/SonicContour)](https://github.com/rudnerbjoern/SonicContour/releases/latest)
[![CI](https://github.com/rudnerbjoern/SonicContour/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/rudnerbjoern/SonicContour/actions/workflows/checks.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB)](#install)
[![GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-blue)](LICENSE)

*Discover the shape of music.*

SonicContour is an offline Python library and command-line tool for music analysis.
Find the **BPM, musical key and overall energy** of a song or prepare a catalog
for an entire music library. Save a compact JSON summary for each song or keep
the full analysis to explore changes in tempo, key and intensity.

**[Play the interactive demo](https://rudnerbjoern.github.io/SonicContour/#demo)** · **[Download the Python wheel][wheel]** · [Installation](#install) · [Python API](docs/python-api.md)

[![Neon Tides in the listening room, with the waveform and energy changes aligned in time](docs/images/listening-room.png)](docs/listening.md)

Listen for the drop at **0:37.5** in *Neon Tides*. The web demo plays a
pre-analyzed track. To explore your own music, open the
[local listening room](#listen-and-mark-changes).

## Install

On Windows or Linux, use **Python 3.12 or newer** in a virtual environment.
[Download the wheel][wheel] and run these commands in the download folder.

```sh
python -m pip install ./soniccontour-0.3.0-py3-none-any.whl
python -m soniccontour --help
```

The wheel includes the Python library and CLI. For checksums, examples and
the listening room, see the [GitHub release](https://github.com/rudnerbjoern/SonicContour/releases/latest).
The audio backend needs a libsndfile build with the relevant codecs.

[wheel]: https://github.com/rudnerbjoern/SonicContour/releases/download/v0.3.0/soniccontour-0.3.0-py3-none-any.whl

## Supported audio

Analyze mono or stereo **MP3, WAV, FLAC, AIFF and Ogg Vorbis** recordings.
WAV and AIFF support integer PCM and floating-point audio. SonicContour
identifies the stream by its contents and reads it directly. You can mix
formats in one batch. The full [file metadata](docs/json.md#file) includes
the detected format, codec and bit depth when known.

## Analyze one song

```sh
soniccontour "song.mp3" --summary
```

A summary contains eight fields. The short timing example from
[Try it locally](#try-it-locally) produces values like these.

```json
{
  "bpm": 120,
  "key": "D major",
  "camelot": "10B",
  "energy": 4.49,
  "normalized_energy": 5.2,
  "peak_energy": 4.189,
  "duration_s": 22,
  "lufs": -18.695
}
```

Use **energy** for the intensity of the whole song on a 1–10 scale.
Use **normalized_energy** to compare recordings mastered at different volumes.
**peak_energy** measures the strongest 15-second passage. These scores use
different calculations, so the passage score can be lower than the track score.

## Build a music library

```sh
soniccontour --batch "first.flac" "second.wav" --summary -o library.json
```

Each entry contains the path, a summary and an error field. The batch keeps
input order and reports unreadable files individually. Use
[Python to scan a folder](docs/python-api.md#build-a-music-library) or
[cache previous analyses](docs/performance.md#optional-result-cache)
for repeated imports. SonicContour leaves your recordings and their tags unchanged.

## Try it locally

Use [uv](https://docs.astral.sh/uv/) in the repository root on Windows or Linux. The checkout pins Python 3.15.3 for development. Installation may download Python and packages. Analysis works offline.

```sh
uv sync --locked
uv run python examples/generate_demo.py demo.mp3
uv run soniccontour demo.mp3 --summary
uv run soniccontour demo.mp3 --output demo.json
uv run python examples/playback.py demo.json --time 5 --lookahead 8
```

Use new paths for the demo and its JSON. The commands preserve existing files.

## Use it in Python

Run the following from the project environment after creating the demo.

```python
from pathlib import Path

from soniccontour import Track, analyze

track = analyze("demo.mp3")
entry = track.summary()
print(entry.bpm, entry.key, entry.camelot, entry.energy)
print(track.energy.peak_level, track.energy.peak_start_s, track.energy.peak_end_s)
print(track.energy.normalized_level)  # Compare recordings with different mastering levels.

saved = Track.from_json(Path("demo.json").read_bytes())
state = saved.at(time_s=5.0)
print(state.level, state.relative, state.activity)
for change in saved.upcoming_changes(time_s=5.0, lookahead_s=8.0):
    print(change.start_s, change.direction, change.delta)
```

On the saved example the preview includes a drop at 8.16 seconds and a recovery at 10.17 seconds. Queries use seconds in the original file. After a seek or loop, supply the new position. No audio decoding is needed for saved results.

For ambiguous rhythms, try `analyze("song.mp3", bpm_range=(160, 190))` to prefer a fast pulse. Use `analyze("song.mp3", bpm=174)` to supply a known source tempo. See the [tempo options](docs/python-api.md#tempo-selection).

## What the result contains

- Main and average BPM, tempo steps and continuous accelerations or slowdowns. Use `track.at(time_s).bpm` for the local rate.
- Musical key, Camelot codes, alternatives and uncalibrated quality scores.
- [Peak energy](docs/algorithms.md#peak-energy) and the start and end of the strongest 15-second passage.
- Original track energy, a [loudness-compensated sorting score](docs/algorithms.md#sorting-by-energy) and local levels from 1 to 10. Relative intensity and rhythmic activity range from 0 to 100.
- Steps and ramps with timing, direction, magnitude, estimated persistence and rate where defined.
- Long energy rises and falls alongside short transitions. Use `track.trend_at(time_s)` to check the direction during playback.
- Duration, sample rate, bitrate, channel count, RMS, integrated loudness and sample peak.

The input file is opened for reading only. Existing analysis tags do not drive the estimates. The player supplies its own beat grid. SonicContour generates no cue points and sends no hardware commands.

Energy is a musical estimate. Close harmonies, half-time grooves, overlapping instruments and quiet passages can make results ambiguous. Review ambiguous results before using them to organize a collection. Saved JSON can identify a recording by filename, title and artist.

## Listen and mark changes

The [listening room](docs/listening.md) is included in the source archive.
Extract the `.tar.gz` from the [latest release](https://github.com/rudnerbjoern/SonicContour/releases/latest)
or use a Git checkout. Run this command with [uv](https://docs.astral.sh/uv/)
from the project root.

```sh
uv run --locked python -m examples.listen
```

Open a recording to see the tempo, key, energy scores and continuous energy
curve. **Save summary** downloads a catalog entry. **Save analysis** includes
the timeline. The room opens with **Neon Tides**, the same house track as
the project site. Listen for the drop at 37.5 seconds and compare your marks
with the detected changes. Use **Load demo** to return to the song at any time.

## GitHub Pages

The [project site](https://rudnerbjoern.github.io/SonicContour/) includes
**Neon Tides**, an original one-minute instrumental house track at 128 BPM.
Jump between the intro, chorus, build-up, drop and outro, or download the
MP3 and its analysis. The section labels come from the arrangement.
SonicContour measures the tempo, key and energy directly from the recording.

Generate the track locally with `uv run python -m examples.generate_house demo-house.mp3`.
The [generator](examples/generate_house.py) synthesizes all instruments from
oscillators and seeded noise.

Preview the site from a Git checkout with `uv run --locked python -m website.build`.
Open the local URL printed in the terminal. See [site checks](CONTRIBUTING.md#github-pages)
for details on validating the generated files.

## Optional integrations

Use the same analysis to synchronize a visual effect, choose a video edit
point or [query the current position from djay](docs/integrations/djay-osc.md).
For lighting, select **Lighting levels** or **Light preview** in the listening
room, call [lighting()](docs/python-api.md#lighting-controls) in Python or use
[--lighting](docs/cli.md#lighting-export). The [A/B review](docs/calibration.md)
compares both energy estimates and lighting timing. Hardware control stays
in the receiving application.

## Guides

- [Faster analysis, batch processing, caching and benchmarks](docs/performance.md)
- [Command line](docs/cli.md) · [Python API](docs/python-api.md) · [JSON fields](docs/json.md) · [Schema](src/soniccontour/track.schema.json)
- [djay Pro, OSC and lighting](docs/integrations/djay-osc.md) · [Runnable examples](examples/)
- [Algorithms and limits](docs/algorithms.md) · [Architecture](docs/architecture.md) · [Acceptance tests](tests/README.md)
- [Contributing and checks](CONTRIBUTING.md) · [Security](SECURITY.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## License

SonicContour is licensed under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). There is no warranty, to the extent permitted by law. See [components and licenses](docs/dependencies.md) for separate dependency terms.
