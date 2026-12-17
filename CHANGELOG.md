# Changelog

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
