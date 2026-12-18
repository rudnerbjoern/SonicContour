# Changelog

## Unreleased

- Made **Neon Tides** the default song in the listening room. **Load demo** returns to the same track after opening another MP3.
- Added a GitHub Pages project site with a local preview and an interactive, synthesized house track. Jump between five sections and download the MP3 or its analysis.
- Added live percentages beside the virtual stage controls, including the direction of each strobe accent.
- Added `Track.summary()`, `--summary` and **Save summary** for compact music library records.
- Made detailed analysis the default in the listening room. Lighting controls load on demand.
- Added an optional [virtual stage](docs/listening.md#virtual-stage) with five fixture groups, gradual builds and full-stage changes on strong steps in the listening room.
- Added [versioned lighting presets](docs/integrations/lighting-presets-v1.md) and a rehearsal guide for reducing rapid changes between adjacent stages.
- Added `energy.peak_level` and source times for the strongest 15-second passage. Select its time range in the listening room to jump there.
- Added mouse, keyboard and touch help for all five detection settings.
- Added `energy.normalized_level` for sorting tracks with partial loudness compensation. The original track score, playback queries and lighting exports stay unchanged. Reanalyze older files to populate the new field.
- Added [blind A/B reviews](docs/calibration.md) with passage loops, separate intensity and lighting judgments, and local review files.
- Added offline experiments for loudness and rhythm weighting, a generated benchmark and evaluation on held-out recordings.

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
