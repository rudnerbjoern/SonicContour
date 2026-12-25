# Faster offline analysis

For a reproducible CPU and GPU comparison across computers, run the
[hardware benchmark](benchmarks.md) and open the [results table](../benchmarks/README.md).

Use a saved `Track` for playback. Prepare a recording once when adjusting detection
settings, or enable a disk cache for repeated runs with the same options.

## Decoded inputs

Use the [PCM API](python-api.md#analyze-decoded-pcm) when a host already
decodes the recording. Sequential and threaded calls borrow read-only views,
including strided arrays. For repeated settings use `prepare_pcm` once.
Batch planning retains all supplied inputs, including those from generators.
Decode in bounded groups when importing a large library. The scheduler limits
additional concurrent work and cannot reclaim memory held by the caller.

Process analysis copies ordinary PCM once per admitted task into shared memory.
The copy costs `4 * frames * channels` bytes. Passing the matching
`shared_memory` handle avoids that copy. The input pipe carries a descriptor,
metadata and options. CUDA reads original samples in the parent and transfers
only derived features and replies between processes. Device uploads and
analysis workspaces still consume memory. The file batch CPU limits, dynamic
memory checks, automatic backend threshold and device policy also apply to PCM.
On Linux ensure sufficient space in `/dev/shm` before decoding into your own
blocks. SonicContour reserves tmpfs space only for blocks it creates. Failed allocation or worker
loss causes sequential retry of unfinished tasks.

## NVIDIA CUDA

CPU analysis is available in the base package, including on Apple silicon.
On Windows or Linux with a CUDA 13
compatible NVIDIA driver, install the optional CuPy runtime with
`python -m pip install "soniccontour[cuda]"`. In a checkout, use
`uv sync --locked --extra cuda` and include `--extra cuda` in subsequent
`uv run` commands to keep the extra installed.

```python
from soniccontour import analyze, analyze_batch, prepare

results = analyze_batch(["first.mp3", "second.mp3"], device="cuda")
track = analyze("song.mp3", device="cuda")
snapshot = prepare("song.mp3", device="cpu")
```

| Device | Behavior |
| --- | --- |
| `auto` (default) | Try the same GPU operations as `cuda` for every recording, including single inputs and small batches. Use CPU if initialization fails and retry an affected recording on CPU if a GPU operation fails. |
| `cpu` | Use the original CPU implementation throughout. |
| `cuda` | Require CUDA. Accelerate loudness, downmix, resampling, rhythm and tonal spectra, and groups of equal-length local tempo autocorrelations. Keep decoding, edge windows, scoring and serialization on CPU. |

Use `--device auto`, `--device cpu` or `--device cuda` with the CLI.
`backend` selects how files run concurrently. `device` selects where their
numerical operations run. Calls in one Python process share a GPU execution thread, FFT plans
and a bounded memory pool. Prepared snapshots keep CPU features and require no live GPU
for subsequent threshold changes.

Each CUDA worker checks free GPU memory at startup and requires at least
1 GiB free. On Windows, when the NVIDIA Management Library is available,
the worker uses the lower of CUDA's free memory and the driver's device-wide
reading for the same GPU. Otherwise it uses CUDA's reading alone.

The CuPy pool can grow to two thirds of that free memory. For example, a
6 GiB card with 4.5 GiB free gets a 3 GiB pool limit. With 7.5 GiB free,
the limit is 5 GiB. The remaining third leaves room for the desktop, other
applications, the driver and FFT workspaces. This is a startup budget.
Later allocations by other applications or long recordings can still exhaust
memory. After `shutdown()` or idle expiry, the next worker checks again.
Explicit CUDA mode reports initialization errors before processing and
individual computation failures as file errors in batches.

The first run can compile kernels. Compare repeated runs including transfers,
worker startup and shutdown. A shared GPU can become the bottleneck when
every file sends full spectra through it. Auto selects by availability and
does not time the devices to choose the faster one. Small floating-point differences
can affect rounded energy values. Choose `cpu` for CPU reproducibility.
CPU and CUDA cache keys are separate. Both devices use the same
[analysis format](json.md). To compare the tempo decisions on identical
audio, use the [tempo benchmark](tempo-benchmark.md).

## Import a library in chunks

For a background job, start the GPU once while discovering files. Keep the
same Python process for the job and release the worker in a `finally` block.
This example prints one summary or file error at a time. A catalog can
store each chunk before requesting the next one.

```python
from itertools import batched
from pathlib import Path

import soniccontour as sc


def main() -> None:
    ready = sc.warmup(background=True, idle_timeout_s=None)
    try:
        paths = sorted(Path("Music").rglob("*.mp3"))
        print("CUDA ready" if ready.result() else "Using CPU")
        for chunk in batched(paths, 16):
            for result in sc.analyze_batch(chunk):
                if result.track is None:
                    print(result.path, result.error)
                    continue
                print(result.path, result.track.summary())
    finally:
        sc.shutdown()


if __name__ == "__main__":
    main()
```

The example groups up to 16 files per call. Applications with a work queue
can [reuse their existing groups](python-api.md#integrate-with-a-background-job).
If the application already runs multiple jobs in
parallel, consider `workers=1` for each call. CPU process pools live for one
batch call. GPU reuse works across calls in the same process, including
calls from different threads. Separate CLI invocations do not share a worker.

`warmup()` and `warmup("cuda")` prime loudness, resampling, spectra and local
tempo operations using synthetic inputs. Both return `True` when CUDA is ready.
If initialization fails, `warmup()` returns `False` and `warmup("cuda")` raises
`ValueError`. Other shapes and rates may require further initialization.
Warm-up is optional and never overrides explicit CPU selection.

The default idle timeout is 60 seconds after the last GPU call finishes.
Pass `idle_timeout_s=None` to retain resources across longer pauses.
After timeout or shutdown, the next Auto or CUDA call can start a fresh GPU worker.
`shutdown()` waits for active calls and frees the library's GPU pool and plans.
It is process-wide. If several jobs share the worker, call it when all have
finished. The driver context and CuPy kernel cache may outlive the worker.

## Measure repeated CLI imports

Compare these modes on identical groups in the same order. For example, a
5,000-file library split into groups of 16 requires 313 requests. Include the
last eight files and keep the worker alive until the last reply.

| Trial | Command | Lifetime |
| --- | --- | --- |
| Separate CPU calls | `soniccontour --summary --device cpu --batch ...` | One process per group |
| Persistent CPU | `soniccontour --serve --summary --device cpu` | One process per import |
| Persistent automatic | `soniccontour --serve --summary --device auto` | One process per import with GPU warm-up when available |

Use the [worker protocol](worker.md) for both persistent trials. Time startup
through exit, including warm-up and shutdown. Record the first reply separately
from later groups. Keep worker limits and backend identical, omit the result
cache and rotate trial order to reduce file cache bias. Compare successful
tracks per minute, file errors and ordered summaries. Small imports may finish
on CPU before GPU initialization pays off.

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
The same input, settings and numerical device share results between Python, CLI and batch calls.
Lighting is derived on demand. A hit still requires reading the file, so storage
speed and file size matter. Use `Track.from_json()` for playback without the file.

Invalid checksums, malformed results and read errors cause fresh analysis.
Writes use a temporary file in the same directory and atomic replacement.
Concurrent misses may compute twice. A failed cache write leaves the analysis
usable. Avoid editing a recording during analysis. Old entries remain until
you delete them. To clear space, remove the generated `.cache` files when idle.

Increment `_ANALYSIS_REVISION` in `cache.py` by one for the first change that
affects cached results after a release. Compare with the last published tag.
All further changes for the same release share that revision across branches
and pull requests. Leave it unchanged if no results change. Use a fresh cache
directory when comparing development builds that share a revision.

## Analyze multiple files

```python
from soniccontour import Settings, analyze_batch

results = analyze_batch(["first.mp3", "second.mp3"], workers=2, settings=Settings(min_change=1.5))
print(results.integrity_summary)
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
`workers=1` always runs in the caller. Each Python `analyze_batch()` call
owns its CPU pool. The [persistent CLI worker](worker.md) reuses a compatible
pool across requests and checks memory again for each batch.
Each child sets `OPENBLAS_NUM_THREADS=1` before importing numerical libraries.
The caller's environment stays unchanged. If a child cannot start or its pipe
fails, the caller finishes outstanding inputs sequentially after draining
the other workers. Ordinary file errors stay in their original positions.

The scheduler reserves 512 MiB for the host. Each recording needs an
estimated 128 MiB plus 24 bytes per decoded sample across channels, with
a minimum of 512 MiB. Before admitting more files in input order, it checks
outstanding reservations against current available memory. Windows uses the
lower of available RAM and commit headroom. Linux also checks the root
cgroup v2 memory limit when present. On macOS, the scheduler estimates
available memory from free and inactive Mach pages using the system page
size. This is a shared budget on Apple silicon. Inactive pages may take
time to reclaim. Swap space does not increase the estimate.
Unknown budgets fall back to one file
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
