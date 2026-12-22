# Faster offline analysis

Use a saved `Track` for playback. Prepare a recording once when adjusting detection
settings, or enable a disk cache for repeated runs with the same options.

## Adjust thresholds in memory

```python
from soniccontour import Settings, lighting, prepare

prepared = prepare("song.mp3")
original = prepared.analyze()
stronger = prepared.analyze(Settings(min_change=1.5, min_beats=3))
controls = lighting(stronger, hysteresis=0.25)
print(controls.at(12.5).level)
```

A snapshot contains measured features, key, tempo and energy windows. It releases
the decoded audio. Repeated calls use the same source timeline even after a seek,
file replacement or deletion. Prepare again to see changes to the recording.
Each supplied `Settings` replaces the complete configuration. An omitted argument
uses the settings passed to `prepare`. Changing the fixed BPM, preferred range,
tempo threshold or minimum tempo duration triggers fresh timing and window
calculations. Changes to lighting hysteresis need only a new `lighting(track)`.

The [listening room](listening.md) shares the decoded channels between the
analyzer and peak display. Each server keeps the last snapshot and waveform in
memory and verifies the uploaded bytes before reuse.

## Optional result cache

```python
from pathlib import Path
from soniccontour import analyze

directory = Path.home() / ".soniccontour" / "results"
track = analyze("song.mp3", cache_dir=directory)
```

The cache is disabled by default. Choose a trusted, private directory outside the
repository. Entries contain a checksum and detailed analysis JSON, including
filenames and any artist or title. Anyone able to write to that directory could
replace both the checksum and the result. Use `Track.to_json()` for an export.

A lookup hashes all source bytes, including tags, with SHA-256. The filename,
all analysis settings, package version and analysis revision are part of the key.
The same input and settings share results between Python, CLI and batch calls.
Lighting is derived on demand. A hit still requires reading the file, so storage
speed and file size matter. Use `Track.from_json()` for playback without the file.

Invalid checksums, malformed results and read errors cause fresh analysis.
Writes use a temporary file in the same directory and atomic replacement.
Concurrent misses may compute twice. A failed cache write leaves the analysis
usable. Avoid editing a recording during analysis. Old entries remain until
you delete them. To clear space, remove the generated `.cache` files when idle.
Increment `_ANALYSIS_REVISION` in `cache.py` for changes affecting results between
package releases.

## Analyze multiple files

```python
from soniccontour import Settings, analyze_batch

results = analyze_batch(["first.mp3", "second.mp3"], workers=2, settings=Settings(min_change=1.5))
for result in results:
    if result.track is None:
        print(result.path, result.error)
    else:
        print(result.path, result.track.energy.global_level)
```

Results follow input order, including duplicates. Pass `cache_dir` for persistent
reuse. Each worker processes one file without creating another analysis pool.
A single-file `analyze` call can overlap the native-rate loudness measurement
with musical feature extraction. Both modes use the same full-resolution audio.

The default `backend="auto"` uses processes when at least eight inputs
total at least eight minutes according to their headers and no cache directory
is configured. These thresholds are heuristics for amortizing startup.
Smaller batches and batches with a cache directory use threads. Choose
`backend="process"` for a large initial cache fill or `backend="thread"`
for hosts that already manage their own parallelism.

Processes default to half the available logical CPUs, rounded down with a
minimum of one. Threads default to at most two workers. An explicit `workers`
replaces that default, subject to input count, CPU and memory limits.
`workers=1` always runs in the caller. A pool lives for one batch call.
Each child sets `OPENBLAS_NUM_THREADS=1` before importing numerical libraries.
The caller's environment stays unchanged. If a child cannot start or its pipe
fails, the caller finishes outstanding inputs sequentially after draining
the other workers. Ordinary file errors stay in their original positions.

The scheduler reserves 512 MiB for the host. Each recording needs an
estimated 128 MiB plus 24 bytes per decoded sample across channels, with
a minimum of 512 MiB. Before admitting more files in input order, it checks
outstanding reservations against current available memory. Windows uses the
lower of available RAM and commit headroom. Linux also checks the root
cgroup v2 memory limit when present. Unknown budgets fall back to one file
at a time. One recording can always run, even if its estimate exceeds the
budget. Long tracks can still exhaust memory. The list retains all results,
so split very large collections into smaller batches.

