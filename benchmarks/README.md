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

| Processor | RAM | GPU | VRAM | OS | SonicContour | CPU 8 | Auto 8 | CUDA 8 | CPU 128 | CUDA 128 | CUDA min |
| --- | ---: | --- | ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| AMD Ryzen 9 5900X 12-Core Processor | 128 GB | NVIDIA GeForce RTX 4070 Ti | 12 GB | Windows 11 AMD64 | 0.6.0 | 135.8 | 363.2 | 575.5 | 1096.5 | 3458.7 | 20 |

See the [benchmark guide](../docs/benchmarks.md) for CUDA setup, the full workload
and status codes. All inputs are synthetic 48 kHz stereo PCM.

<details>
<summary>Ryzen 9 5900X and RTX 4070 Ti · median seconds per batch</summary>

| Inputs | Seconds per input | CPU | Auto | CUDA |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 30 | 0.114 | 0.051 | 0.029 |
| 8 | 30 | 0.462 | 0.169 | 0.128 |
| 32 | 30 | 1.802 | 0.695 | 0.545 |
| 128 | 30 | 7.004 | 2.699 | 2.221 |
| 1 | 240 | 0.938 | 0.413 | 0.249 |
| 8 | 240 | 3.536 | 1.322 | 0.834 |
| 1 | 300 | — | — | 0.286 |
| 1 | 600 | — | — | 0.581 |
| 1 | 900 | — | — | 0.842 |
| 1 | 1,200 | 4.777 | 2.258 | 1.108 |

The memory check skipped CUDA inputs of 30 minutes and longer. CUDA differed
from CPU by 0.01 in two activity values in the 128-input batch and one in the
20-minute input. Auto allows CPU fallback.

</details>
