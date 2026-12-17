# Command-line interface

The console command and `python -m soniccontour` expose the same interface on Windows and Linux.

## Try a complete analysis

From the repository root, synchronize the project environment and create a 22-second synthetic recording. Choose fresh paths if the example files already exist.

```sh
uv sync --locked
uv run python examples/generate_demo.py demo.mp3
uv run soniccontour demo.mp3 --output demo.json
uv run python examples/playback.py demo.json --time 5 --lookahead 8
```

The playback example prints the current state followed by each event in the next eight seconds. Look for opposite changes near 8.17 and 10.17 seconds. To compare with the saved reference without generating a file, run the following command.

```sh
uv run python examples/playback.py tests/fixtures/demo-v1.json --time 5 --lookahead 8
```

## Analyze your own track

After installation in the active environment, use one MP3 path per invocation. Quote paths containing spaces.

```sh
soniccontour --help
soniccontour "my song.mp3"
soniccontour "my song.mp3" --interval-s 2 --min-change 1.5 -o "song.json"
python -m soniccontour "my song.mp3" --tempo-percent 6 --tempo-seconds 10
soniccontour "my song.mp3" --bpm-range 160 190
soniccontour "my song.mp3" --bpm 174 --lighting
soniccontour --schema --output "schema.json"
```

Use either an input path or `--schema`. The latter exports the [JSON schema](json.md) without reading audio. Both modes support `-o` or `--output` with a **new** filename ending in `.json`. Create the parent directory in advance. Without an output path, stdout contains UTF-8 JSON. Diagnostics go to stderr. Check the exit status before parsing a result. A nonzero status indicates failure.

## Lighting export

```sh
soniccontour "my song.mp3" --lighting --hysteresis 0.2 -o "song.lighting.json"
soniccontour --lighting --schema
```

`--lighting` selects the [integer lighting format](json.md#lighting-format).
The optional `--hysteresis` margin is measured in energy levels, from 0 inclusive
to 0.5 exclusive. It defaults to 0.2 and applies only to lighting exports of an
MP3. Omit `--lighting` to keep the standard analysis. Both playback examples
accept either JSON format.

## Settings

| Option | Python keyword | Default | Meaning |
| --- | --- | --- | --- |
| `--bpm` | `bpm` | auto | Use one fixed tempo in the range 30–300 BPM |
| `--bpm-range LOW HIGH` | `bpm_range` | none | Prefer candidates in an ascending interval within 65–250 BPM |
| `--interval-s` | `interval_s` | 1 | Spacing of overview points in seconds, minimum 0.01 |
| `--min-change` | `min_change` | 1 | Minimum difference before output calibration, at most 9 levels |
| `--min-beats` | `min_beats` | 2 | Minimum duration of an effect in beats |
| `--persistent-beats` | `persistent_beats` | 8 | Duration in beats required to mark an effect as persistent |
| `--tempo-percent` | `tempo_percent` | 5 | Required tempo difference in percent |
| `--tempo-seconds` | `tempo_seconds` | 8 | Minimum duration of a new tempo in seconds |

Choose at most one tempo option. A range is a preference and allows other tempos when the evidence warrants them. A fixed BPM disables tempo change detection. Beat-based thresholds use that tempo. The [energy windows](algorithms.md#energy) can group double-time beats in pairs. Use the tempo of the source recording before playback speed adjustments.

All numeric settings must be finite and positive. The persistence threshold must be at least the minimum effect duration. The beat counts govern detection. Public positions and durations remain in seconds.

A larger overview interval reduces the JSON size while preserving transition times. For fewer events, increase the minimum change or minimum effect duration. These event filters preserve the sampled overview.

See [Python API](python-api.md) for position queries and [the djay guide](integrations/djay-osc.md) for a controller example.
