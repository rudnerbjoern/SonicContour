# Compare computers with the same benchmark

[Hardware overview](../benchmarks/README.md) · [Analysis performance](performance.md)

For catalog BPM, local rates and transition timing, use the separate
[tempo accuracy benchmark](tempo-benchmark.md).

Use the same SonicContour checkout and power settings for each run. Close heavy
background jobs and connect laptops to power. The benchmark runs on Windows,
Linux and macOS with the project's pinned Python and locked dependencies.
It reads no recordings and sends no results over the network.

## Run on each computer

Install [uv](https://docs.astral.sh/uv/) and open the repository root.
For NVIDIA measurements on Windows or Linux with a compatible CUDA 13 driver,
install the optional packages once with `uv sync --locked --extra cuda`.
A plain `uv sync --locked` can remove the extra. CPU tests work without it.

Use the same command everywhere.

```sh
uv run --locked python -m benchmarks
```

Copy the final Markdown row into [the project table](../benchmarks/README.md).
Replace the row for the same configuration when repeating a measurement.
The command never edits that table. It keeps one current JSON report per
hardware and OS configuration in `.local-work/benchmarks/results/`.
The table rounds RAM and VRAM to whole GB for readability. The JSON report
retains MiB values. Scheduling always uses available memory.
When multiple GPUs are present, CUDA uses the first visible device.

## What each computer measures

Every computer runs the same 24 reference cases followed by a worker comparison.
Workloads have fixed sizes. The benchmark records a status for each unavailable result.
There is no combined score across different workloads.

| Inputs | Seconds per input | Modes | Purpose |
| ---: | ---: | --- | --- |
| 1 and 8 | 30 | CPU, CUDA | Short inputs and batch overhead |
| 1 and 8 | 240 | CPU, CUDA | Full-length input and reference throughput |
| 32 and 128 | 30 | CPU, CUDA | Parallel throughput |
| 1 | 1,200 | CPU, CUDA | Long input on each device |
| 1 | 300, 600, 900, 1,800, 2,700, 3,600, 5,400, 7,200, 10,800 and 14,400 | CUDA | Longer inputs and GPU memory pressure |

Inputs are reproducible 48 kHz stereo float32 arrays. Each input uses a PCG64
seed of 417 plus its zero-based position and standard normal values scaled
by 0.075. The benchmark measures analysis of decoded data. File I/O, decoder
throughput, musical accuracy and real library import times require
[separate measurements](performance.md).

Each case uses one untimed batch and the median of three timed batches.
The reference cases request four threads. The 32- and 128-input cases request
one thread per input. The scheduler limits concurrency to available CPUs and
memory. Timings include transfers and thread setup. They exclude input creation,
CUDA warm-up, shutdown and verification of the ordered JSON digests.
A ≠ in the local comparison marks an output difference from CPU. Rounding
can change individual values.

The benchmark checks CUDA availability once at startup. It warms one GPU
worker and shares its [memory pool](performance.md#nvidia-cuda) and FFT plans
across all reference cases and worker limits. The pool limit stays fixed
until the benchmark finishes or is interrupted. Each workload still gets
one untimed pass before its three timed repetitions.
Without CUDA the benchmark runs the CPU cases and marks CUDA as `no-cuda`.
Before each CUDA case, the benchmark estimates 3.75 MiB of pool space per second
of stereo PCM plus 64 MiB for small allocations. For a 60-minute input this
requires a pool of at least 13,564 MiB. The estimate can miss fragmentation.
An actual allocation failure is reported separately. Long CUDA-only tests
check both VRAM and host memory before allocating their inputs.

## Compare worker limits

The command reuses one batch of 128 thirty-second inputs across worker limits
of 1, 2, 4, 8, 16 and so on, up to the logical CPUs available to the process
or 128, whichever is smaller. It also tests the ceiling itself. A six-CPU
system tests 1, 2, 4 and 6. Each limit gets the same warm-up and three timed
runs per available mode. CUDA still uses one GPU.

Read down a single column of the printed table to compare throughput. If
four workers process more inputs per minute than sixteen, four are faster
for this workload. The last column of the project row gives the fastest
successful limit per mode by median time, favoring fewer workers on exact
ties. A dash means no result. The CPU 128 and CUDA 128 reference columns
and application defaults are unchanged.

Worker counts are upper limits on concurrent analyses. Before each run the
benchmark checks for enough free RAM for every requested workspace. A step
that fails this check gets `low-ram`. The scheduler may still reduce concurrency
if memory availability changes during the batch.

## Read the results

Compare throughput within a single column on the same SonicContour version.
Inputs per minute equal 60 times batch size divided by the median seconds.
The longest successful CUDA input is a tested duration, not a speed ranking
or an exact capacity limit. The benchmark tests up to four hours. Peak resident
memory includes input creation. Pool sizes specify allocation ceilings.

To compare computers offline, collect their `current-*.json` files in
`.local-work/benchmarks/results/` on one computer, preserving their names.
Run `uv run --locked python -m benchmarks --compare` to refresh only the
local comparison in `.local-work/benchmarks/README.md`.

| Status | Meaning |
| --- | --- |
| `no-cuda` | Optional packages absent or CUDA warm-up unavailable |
| `low-ram` | Insufficient headroom for inputs and required workspaces, or unknown memory for larger cases |
| `pool-unavailable` | Estimated demand exceeded the CUDA pool before timing |
| `oom` | Allocation failed during the trial |
| `failed` | Analysis, order or duration check failed |
| `unstable` | Repeated analysis changed its output |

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
and peak resident memory including imports (`peak_mib`, Windows, Linux and macOS).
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

Run from a locked checkout. The first two commands use synthetic audio.
The last requires a local `song.mp3`.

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
| `listening_with_waveform_ms` | In-process review including the waveform and result construction, excluding JSON transport, HTTP, upload and browser rendering |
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
