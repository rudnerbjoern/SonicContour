# Command-line interface

The console command and `python -m soniccontour` expose the same interface on Windows, Linux and macOS. [Install the package](../README.md#install) with Python 3.12 or newer. Only the `uv` demo below requires the project sources. On Apple silicon, use `--device auto` or `--device cpu`.

Inputs can be mono or stereo MP3, PCM or floating-point WAV and AIFF, FLAC,
or Ogg Vorbis. A batch can contain different formats. Other codecs such
as Opus in an Ogg container are unsupported.

## Summarize songs for a music library

```sh
soniccontour "song.mp3" --summary
soniccontour --summary --batch "first.flac" "second.aiff" -o library.json
soniccontour --summary --schema
```

Use `--summary` for [eight catalog fields](json.md#track-summary) per song.
In a [batch report](json.md#batch-reports), each row in `results` retains
`path`, `track` and `error`. A failed analysis leaves `track` null.
The schema describes one successful summary.
An input with usable audio keeps its result with `error: null`.
Read [`track.integrity`](json.md#integrity-warnings) in full, summary and
lighting rows. Warnings alone leave the exit status at zero.
The flag selects a smaller output from the same analysis and cache.
Omit it to keep all changes and time positions. Choose only one of
`--summary` and `--lighting`.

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

For one analysis, pass the input file path as a positional argument. Quote paths containing spaces.

```sh
soniccontour --help
soniccontour "my song.mp3"
soniccontour "my song.mp3" --interval-s 2 --min-change 1.5 -o "song.json"
python -m soniccontour "my song.mp3" --tempo-percent 6 --tempo-seconds 10
soniccontour "my song.mp3" --bpm-range 160 190
soniccontour "my song.mp3" --bpm 174 --lighting
soniccontour --schema --output "schema.json"
```

Use [`--serve`](worker.md) for repeated requests over stdin and stdout.
This mode reserves stdout for JSON Lines and reports errors in each reply.

For a single invocation, choose one input path, `--batch` or `--schema`. The schema option exports the [JSON schema](json.md) without reading audio. These three modes support `-o` or `--output` with a **new** filename ending in `.json`. Create the parent directory in advance. Without an output path, stdout contains UTF-8 JSON. Diagnostics go to stderr. Check the exit status and diagnostics before parsing a result.

| Exit status | What to do |
| --- | --- |
| 0 | Read the result. Inspect optional integrity warnings separately. |
| 1 | For a completed batch, keep successful rows and handle each failure. Invalid settings (such as `--min-change 0`), I/O or device errors can also return 1 without a usable report. Check stderr and validate any new output. |
| 2 | Correct parser errors such as conflicting input modes or a nonpositive worker limit. |

For a persistent worker, inspect each [JSON Lines reply](worker.md#requests-and-replies)
while the process is running.

## Multiple files and optional caching

```sh
soniccontour --batch "first.mp3" "second.mp3" --workers 2 -o results.json
soniccontour --batch "first.mp3" "second.mp3" --lighting --workers 1
soniccontour --batch "first.mp3" "second.mp3" --backend process --workers 2
soniccontour "first.mp3" --cache-dir "/path/to/private/cache"
```

With `--batch`, the [JSON report](json.md#batch-reports) always includes
`integrity_summary` and the ordered `results` array. Read rows from
`report.results` when migrating from the previous root array. Each row has a `path`,
a `track` containing the detailed, summary or lighting result and an `error`
set to null. For an unreadable file, `track` is null and `error` describes the
failure. The command writes the full report and exits with status 1 if any file
failed. Invalid argument combinations exit with status 2. A single positional
path returns one result directly. See [Upgrading](json.md#upgrading) for
an example that reads both old and new batch files.

Use `--device cuda` to request [NVIDIA acceleration](performance.md#nvidia-cuda)
for one file or a batch, or `--device cpu` to keep CPU arithmetic. The default
`--device auto` tries the same GPU operations as `--device cuda` and falls
back to CPU if CUDA is unavailable or fails. A [persistent worker](worker.md)
can reuse the GPU across calls.

`--backend auto` is the default for batches. It uses processes for larger
uncached workloads and threads for smaller batches or when a cache directory
is supplied. Choose `--backend thread` or `--backend process` to select the
execution method explicitly. `--workers` limits concurrent files for either
method. One runs sequentially. Available CPUs and memory can further reduce
concurrency. See [batch scheduling](performance.md#analyze-multiple-files).

`--cache-dir` enables a [persistent local cache](performance.md#optional-result-cache) for
a single path, batch or persistent worker. It is independent of the output JSON.
Both `--backend` and `--workers` also apply to `--serve`.

## Lighting export

```sh
soniccontour "my song.mp3" --lighting --hysteresis 0.2 -o "song.lighting.json"
soniccontour --lighting --schema
```

`--lighting` selects the [integer lighting format](json.md#lighting-format).
The optional `--hysteresis` margin is measured in energy levels, from 0 inclusive
to 0.5 exclusive. It defaults to 0.2 and applies with `--lighting` for a file,
batch or worker. Omit it when requesting a schema. Playback examples accept complete analyses and lighting timelines.
Use summaries for catalogs only.

## Settings

| Option | Python keyword | Default | Meaning |
| --- | --- | --- | --- |
| `--bpm` | `bpm` | auto | Use one fixed tempo in the range 30–300 BPM |
| `--bpm-range LOW HIGH` | `bpm_range` | none | Prefer candidates in an ascending interval within 65–250 BPM |
| `--interval-s` | `interval_s` | 1 | Spacing of overview points in seconds, minimum 0.01 |
| `--min-change` | `min_change` | 1 | Minimum difference before output calibration, at most 9 levels |
| `--min-beats` | `min_beats` | 2 | Minimum duration of an effect in beats |
| `--persistent-beats` | `persistent_beats` | 8 | Duration in beats required to mark an effect as persistent |
| `--tempo-percent` | `tempo_percent` | auto | Minimum deviation in percent, 2.5 for fitted pulses and 5 otherwise |
| `--tempo-seconds` | `tempo_seconds` | auto | Minimum hold in seconds, 3 for fitted pulses and 8 otherwise |

Omit either threshold flag to let SonicContour choose that limit. The flags
accept numbers only. To keep the previous step limits, pass
`--tempo-percent 5 --tempo-seconds 8`. These settings also affect the
[minimum change and duration for ramps](algorithms.md#continuous-tempo-motion).

Choose at most one of `--bpm` and `--bpm-range`. A range is a preference and allows other tempos when the evidence warrants them. A fixed BPM disables tempo change detection. Beat-based thresholds use that tempo. The [energy windows](algorithms.md#energy) can group double-time beats in pairs. Use the tempo of the source recording before playback speed adjustments.

All numeric settings must be finite and positive. The persistence threshold must be at least the minimum effect duration. The beat counts govern detection. Public positions and durations remain in seconds.

A larger overview interval reduces the JSON size while preserving transition times. For fewer events, increase the minimum change or minimum effect duration. These event filters preserve the sampled overview.

See [Python API](python-api.md) for position queries and [the djay guide](integrations/djay-osc.md) for a controller example.
