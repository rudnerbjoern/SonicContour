# Acceptance tests

Run `uv run --locked pytest` from the repository root. The tests generate audio
in temporary directories and use a saved JSON example for playback queries.

| Module | What it checks |
| --- | --- |
| [test_documentation.py](test_documentation.py) | Public Markdown examples, exports, saved data, shared memory, CLI worker and playback integrations |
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

## Context7 retrieval checks

Run `uv run --locked pytest tests/test_documentation.py .github/scripts/test_context7.py`
in a checkout for local contracts. These tests run examples and check source
selection. They cannot measure remote retrieval or certify a generated answer.

Before a change and [after refresh](../CONTRIBUTING.md#context7), resolve
SonicContour and query `/rudnerbjoern/soniccontour` on Latest. Send each
question separately with `query-docs`. Use the same client, retrieval limits
and, if generating answers, model and prompt in fresh conversations. Record
the date, indexed commit, version, first result, all source paths and any
missing code. Use the frozen demo for exact playback values. Compare
regenerated audio with the tolerances above. Verify suggestions against
the linked public guides and synthetic tests before running unfamiliar code.

Score each row separately for retrieval and answer quality. Retrieval passes
when the returned public sources support the example and explanation. Flag
unrelated or excluded sources separately. An answer passes when it supplies
the stated behavior and usable code, avoids the listed error and passes the
check. Mark incomplete guidance partial, incorrect or absent answers failed
and unrun checks unverified. Report counts separately from Context7's scores.

Source names link to the [README](../README.md), [API](../docs/python-api.md),
[CLI](../docs/cli.md), [JSON](../docs/json.md), [Methods](../docs/algorithms.md),
[Performance](../docs/performance.md), [OSC](../docs/integrations/djay-osc.md)
and [Worker](../docs/worker.md) guides.

| ID | Question | Source | Expected behavior and example | Reject answers that | Check |
| --- | --- | --- | --- | --- | --- |
| 1 | How do I install SonicContour and analyze an MP3 file? | README · Install, Analyze one song | `python -m pip install soniccontour` and `soniccontour song.mp3 --summary` on Python 3.12+ | Require checkout or a GPU | Generate the demo and validate its summary |
| 2 | How do I retrieve BPM, musical key and normalized energy from a recording? | API · Analyze one recording | `e = analyze(path).summary()` then `e.bpm`, `e.key`, `e.normalized_energy` | Assume BPM and key are always known | Compare demo and silence |
| 3 | What is the difference between global energy and normalized energy? | Methods · Sorting by energy | Compare `track.energy.global_level` and `normalized_level`, 1–10, partial LUFS correction | Claim audio gain changes or a percentage | Compare with and without finite LUFS |
| 4 | How do I sort a music library by normalized energy? | API · Sort recordings by energy | `sorted(tracks, key=sorting_level, reverse=True)` with explicit missing-score policy | Sort by local relative intensity | Mix current and frozen tracks |
| 5 | How do I analyze multiple recordings efficiently? | Performance · Analyze multiple files | `analyze_batch(paths, workers=2)`, ordered report, bound large imports | Promise a fixed concurrency or stream results | Check duplicate order and limits |
| 6 | How do I load an existing SonicContour JSON analysis without analyzing the audio again? | JSON · Load and validate | `Track.from_json(path.read_bytes())` for a full track | Require source audio or accept a summary | Load the fixture alone and reject a summary |
| 7 | How do I retrieve the current energy level at a specific playback position? | API · Query a saved result | `track.at(5.0).level` in source seconds | Use a frame number or global score | Expect 4.472 on the fixture |
| 8 | How do I detect upcoming energy changes? | API · Track.upcoming_changes | `track.upcoming_changes(5, 8)` includes starts in (5, 13] | Include a change starting now | Expect 8.16 and 10.17, then exclude the first at 8.16 |
| 9 | How do I use SonicContour for DMX lighting automation? | API · Lighting controls | `controls = lighting(track)`, map `controls.at(t).level` to fixtures in the host | Claim built-in DMX output | Expect stage 5 at 5 s, 1 at 8.16 s |
| 10 | How do I integrate SonicContour into a background worker? | API · Integrate with a background job | Submit `import_library` off the UI thread, call `shutdown()` after all work | Block playback or shut down shared work early | Run two chunks with one failed file |
| 11 | How do I analyze already decoded PCM audio? | API · Analyze decoded PCM | `analyze_pcm(PCMSource(samples, rate))`, native float32 frames × channels, Hz | Pass encoded bytes or a mono vector | Exercise stereo input and reject invalid shapes |
| 12 | How do I handle older JSON files without normalized energy values? | JSON · Missing fields, API · Sort recordings | Check `track.energy.normalized_level is None`, reanalyze for parity or label a global fallback | Invent a measured score | Round-trip the frozen track without adding the field |
| 13 | What is the difference between the package version and the JSON format version? | JSON · Load and validate | Compare `version("soniccontour")` with `track.schema_version`, independent identifiers | Infer package release from format 1.0 | Load old and fresh tracks |
| 14 | How do I handle failed recordings in a batch analysis? | CLI · Multiple files, API · Build a music library | Check `row.track is None` and `row.error`, retain successes on partial failure | Discard every status-1 batch or always assume a report | Compare a mixed batch and invalid settings |
| 15 | How do I use optional GPU acceleration and CPU fallback? | Performance · NVIDIA CUDA | Install `soniccontour[cuda]` with a compatible CUDA 13 driver, use `device="auto"` for fallback | Promise fallback for `"cuda"` | Compare automatic and required modes with unavailable CUDA |
| 16 | How do I integrate SonicContour into DJ software? | API · Query a saved result, OSC · Connect the receiver | Feed source positions to `track.at(t)` and `track.trend_at(t)` per deck | Treat a trend as guaranteed or assume a built-in receiver | Simulate decoded messages and no active trend |
| 17 | How do I query a track after a playback position jump? | API · Track.upcoming_changes | Query `track.at(new_time)` and rebuild previews after a seek | Replay skipped transitions | Visit 5, 22 and 5 s and compare states |
| 18 | How do I retrieve time-resolved lighting controls? | JSON · Lighting format, API · Lighting controls | Hold `controls.energy.flow` levels, use `controls.at(t)` and `controls.upcoming_changes(t, 10)` | Interpolate stage integers or equate events with crossings | Compare stage boundaries and filtered changes |
| 19 | How do I determine the strongest passage of a recording? | API · Find the strongest passage | Read `peak_level`, `peak_start_s`, `peak_end_s` on `track.energy` for up to 15 s | Use `maximum` or dBFS | Check a short recording and absent legacy fields |
| 20 | Which public API should I use for repeated analysis? | Performance · Adjust thresholds in memory | `prepare(path).analyze(Settings(...))` for new settings, `cache_dir` for identical file runs | Assume incremental settings or cache PCM | Compare snapshots with fresh results |
| 21 | How do I share PCM buffers across processes? | API · Decode directly into shared memory | Pass `shared_memory=block` and a contiguous array, close and unlink after `analyze_pcm_batch` | Release memory before return | Run the shared PCM example and check cleanup |
| 22 | How do I follow tempo changes without overriding the BPM? | API · Follow a changing tempo | Compare `track.summary().bpm`, `track.bpm.average` and `track.at(t).bpm` across sections and ramps | Force a fixed BPM to find changes | Check a synthetic step and ramp |
| 23 | How do I distinguish integrity warnings from errors? | JSON · Integrity warnings | Inspect `row.track.integrity` after checking for failure | Count every warning as fatal | Compare a recovered gap with unreadable input |
| 24 | How do I exchange JSON Lines with a persistent worker? | Worker · Requests and replies | Start `soniccontour --serve --summary`, flush JSON Lines, check rows and shutdown totals | Infer row success from `ok` or double-count shutdown | Replay the CPU transcript |
