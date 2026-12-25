# Acceptance tests

Run `uv run --locked pytest` from the repository root. The tests generate audio
in temporary directories and use a saved JSON example for playback queries.

| Module | What it checks |
| --- | --- |
| [test_tempo_clock.py](test_tempo_clock.py) | Pulse timing across breaks, quiet offbeats, brief changes and returns, nonlinear ramps and unmetered controls |
| [test_tempo_benchmark.py](test_tempo_benchmark.py), [test_tempo_metrics.py](test_tempo_metrics.py) | Reproducible inputs, event matching, coverage and error measures |
| [test_tempo_comparison.py](test_tempo_comparison.py), [test_tempo_dataset.py](test_tempo_dataset.py) | Estimator isolation, shared inputs, annotation formats and split boundaries |
| [test_tempo_diagnostics.py](test_tempo_diagnostics.py) | Controlled changes, candidate agreement, private selection and device comparisons |
| [test_tempo_candidates.py](test_tempo_candidates.py) | Fast and slow drum accents, ambiguous pulses, tempo options and sustained changes |
| [test_contours.py](test_contours.py) | Nonlinear tempo schedules, stable and stepped pulses, sustained energy movement and playback after export |
| [test_signals.py](test_signals.py) | Energy thresholds, bass interruptions, ramps, tempo changes and key modulation |
| [test_api.py](test_api.py) | Audio measurements, tag handling, input validation and JSON round trips |
| [test_formats.py](test_formats.py) | Cross-format timing and energy, metadata, PCM depths, stereo caching and unsupported streams |
| [test_integrity.py](test_integrity.py), [test_audio_integrity.py](test_audio_integrity.py) | Frame gaps, truncated synthetic recordings in five formats, severity and import totals |
| [test_cli.py](test_cli.py) | Full and summary output, batch errors, optional lighting imports, schema export and usage errors |
| [test_worker.py](test_worker.py), [test_protocol.py](test_protocol.py) | JSON Lines validation, ordered replies, process reuse, shutdown and end of input |
| [test_lighting.py](test_lighting.py) | Integer stages, hysteresis thresholds, ramp timing, seeks, OSC and lighting exports |
| [test_listen.py](test_listen.py) | Local listening server, device selection, CUDA timing comparison, snapshot reuse, PCM previews, timeline anchors and invalid requests |
| [test_experiment.py](test_experiment.py) | Loudness offsets, rhythmic weights, saturation and control invariants |
| [test_calibration_metrics.py](test_calibration_metrics.py) | Timing annotations, passage scores and held lighting stages |
| [test_study.py](test_study.py) | Blind reviews, split validation, frozen parameters and evaluation rules |
| [test_batch_integration.py](test_batch_integration.py), [test_batch_pool.py](test_batch_pool.py) | Batch backends, CLI, worker isolation and result compatibility |
| [test_batch_memory.py](test_batch_memory.py), [test_batch_resources.py](test_batch_resources.py), [test_batch_scheduler.py](test_batch_scheduler.py) | Resource limits, admission and failure recovery |
| [test_batch_benchmark.py](test_batch_benchmark.py) | Repeatable worker comparisons |
| [test_warmup.py](test_warmup.py) | GPU worker reuse, background startup, idle timeout and concurrent shutdown |
| [test_cuda.py](test_cuda.py) | Device selection, cache separation, worker transfers, fallback and optional GPU comparisons |
| [test_reuse.py](test_reuse.py) | Prepared analysis, caching and batch processing |
| [test_playback.py](test_playback.py) | Position queries, previews, deck matching, pauses, seeks and loops |
| [test_peak.py](test_peak.py) | Sustained peak energy, source times, ties, short recordings and older JSON files |
| [test_calibration.py](test_calibration.py) | Energy calibration, transition timing, relative intensity and lighting levels |

For the optional browser preview, run `node tests/stage.cjs` with Node.js.
This standalone check uses synthetic timelines for breaks, gradual builds,
adjacent returns, mirror-ball transitions, activity and repeated seeks.
The listening room itself runs in the browser without Node.js.

## Energy calibration

A controlled contour checks the 1–10 scale without codec-dependent rounding.
The rise from 6 to 6.75 remains below the one-level detection threshold even
though the calibrated difference is 1.275. Relative intensity uses the original
measurements. A generated MP3 with a step and a ramp checks transition timing,
saved playback positions and integer lighting stages.

## Tempo changes

A 120 BPM click train rises to 124 BPM for five seconds and returns to
120 BPM. Automatic detection must report all three sections. An explicit
seven-second minimum or a 4% threshold rejects the excursion. A separate
nonlinear ramp from 103 to 139 BPM checks both boundaries within two
seconds and the midpoint within 1 BPM. The [tempo benchmark](../docs/tempo-benchmark.md)
keeps historical eligibility labels fixed when detector defaults change.

## Equivalent counting rates

Synthetic patterns at 200 BPM test changes in accent strength against a real
bridge at 133⅓ BPM. A generated recording compares the energy contour and
lighting stages at fixed 100 and 200 BPM. The three-second rise spans five or
ten beats, so only the faster count marks it as persistent.

## Boundary checks

At 120 BPM the detector must reject a 0.99 s excursion, accept 1.00 s and
mark 4.00 s as persistent. A reversal across the midpoint ends the effect even
if the reversal is too small to report. At the end of the file, the duration
includes the final partial frame.

Simulated OSC messages cover positions just before, at and just beyond loop-out.
Only events inside the loop can fire. An event at loop-in can fire once per pass.

Use the [listening room](../docs/listening.md#review-a-recording) to compare
manual marks with detected changes.

## Schema 1.0 example

[generate_demo.py](../examples/generate_demo.py) creates a 22-second, 12 kHz mono
track at 120 BPM. The bass drops out at 8.17 seconds and returns at 10.17 seconds.

[demo-v1.json](fixtures/demo-v1.json) stores the original analysis before calibration.
The measurement environment used Python 3.15.3 on Windows, SoundFile 0.14.0,
NumPy 2.5.5 and SciPy 1.18.1. The file contains measurements and synthetic
metadata only.

The JSON round-trip test requires exact equality and checks playback queries
against the saved steps at 8.16 and 10.17 seconds. Keep this fixture unchanged
when tuning the analyzer. The audio test generates a fresh MP3 and allows
0.25 seconds of timing variation per step across codec builds.
