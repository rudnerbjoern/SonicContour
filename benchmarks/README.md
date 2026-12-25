# SonicContour community benchmarks

Run the same command on every computer from the repository root.

```sh
uv run --locked python -m benchmarks
```

Copy the last line into the table. Use one row per configuration and replace it
when repeating the test. The script never edits this file. Keep raw JSON local.

## Results by computer

Compare **inputs per minute** in the same column. Higher is faster.

- **8** measures eight four-minute inputs with up to four workers.
- **128** measures 128 thirty-second inputs with concurrency limited by the system.
- **CUDA min** shows the longest successfully measured single input in minutes.
  A dash means no qualifying CUDA result. This column measures capacity.
- **Best workers** lists the fastest tested worker limit for CPU and
  CUDA respectively on the same 128 thirty-second inputs. A dash means no
  measurement is available. The command prints each limit's throughput.

| Processor | RAM | GPU | VRAM | OS | SonicContour | CPU 8 | CUDA 8 | CPU 128 | CUDA 128 | CUDA min | Best workers (CPU / CUDA) |
| --- | ---: | --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| AMD Ryzen 9 5900X 12-Core Processor | 128 GB | NVIDIA GeForce RTX 4070 Ti | 12 GB | Windows 11 AMD64 | 0.6.0 | 132.0 | 570.1 | 985.4 | 3170.9 | 20 | 8 / 4 |

See the [benchmark guide](../docs/benchmarks.md) for CUDA setup, the full workload
and status codes. All inputs are synthetic 48 kHz stereo PCM.

<details>
<summary>Ryzen 9 5900X and RTX 4070 Ti · median seconds per batch</summary>

| Inputs | Seconds per input | CPU | CUDA |
| ---: | ---: | ---: | ---: |
| 1 | 30 | 0.117 | 0.027 |
| 8 | 30 | 0.489 | 0.131 |
| 32 | 30 | 1.758 | 0.562 |
| 128 | 30 | 7.794 | 2.422 |
| 1 | 240 | 0.943 | 0.239 |
| 8 | 240 | 3.637 | 0.842 |
| 1 | 300 | — | 0.326 |
| 1 | 600 | — | 0.620 |
| 1 | 900 | — | 0.847 |
| 1 | 1,200 | 4.874 | 1.100 |

**Worker comparison for 128 × 30 s** · Median seconds per batch. Lower is faster.

| Workers | CPU | CUDA |
| ---: | ---: | ---: |
| 1 | 15.480 | 6.482 |
| 2 | 11.380 | 3.302 |
| 4 | 7.881 | 2.404 |
| 8 | 6.943 | 2.421 |
| 16 | 7.601 | 2.436 |
| 24 | 7.760 | 2.459 |

The memory check skipped CUDA inputs of 30 minutes and longer. CUDA output
digests differed from CPU for the 128-input batch at every tested worker
limit and for the 20-minute input.

</details>