## Compare worker limits on a music library

Run the same command on each host with the same directory contents and locked
environment. Choose at least as many tracks as the largest worker count.

```sh
uv run --locked python -m examples.batch_benchmark MUSIC_DIRECTORY --count 16 --workers 1 2 4 --auto --repeat 3 --seed 42
```

The benchmark samples distinct MP3 paths from a sorted recursive listing.
Each trial uses the same order and a fresh interpreter. The order of worker
limits reverses on alternate rounds. Timing covers the uncached batch call,
including header checks and thread startup. Imports and JSON verification
are outside the timer. OS file caches remain active.

Numeric worker counts test the threaded backend. `--auto` adds a call with
the public defaults, including pool startup and shutdown. Process trials
leave CPU and peak memory fields null because parent counters exclude children.
Each JSON line reports a trial or a summary. Compare the actual worker
`limit` with the request, available memory before analysis (`available_mib`)
and peak resident memory including imports (`peak_mib`, Windows and Linux).
`cpu_cores` divides process CPU seconds by elapsed seconds. A value of 2
means two logical CPUs busy on average. Summary speedups use median elapsed
time relative to the first requested worker count.

The benchmark stops on file errors, unexpected result order or differences
in full analysis JSON. Reports omit paths and tags. Keep measurements private.
Repeat with different seeds to check how track lengths affect scaling.

Append `--processes 4 8` to compare experimental process pools with the
thread runs. The benchmark applies the batch worker limit once per pool,
then sends one path per task and returns full results to the parent.
Allow extra memory for each Python interpreter. Round zero includes sizing,
startup and imports. Later rounds reuse the pool and contribute to
`warm_median_s`. Timings include result transfer and exclude pool shutdown.
`task_cpu_cores` covers analysis inside workers only. `sum_worker_peaks_mib`
adds individual lifetime peaks, which may occur at different times and
include shared pages. It excludes the parent and cannot be interpreted as
simultaneous system RAM use. Use `--auto` to measure the production scheduler.

## Measure a change

Run in a locked checkout. No music library or network service is required.

```sh
uv run --locked python -m examples.benchmark --batch 2 --workers 1
uv run --locked python -m examples.benchmark --batch 2 --workers 2
uv run --locked python -m examples.benchmark "song.mp3"
```

The default is a deterministic four-minute, 44.1 kHz stereo signal with a
changing bass pattern, synthetic drums and a tone. Temporary recordings and
cache entries are removed automatically. Keep reports outside the repository.
Record CPU, memory, OS, VM or physical host and the Python environment alongside
the report. Use the same script and dependencies on both revisions. To test an
older checkout without the script, copy just `examples/benchmark.py` into its
`examples` directory. Earlier versions run the batch sequentially. Alternate
revisions, compare medians of at least three runs on an idle host and divide
old time by new time for each speedup. Compare hashes on the same machine and
codec versions. Different encoders may produce different inputs.

| Field | What it measures |
| --- | --- |
| `import_process_ms` | Fresh Python process including package import and exit |
| `cold_process_analysis_ms` | Fresh process including imports, one uncached analysis and exit |
| `uncached_ms` | First analysis in the benchmark process with listening and numerical imports already loaded |
| `listening_with_waveform_ms` | Server computation, JSON serialization and parsing, excluding HTTP, upload and browser rendering |
| `waveform_ms` | Time inside the peak generator, included in the listening measurement. Includes a second decode on older revisions |
| `listening_reanalysis_ms` | Same review after changing the minimum change to 1.5 |
| `reanalysis_ms` | Median of five threshold analyses of a prepared track |
| `cache_fill_ms`, `cache_hit_ms` | Initial analysis with cache write, then median of nine verified reads |
| `json_load_ms`, `query_ms` | Mean of 25 loads from memory and 1,000 playback queries respectively |
| `batch_ms`, `tracks_per_minute` | Uncached repetitions of the same input including worker startup and shutdown |
| `peak_mib`, `peak_after_batch_mib` | Process high-water marks after first analysis and after batch, including setup where available |

Process startup leaves OS file caches intact. Timings overlap and should be
compared independently. The result hashes cover detailed and lighting JSON,
including timestamps. The waveform has its own hash. Synthetic benchmarks
measure throughput and reproducibility. Use independent listening examples
to assess musical accuracy.
