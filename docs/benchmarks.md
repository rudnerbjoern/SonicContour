# Compare computers with the same benchmark

[Hardware overview](../benchmarks/README.md) · [Analysis performance](performance.md)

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

Every computer runs the same 31 cases in the same order. No workload is resized
to make it fit. The benchmark records a status for each unavailable result.
There is no combined score across different workloads.

| Inputs | Seconds per input | Modes | Purpose |
| ---: | ---: | --- | --- |
| 1 and 8 | 30 | CPU, Auto, CUDA | Short inputs and batch overhead |
| 1 and 8 | 240 | CPU, Auto, CUDA | Full-length input and reference throughput |
| 32 and 128 | 30 | CPU, Auto, CUDA | Parallel throughput |
| 1 | 1,200 | CPU, Auto, CUDA | Long input on each device |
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

All GPU tests use [the library's dynamic pool](performance.md#nvidia-cuda).
Auto permits CPU fallback. Explicit CUDA requires GPU execution. Before each
explicit CUDA case, the benchmark estimates 3.75 MiB of pool space per second
of stereo PCM plus 64 MiB for small allocations. For a 60-minute input this
requires a pool of at least 13,564 MiB. The estimate can miss fragmentation.
An actual allocation failure is reported separately. Long CUDA-only tests
check both VRAM and host memory before allocating their inputs.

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
| `low-ram` | Insufficient headroom for inputs and one workspace, or unknown memory for larger cases |
| `pool-unavailable` | Estimated demand exceeded the CUDA pool before timing |
| `oom` | Allocation failed during the trial |
| `failed` | Analysis, order or duration check failed |
| `unstable` | Repeated analysis changed its output |
