# SonicContour

*Discover the shape of music.*

SonicContour is a Python library and command-line tool that maps changes in musical intensity. Analyze an MP3 once, save the result as JSON and query it during playback. Use the same timeline to plan a lighting scene, synchronize a visual effect or choose a video edit point.

## What changes at this point in the song?

The included synthetic example holds a steady 120 BPM. At 8.17 seconds the bass disappears for four beats. At 10.17 seconds it returns. A tempo-only controller misses both changes. SonicContour estimates the time, strength and duration of each transition independently of the one-second overview.

## Listen and mark changes

Run the optional [listening room](docs/listening.md) from the repository root
with [uv](https://docs.astral.sh/uv/).

```sh
uv run --locked python -m examples.listen
```

Play the synthetic demo or drop an MP3 into the local browser window. Mark
steps and ramps by ear, reveal the detections and compare their timing.
Change thresholds and reanalyze without losing your marks. Press Ctrl+C
in the terminal to stop the server.

The default **Lighting levels** view uses ten integer stages and a 0.2-level
hysteresis margin. Choose **Detailed analysis** to see fractional energy.
Use [lighting controls in Python](docs/python-api.md#lighting-controls) or
[export them from the CLI](docs/cli.md#lighting-export).

## Try it locally

Use [uv](https://docs.astral.sh/uv/) in the repository root on Windows or Linux. The checkout pins Python 3.15.3 for development. Installation may download Python and packages. Analysis works offline.

```sh
uv sync --locked
uv run python examples/generate_demo.py demo.mp3
uv run soniccontour demo.mp3 --output demo.json
uv run python examples/playback.py demo.json --time 5 --lookahead 8
```

Use new paths for the demo and its JSON. The commands preserve existing files. To explore the saved sample without generating audio, run this command.

```sh
uv run python examples/djay_osc.py tests/fixtures/demo-v1.json --time 5
```

The example simulates decoded player messages locally. You can try it without a controller or a network connection.

## Use it in Python

Run the following from the project environment after creating the demo.

```python
from pathlib import Path

from soniccontour import Track, analyze

track = analyze("demo.mp3")
print(track.bpm.average, track.key.camelot, track.energy.global_level)

saved = Track.from_json(Path("demo.json").read_bytes())
state = saved.at(time_s=5.0)
print(state.level, state.relative, state.activity)
for change in saved.upcoming_changes(time_s=5.0, lookahead_s=8.0):
    print(change.start_s, change.direction, change.delta)
```

On the saved example the preview includes a drop at 8.16 seconds and a recovery at 10.17 seconds. Queries use seconds in the original file. After a seek or loop, supply the new position. No audio decoding is needed for saved results.

For ambiguous rhythms, try `analyze("song.mp3", bpm_range=(160, 190))` to prefer a fast pulse. Use `analyze("song.mp3", bpm=174)` to supply a known source tempo. See the [tempo options](docs/python-api.md#tempo-selection).

## What the result contains

- Global energy and local levels from 1 to 10, relative intensity and rhythmic activity from 0 to 100.
- Steps and ramps with timing, direction, magnitude, estimated persistence and rate where defined.
- Long energy rises and falls alongside short transitions. Use `track.trend_at(time_s)` to check the direction during playback.
- Main and average BPM, tempo steps and continuous accelerations or slowdowns. Use `track.at(time_s).bpm` for the local rate.
- Musical key, Camelot codes, alternatives and uncalibrated quality scores.
- Duration, sample rate, bitrate, channel count, RMS, integrated loudness and sample peak.

The input file is opened for reading only. Existing analysis tags do not drive the estimates. The player supplies its own beat grid. SonicContour generates no cue points and sends no hardware commands.

Energy is a musical estimate. Close harmonies, half-time grooves, overlapping instruments and quiet passages can make results ambiguous. Audition important changes before using them in a show. Saved JSON can identify a recording by filename, title and artist.

## Install in another project

Run `uv build` in this checkout. From a separate Python environment, install the resulting wheel using `python -m pip install path/to/soniccontour-0.1.0-py3-none-any.whl`. The console command and `python -m soniccontour` use the same options. The audio backend needs an MP3-capable libsndfile.

## Guides

- [Faster analysis, batch processing, caching and benchmarks](docs/performance.md)
- [Command line](docs/cli.md) · [Python API](docs/python-api.md) · [JSON fields](docs/json.md) · [Schema](src/soniccontour/track.schema.json)
- [djay Pro, OSC and lighting](docs/integrations/djay-osc.md) · [Runnable examples](examples/)
- [Algorithms and limits](docs/algorithms.md) · [Architecture](docs/architecture.md) · [Acceptance tests](tests/README.md)
- [Contributing and checks](CONTRIBUTING.md) · [Security](SECURITY.md) · [Roadmap](ROADMAP.md) · [Changelog](CHANGELOG.md)

## License

SonicContour is licensed under the [GNU General Public License, version 3 only](LICENSE) (`GPL-3.0-only`). There is no warranty, to the extent permitted by law. See [components and licenses](docs/dependencies.md) for separate dependency terms.
