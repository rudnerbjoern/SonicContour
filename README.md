# SonicContour

[![PyPI version](https://img.shields.io/pypi/v/soniccontour)](https://pypi.org/project/soniccontour/)
[![GitHub release downloads](https://img.shields.io/github/downloads/rudnerbjoern/SonicContour/total?label=GitHub%20downloads)](https://github.com/rudnerbjoern/SonicContour/releases)
[![CI](https://github.com/rudnerbjoern/SonicContour/actions/workflows/checks.yml/badge.svg?branch=main)](https://github.com/rudnerbjoern/SonicContour/actions/workflows/checks.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB)](#install)
[![GPL-3.0-only](https://img.shields.io/badge/license-GPL--3.0--only-blue)][license]

*Discover the shape of music.*

SonicContour is an offline Python library and command-line tool for music analysis.
Find the **BPM, musical key and overall energy** of a song or prepare a catalog
for an entire music library. Save a compact JSON summary for each song or keep
the full analysis to explore changes in tempo, key and intensity.

**[Play the interactive demo](https://rudnerbjoern.github.io/SonicContour/#demo)** · **[Get SonicContour on PyPI](https://pypi.org/project/soniccontour/)** · [Installation](#install) · [Python API][python-api]

[![Neon Tides in the listening room, with the waveform and energy changes aligned in time](https://raw.githubusercontent.com/rudnerbjoern/SonicContour/main/docs/images/listening-room.png)][listening]

Listen for the drop at **0:37.5** in *Neon Tides*. The web demo plays a
pre-analyzed track. To explore your own music, open the
[local listening room](#listen-and-mark-changes).

## Install

On Windows, Linux or Apple silicon Macs, install the library and command-line tool from
[PyPI](https://pypi.org/project/soniccontour/) in a virtual environment
with **Python 3.12 or newer**.

```sh
python -m pip install soniccontour
python -m soniccontour --help
```

The installed package includes the Python API and CLI. For scripts under
`examples/`, use a source checkout or the source archive.
The [latest GitHub release](https://github.com/rudnerbjoern/SonicContour/releases/latest)
also provides the wheel, SHA-256 checksums and the source archive with the
listening room and examples. The audio backend needs a libsndfile build
with the relevant codecs.

The standard installation uses the CPU on all three platforms. For optional
[NVIDIA CUDA acceleration][performance] on Windows or Linux, use a CUDA 13
compatible driver and install the extra in the same environment.

```sh
python -m pip install "soniccontour[cuda]"
```

## Upgrading from 0.6

SonicContour 0.7.0 can follow a short tempo change and the return to the
original pulse. The longest stable section supplies the catalog BPM.
For the rate at a specific point, use `track.at(time_s).bpm`.

Two changes affect integrations. See the [upgrade guide][upgrade] for examples.

- **Tempo settings.** Accept `null` for `settings.tempo_percent` and
  `settings.tempo_seconds` in new JSON exports. To keep the earlier limits,
  pass `--tempo-percent 5 --tempo-seconds 8`.
- **Batch imports.** Read CLI rows from `results` and totals from
  `integrity_summary`. Python batch calls return an iterable `BatchReport`.

Existing analysis files still load. Reanalyze a recording to update its estimates.

## Supported audio

Analyze mono or stereo **MP3, WAV, FLAC, AIFF and Ogg Vorbis** recordings.
WAV and AIFF support integer PCM and floating-point audio. SonicContour
identifies the stream by its contents and reads it directly. You can mix
formats in one batch. The full [file metadata][json-file] includes
the detected format, codec and bit depth when known.

## Analyze one song

With the package installed, replace `song.mp3` with a local recording.

```sh
soniccontour "song.mp3" --summary
```

A summary contains eight catalog fields and any [integrity warnings][json-integrity]
about gaps, incomplete streams or missing end markers.
The short timing example from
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

In the [batch report][batch-report], read `integrity_summary` for import totals.
Each row in `results` contains `path`, `track` and `error`. The batch keeps
input order and reports unreadable files individually. Use
[Python to scan a folder][python-api-build-a-music-library] or
[cache previous analyses][performance-optional-result-cache]
for repeated imports. SonicContour leaves your recordings and their tags unchanged.

If your application already queues files in small batches, you can
[warm up CUDA once for the background job][python-api-background-job]
and release GPU resources after the last batch.

To keep one CLI process running across batches, start the
[persistent worker][worker] and send one JSON object per line on stdin.
Flush each request and read its reply from stdout before sending the next.

```sh
soniccontour --serve --summary
```

```jsonl
{"command":"warmup"}
{"command":"analyze","id":"1","paths":["first.flac","second.wav"]}
{"command":"shutdown"}
```

## Try it locally

To generate the example recording, use [uv](https://docs.astral.sh/uv/)
in a Git checkout or the extracted source archive. Installation may download
Python and packages. Analysis works offline.

```sh
uv sync --locked
uv run python examples/generate_demo.py demo.mp3
uv run soniccontour demo.mp3 --summary
uv run soniccontour demo.mp3 --output demo.json
uv run python examples/playback.py demo.json --time 5 --lookahead 8
```

Use new paths for the demo and its JSON. The commands preserve existing files.

## Use it in Python

Use the `demo.mp3` and full `demo.json` from [Try it locally](#try-it-locally).
The Python calls also work with the installed package alone.

```python
from pathlib import Path

from soniccontour import Track, analyze

track = analyze("demo.mp3")
entry = track.summary()
print(entry.bpm, entry.key, entry.camelot, entry.energy, entry.normalized_energy)
print(track.energy.peak_level, track.energy.peak_start_s, track.energy.peak_end_s)

saved = Track.from_json(Path("demo.json").read_bytes())
state = saved.at(time_s=5.0)
print(state.level, state.relative, state.activity, saved.trend_at(5.0))
for change in saved.upcoming_changes(time_s=5.0, lookahead_s=8.0):
    print(change.start_s, change.direction, change.delta)
```

On the synthetic example expect a drop near 8.17 seconds and a recovery near 10.17 seconds. Queries use seconds in the original file. After a seek or loop, supply the new position. No audio decoding is needed for saved results.

For ambiguous rhythms, try `analyze("song.mp3", bpm_range=(160, 190))` to prefer a fast pulse. Use `analyze("song.mp3", bpm=174)` to supply a known source tempo. See the [tempo options][python-api-tempo-selection].

## What the result contains

- Main and average BPM, tempo steps and continuous accelerations or slowdowns. Use `track.at(time_s).bpm` for the local rate.
- Musical key, Camelot codes, alternatives and uncalibrated quality scores.
- [Peak energy][algorithms-peak-energy] and the start and end of the strongest 15-second passage.
- Original track energy, a [loudness-compensated sorting score][algorithms-sorting-by-energy] and local levels from 1 to 10. Relative intensity and rhythmic activity range from 0 to 100.
- Steps and ramps with timing, direction, magnitude, estimated persistence and rate where defined.
- Long energy rises and falls alongside short transitions. Use `track.trend_at(time_s)` to check the direction during playback.
- Duration, sample rate, bitrate, channel count, RMS, integrated loudness and sample peak.

The input file is opened for reading only. Existing analysis tags do not drive the estimates. The player supplies its own beat grid. SonicContour generates no cue points and sends no hardware commands.

Energy is a musical estimate. Close harmonies, half-time grooves, overlapping instruments and quiet passages can make results ambiguous. Review ambiguous results before using them to organize a collection. Saved JSON can identify a recording by filename, title and artist.

## Listen and mark changes

The [listening room][listening] is included in the source archive.
Extract the `.tar.gz` from the [latest release](https://github.com/rudnerbjoern/SonicContour/releases/latest)
or use a Git checkout. Run this command with [uv](https://docs.astral.sh/uv/)
from the project root.

```sh
uv run --locked python -m examples.listen
```

To compare CPU and NVIDIA CUDA on the same recording, start the room with
`uv run --locked --extra cuda python -m examples.listen` and select
**Compare CPU & CUDA** after the GPU warms up.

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
The [generator][examples-generate_house.py] synthesizes all instruments from
oscillators and seeded noise.

## Optional integrations

Use the same analysis to synchronize a visual effect, choose a video edit
point or [query the current position from djay][djay-osc].
For lighting, select **Lighting levels** or **Light preview** in the listening
room, call [lighting()][python-api-lighting-controls] in Python or use
[--lighting][cli-lighting-export]. The [A/B review][calibration]
compares both energy estimates and lighting timing. Hardware control stays
in the receiving application.

## Guides

Find [SonicContour on Context7](https://context7.com/rudnerbjoern/soniccontour)
with library ID `/rudnerbjoern/soniccontour`. For an installed release,
check the corresponding Git tag if the latest documentation differs.

- [Batch processing, CUDA, caching and benchmarks][performance] · [Persistent CLI worker][worker]
- [Compare hardware benchmarks][hardware-results] · [Run the same test on your computers][hardware-guide]
- [Command line][cli] · [Python API][python-api] · [JSON fields][json] · [Schema][src-soniccontour-track.schema.json]
- [djay Pro, OSC and lighting][djay-osc] · [Runnable examples][examples]
- [Evaluate tempo estimates][tempo-benchmark] · [Compare labeled datasets][tempo-datasets]
- [Algorithms and limits][algorithms] · [Architecture][architecture] · [Acceptance tests][tests-readme]
- [Contributing and checks][contributing] · [Security][security] · [Roadmap][roadmap] · [Changelog][changelog]

## License

SonicContour is licensed under the [GNU General Public License, version 3 only][license] (`GPL-3.0-only`). There is no warranty, to the extent permitted by law. See [components and licenses][dependencies] for separate dependency terms.

[license]: https://github.com/rudnerbjoern/SonicContour/blob/main/LICENSE
[python-api]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/python-api.md
[listening]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/listening.md
[upgrade]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/json.md#upgrading
[batch-report]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/json.md#batch-reports
[tempo-benchmark]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/tempo-benchmark.md
[tempo-datasets]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/tempo-datasets.md
[json-file]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/json.md#file
[json-integrity]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/json.md#integrity-warnings
[python-api-build-a-music-library]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/python-api.md#build-a-music-library
[python-api-background-job]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/python-api.md#integrate-with-a-background-job
[worker]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/worker.md
[performance-optional-result-cache]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/performance.md#optional-result-cache
[python-api-tempo-selection]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/python-api.md#tempo-selection
[algorithms-peak-energy]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/algorithms.md#peak-energy
[algorithms-sorting-by-energy]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/algorithms.md#sorting-by-energy
[examples-generate_house.py]: https://github.com/rudnerbjoern/SonicContour/blob/main/examples/generate_house.py
[djay-osc]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/integrations/djay-osc.md
[python-api-lighting-controls]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/python-api.md#lighting-controls
[cli-lighting-export]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/cli.md#lighting-export
[calibration]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/calibration.md
[performance]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/performance.md
[hardware-results]: https://github.com/rudnerbjoern/SonicContour/blob/main/benchmarks/README.md
[hardware-guide]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/benchmarks.md
[cli]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/cli.md
[json]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/json.md
[src-soniccontour-track.schema.json]: https://github.com/rudnerbjoern/SonicContour/blob/main/src/soniccontour/track.schema.json
[examples]: https://github.com/rudnerbjoern/SonicContour/tree/main/examples/
[algorithms]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/algorithms.md
[architecture]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/architecture.md
[tests-readme]: https://github.com/rudnerbjoern/SonicContour/blob/main/tests/README.md
[contributing]: https://github.com/rudnerbjoern/SonicContour/blob/main/CONTRIBUTING.md
[security]: https://github.com/rudnerbjoern/SonicContour/blob/main/SECURITY.md
[roadmap]: https://github.com/rudnerbjoern/SonicContour/blob/main/ROADMAP.md
[changelog]: https://github.com/rudnerbjoern/SonicContour/blob/main/CHANGELOG.md
[dependencies]: https://github.com/rudnerbjoern/SonicContour/blob/main/docs/dependencies.md
