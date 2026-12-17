# Roadmap

Release timing depends on validation and review.

| Milestone | Work and completion criteria |
| --- | --- |
| 0.1.0 | Analyze MP3s offline on Windows and Linux. Save tempo, key and intensity changes as JSON and query them by playback position. |
| 0.2.0 | Evaluate [loudness compensation](#loudness-compensation). |
| 0.3.0 | Review half-time and double-time estimates, transient tempo changes, conflicting tonal centers and major versus relative minor ambiguity. Calibrate confidence reporting against held-out tracks. |
| 0.5.0 | Add batch processing and cache invalidation for changed audio, settings or analysis versions. |
| 1.0.0 | Define compatibility guarantees for the Python API, CLI and JSON format. Evaluate distribution through PyPI. |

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

## Live integration

Measure player and decoder time offsets, handling of delayed OSC packets, pitch changes and hardware behavior with the real receiving application before relying on live cues.
