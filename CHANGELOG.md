# Changelog

## Unreleased

- Support CPU analysis on macOS with Apple silicon. Batch scheduling uses native memory statistics, and benchmarks report peak memory in MiB and read current listening room results.
- Keep a CLI worker running with `--serve` to reuse CPU pools and warm up optional CUDA across JSON Lines requests. Python and C# examples demonstrate library imports.
- Accelerate loudness, resampling, spectra and local tempo correlations with optional NVIDIA CUDA. Python and the CLI support automatic, CPU and CUDA modes with separate cache entries. Python applications can warm up a shared GPU worker in the background, reuse it across batches and release it explicitly or after an idle timeout. The listening room lets you switch devices and compare CPU and CUDA analysis times on the same recording.
- Speed up large uncached batches with reusable worker processes and per-file memory checks. Select threads or processes in Python or the CLI. The MP3 benchmark compares automatic scheduling with fixed worker limits and checks ordered results against full analysis JSON.
- Publish merged releases from `main` so protected TestPyPI and PyPI environments accept the deployment. Regression tests cover release PRs, unrelated pushes and rejected deployment refs.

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
