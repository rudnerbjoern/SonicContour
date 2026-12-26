# Changelog

## Unreleased

- [Integration guides](docs/python-api.md) now cover catalog imports, playback,
  lighting and saved analyses with tested examples. Context7 configuration
  selects the public guides and excludes development and website templates.

## 0.7.0 — 2026-12-25

### Breaking changes

- **[Tempo settings](docs/algorithms.md#isolated-pulses-and-tempo-changes)**

  JSON readers must accept `null` in `settings.tempo_percent` and `settings.tempo_seconds` for automatic thresholds. To keep the previous limits, set `tempo_percent=5` and `tempo_seconds=8`.

- **[Batch reports](docs/json.md#batch-reports)**

  The CLI now returns a JSON object. Read rows from `results` instead of the root array. Python batch functions return an iterable `BatchReport` with `results` and `integrity_summary`.

### Other changes

- [Tempo detection](docs/algorithms.md#tempo) follows short changes in regular pulses, recovers isolated beats across breaks and refines gradual transitions. It checks quiet offbeats and band accents to distinguish counting rates. The longest stable section supplies the catalog BPM, and competing subdivisions lower quality. Tests cover ambiguous accents, timing, preferred counts and noise.
- Compare [tempo estimates](docs/tempo-benchmark.md) from SonicContour, Ellis and three isolated Essentia methods on identical PCM. Diagnose catalog errors, alternatives, periodicity, beats and transitions on synthetic or independently labeled inputs, including local GTZAN, Ballroom, GiantSteps Tempo v2 and Harmonix imports. Select recordings from one local library or Windows UNC share for blind review, controlled signal changes and CPU/CUDA comparisons. Tests cover timing, split isolation, privacy, failures and repeatability.
- Report integrity warnings by severity for MP3, WAV, AIFF, FLAC and Ogg Vorbis. Keep usable results when frames are missing, the stream length is unknown or only part of a recording decodes. The persistent worker reports integrity totals for each request and the whole import at shutdown. Tests cover truncated and tagged recordings, mixed imports, worker totals and saved results. Requires Pydantic 2.12 or later within v2.
- Auto now tries the same CUDA operations as explicit GPU mode for single inputs and batches, including decoded PCM. It falls back to CPU if CUDA is unavailable or fails. Tests cover GPU equivalence, CPU retry and cache separation.
- Size the CUDA memory pool from free GPU memory at startup, leaving at least one third outside the pool. Windows also checks device-wide availability when supported. Tests cover smaller GPUs and missing driver information.
- Compare computers with one PCM benchmark covering up to 128 inputs per batch and four-hour CUDA inputs. The benchmark compares worker limits on identical inputs and reports the fastest tested limit per mode. Tests check repeatability, resource limits and report validation.

## 0.6.0 — 2026-12-23

- Analyze decoded mono or stereo float32 audio with `PCMSource`, `analyze_pcm()`, `prepare_pcm()` and `analyze_pcm_batch()`. Process batches can reuse caller-owned shared memory. Tests compare complete file and PCM results and check memory ownership and CPU fallback.
- Run automatic checks on Linux and Windows. Native macOS checks are available on demand, so runner shortages no longer delay pull requests or releases. After a merge, reuse successful Windows checks for identical files and publish release packages from the matching Linux run on `main`.

## 0.5.0 — 2026-12-22

- Analyze music on macOS with Apple silicon using the standard CPU installation. Batch scheduling reads native memory statistics on macOS, Linux and Windows.
- Process large collections with `analyze_batch()` or `--batch`. Automatic scheduling selects threads or processes and limits concurrent files using CPU and memory estimates. Results retain input order and per-file errors.
- Keep a [CLI worker](docs/worker.md) running with `--serve` to reuse CPU pools and GPU resources across JSON Lines requests. Python and C# examples demonstrate imports in small batches.
- Install `soniccontour[cuda]` on compatible Windows or Linux systems to accelerate loudness, resampling, spectra and local tempo calculations. Python and the CLI support automatic, CPU and CUDA modes. Python applications can warm up CUDA in the background and release it explicitly or after an idle timeout.
- Compare CPU and CUDA analysis times in the listening room. The playback controls now include the volume slider. The website demo no longer shows a spurious spike at the end of the chorus.
- Compare automatic scheduling with fixed worker limits in the MP3 benchmark. The benchmarks report peak memory on all three platforms and support the current listening room results.
- Fix release publishing by using the packages verified on `main` after a release PR merges. The workflow checks both files on TestPyPI before publishing them to PyPI.

The analysis format stays at **1.0**. Existing exports remain readable. The package version is part of the cache key, so the first analysis after upgrading creates a new cache entry when caching is enabled.

## 0.4.0 — 2026-12-18

- Stabilize listening room tests by checking rejected requests before uploading audio or JSON.
- Explore *Neon Tides* in the [online demo](https://rudnerbjoern.github.io/SonicContour/#demo) without installing SonicContour. The [virtual stage guide](docs/integrations/lighting-plan-v1.md) explains how each fixture group responds to the music.
- Publish the GitHub release wheel and source archive to TestPyPI, then verify both SHA-256 checksums before publishing to PyPI. Automated tests cover conflicting files and incomplete uploads.
- Install SonicContour with `python -m pip install soniccontour`. The README and website use the same command, and the [PyPI project page](https://pypi.org/project/soniccontour/) links to the demo, guides, source, issues and changelog.
- Restore automatic pull request labels for branches in the same repository. The labeler skips forks and Dependabot.

## 0.3.0 — 2026-12-18

- Analyze WAV, FLAC, AIFF and Ogg Vorbis alongside MP3 in Python, the CLI, mixed batches and the listening room. Full results include the detected format, codec and bit depth when available. Earlier 1.0 analyses still load.
- Export compact library records with `Track.summary()`, `--summary` or **Save summary**.
- Sort tracks by `energy.normalized_level` with partial loudness compensation. Find the strongest 15-second passage with `energy.peak_level` and its timestamps, or jump to it in the listening room. Reanalyze older files to populate these fields. The original energy score is unchanged.
- The listening room opens in detailed analysis mode and offers mouse, keyboard and touch help for all five detection settings. Lighting controls load on demand.
- Explore **Neon Tides** in the listening room and the [local preview of the GitHub Pages site](CONTRIBUTING.md#github-pages). Jump between five sections or download the MP3 and its analysis.
- Preview five fixture groups on the optional [virtual stage](docs/listening.md#virtual-stage) with live levels and strobe direction. Use the [lighting presets and rehearsal guide](docs/integrations/lighting-presets-v1.md) to reduce rapid changes between adjacent levels.
- Compare energy and lighting in [blind A/B reviews](docs/calibration.md) with passage loops and locally saved ratings. Evaluate loudness and rhythm weighting on a synthetic benchmark and held-out recordings.
- Fixed VS Code test discovery on Windows and conflicting Pylance settings. Strict type checks now cover the listening room and both demo generators.
- Expanded tests for CLI startup and batch memory limits. VS Code coverage now counts only the production package, including unexecuted modules.

## 0.2.0 — 2026-12-17

- Added `prepare()` for repeated analysis and reused decoded audio and waveform
  peaks in the listening room.
- Added opt-in local result caching and ordered multi-file analysis through
  `analyze_batch()` and `--batch`. See the [performance guide](docs/performance.md).
- Overlapped loudness measurement with feature extraction and deferred numerical
  imports for saved results and cache hits.

- Added a [release preparation script](CONTRIBUTING.md#publish-a-github-release)
  that checks version updates in a temporary checkout before opening a pull request.
- Added [commit-message guidelines](.github/commit-message-instructions.md)
  for contributors, coding agents and the release helper.
- Updated the [roadmap](ROADMAP.md) to reflect completed batch processing and
  caching and the next validation and performance goals.

## 0.1.0 — 2026-12-17

SonicContour's first release lets you analyze an MP3 offline and use the saved
result to follow changes in musical intensity during playback.

### Audio analysis

- Analyze a track with the [Python API](docs/python-api.md) or the
  [command line](docs/cli.md) without modifying the source file.
- Measure global and local energy on a 1–10 scale, plus relative intensity
  and rhythmic activity on a 0–100 scale.
- Detect abrupt steps, gradual ramps and longer energy trends. Each change
  includes its timing, direction, magnitude and estimated persistence.
- Estimate main and average BPM, track tempo changes and report alternative
  pulse rates. Set a preferred BPM range or supply a known tempo.
- Identify musical keys, key changes and Camelot codes. Inspect sample rate,
  channel count, bitrate, duration, RMS, integrated loudness and sample peak.

### Playback and lighting

- Save and reload a [JSON analysis](docs/json.md) using schema version `1.0`.
  Query the current state, active trend and upcoming changes by position in
  the original recording, including after seeks and loops.
- Export ten integer [lighting levels](docs/cli.md#lighting-export) with
  adjustable hysteresis to reduce rapid switching near level boundaries.

### Examples and listening tools

- Play a synthetic demo in the [listening room](docs/listening.md), mark
  changes by ear, compare their timing with detections and preview lighting
  levels. Adjust thresholds and reanalyze without losing your marks.
- Use the [djay Pro example](docs/integrations/djay-osc.md) to query a saved
  analysis from decoded OSC messages, including playback position and loops.
