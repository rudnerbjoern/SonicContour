# Roadmap

See the [changelog](CHANGELOG.md) for changes by version and the
[latest GitHub release](https://github.com/rudnerbjoern/SonicContour/releases/latest)
for published packages. Planned milestones depend on validation and review.

| Milestone | Status | Scope |
| --- | --- | --- |
| 0.1.0 | Released | Analyze MP3s offline on Windows and Linux. Save tempo, key and intensity changes as JSON and query them by playback position. |
| 0.2.0 | Implemented | [Faster analysis](#faster-analysis), reusable features, batch processing, optional caching and release automation. |
| 0.3.0 | Planned | Evaluate [loudness compensation](#loudness-compensation) and calibrate energy ratings against listener judgments. |
| 0.4.0 | Planned | Review [tempo and key estimates](#tempo-and-key-estimates) and calibrate confidence reporting. |
| 0.5.0 | Planned | Reduce [uncached analysis time](#uncached-analysis-time) for a four-minute track to under 500 ms. |
| 1.0.0 | Planned | Define compatibility guarantees for the Python API, CLI and JSON format. Evaluate distribution through PyPI. |

## Faster analysis

- Measure loudness in parallel with musical feature extraction. Decode the
  recording once for both analysis and waveform display in the listening room.
- Reuse features with `prepare()` when adjusting energy thresholds.
- Analyze multiple files with `analyze_batch()` or `--batch`. Limit concurrent
  workers by CPU and memory and report errors per file.
- Reuse optional cached results while the audio, filename, settings, package
  version and analysis revision match.

See the [performance guide](docs/performance.md) for examples and benchmarks.
The [release helper](CONTRIBUTING.md#publish-a-github-release) checks version
updates in a temporary checkout before opening a release pull request.

## Loudness compensation

Evaluate whether partial loudness compensation improves perceived energy
ratings across recordings while preserving the timing of lighting changes.

- [ ] Compare the current analysis with 25%, 30% and 35% compensation. Apply
  that fraction of the gain in dB needed to reach a common LUFS target.
  Choose the target on calibration tracks and keep it fixed for evaluation.
- [ ] Test stronger weighting of rhythmic density, kick attacks and bass
  presence separately and in combination with compensation. Recalibrate
  the upper end of the 1–10 scale against listener ratings.
- [ ] Keep the existing transition detector on the original signal. Compare
  global ratings, energy curves, time spent at lighting levels 9 and 10
  and the timing of lighting changes against the current defaults.
- [ ] Compare the settings on held-out tracks in the [listening room](docs/listening.md).
  Adopt new defaults only if listener agreement improves without degrading
  transition timing or increasing missed and extra changes.

## Tempo and key estimates

- [ ] Complement the [synthetic tests](tests/README.md) by reviewing held-out
  recordings for half-time and double-time estimates and brief tempo changes.
- [ ] Review conflicting tonal centers and ambiguity between a major key and
  its relative minor.
- [ ] Compare reported confidence with the accuracy of tempo and key estimates
  on recordings kept separate from calibration.

## Uncached analysis time

Aim for a median `uncached_ms` below 500 ms on the generated four-minute stereo
MP3 in the [benchmark](docs/performance.md#measure-a-change). Record the hardware
and operating system for each run. Report cold process startup separately.
This is an engineering target and will vary with the hardware.

Compare detailed and lighting results, including transition timestamps, against
the baseline. Track peak memory alongside runtime on Windows and Linux.

## Live integration

Live validation is independent of the release schedule. Follow the [djay OSC rehearsal steps](docs/integrations/djay-osc.md#rehearse-before-enabling-output) with the receiving application.

Measure player and decoder time offsets, handling of delayed OSC packets, pitch changes and hardware behavior with the real receiving application before relying on live cues.
