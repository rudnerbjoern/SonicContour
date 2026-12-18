# Roadmap

The primary goal is offline BPM, key and energy analysis for individual
songs and music libraries. Playback and lighting integrations remain optional.

See the [changelog](CHANGELOG.md) for changes by version and the
[latest GitHub release](https://github.com/rudnerbjoern/SonicContour/releases/latest)
for published packages. Planned milestones depend on validation and review.

| Milestone | Status | Scope |
| --- | --- | --- |
| 0.1.0 | Released | Analyze MP3s offline on Windows and Linux. Save tempo, key and intensity changes as JSON and query them by playback position. |
| 0.2.0 | [Released](https://github.com/rudnerbjoern/SonicContour/releases/tag/v0.2.0) | [Faster analysis](#faster-analysis), reusable features, batch processing, optional caching and release automation. |
| 0.3.0 | [Released](https://github.com/rudnerbjoern/SonicContour/releases/tag/v0.3.0) | [Multi-format analysis and library summaries](#music-library-and-individual-tracks), energy scores, listening room and interactive demo. |
| 0.4.0 | Planned | Review [tempo and key estimates](#tempo-and-key-estimates), confidence and [energy calibration](#ongoing-listening-validation) on held-out music. |
| 0.5.0 | Planned | Reduce [uncached analysis time](#uncached-analysis-time) for a four-minute track to under 500 ms. |
| 1.0.0 | Planned | Define compatibility guarantees for the Python API, CLI and JSON format. Evaluate distribution through PyPI. |

## Music library and individual tracks

SonicContour 0.3.0 includes the following capabilities.

- [x] Analyze mono and stereo MP3, WAV, FLAC, AIFF and Ogg Vorbis in the
  same batch. Read [format, codec and bit depth](docs/json.md#file) from
  the recording and keep earlier analysis files readable.
- [x] Offer the same [compact catalog entry](docs/json.md#track-summary)
  in Python, the CLI, batch output and the listening room.
- [x] Report a separate [sorting score](#loudness-compensation) and locate
  the [strongest 15 seconds](#peak-energy) of a recording.
- [x] Open the [listening room](docs/listening.md) in detailed analysis mode.
  Support blind comparisons, a local playback fallback and optional lighting.
- [x] Share **Neon Tides** between the listening room and the interactive
  [project site](README.md#github-pages). Provide local preview and downloads.

### Publication and future formats

- [ ] After the repository becomes public, [enable GitHub Pages](CONTRIBUTING.md#github-pages)
  and verify playback, section jumps and downloads on the deployed site.
  This is independent of the Python package release.
- [ ] Evaluate AAC and ALAC, including M4A containers, on Windows and Linux.
  Check decoder availability, metadata, timing and packaging before adding support.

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

Use `energy.normalized_level` to sort recordings by intensity. The original
`energy.global_level`, local energy curve and lighting stages stay available
on their existing scale. See [how the score works](docs/algorithms.md#sorting-by-energy).

- [x] Compare 0%, 25%, 30% and 35% compensation with a fixed reference.
  Test stronger rhythm, kick and bass weights individually and together.
- [x] Add a separate sorting score with 35% compensation and the original
  rhythm weights. Expose both scores in Python, JSON and the listening room.
- [x] Check that the local curve, transition timing, held lighting stages
  and time at levels 9 and 10 match the original analysis at the same input level.

## Peak energy

- [x] Compare 5, 10, 15, 20 and 30 second windows. Report the strongest
  [15-second passage](docs/algorithms.md#peak-energy) and its source times.
- [x] Keep the result independent of overview spacing, lighting thresholds
  and the sorting score. Add a direct jump in the listening room.

## Ongoing listening validation

Continue these checks across releases. They inform future calibration and
do not block 0.3.0. Keep the recordings used for validation separate from
the music used to tune the analysis.

- [ ] Collect [blind ratings](docs/calibration.md) on fresh recordings before
  revealing either score. Compare the ratings with both whole-track scores
  afterwards, including quiet masters where the sorting score can exceed
  the local peak.
- [ ] Check whether the loudness reference transfers across music collections.
  Review changes to the local energy curve or upper scale separately.
- [ ] Check whether listeners identify the same peak passages across styles,
  including short drops, long builds and recordings with several climaxes.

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

## Optional MP3 tag writing

- [ ] Start with optional ID3 updates for BPM, key and overall energy in MP3
  files. Keep analysis read-only by default.
- [ ] Assess equivalent metadata fields in other supported formats separately.
- [ ] Preview proposed changes and let users choose which existing values to
  replace. Preserve the audio, artwork and unrelated tags.

## Optional lighting plan

- [x] Preview the [multi-fixture lighting plan](docs/integrations/lighting-plan-v1.md)
  on the [virtual stage](docs/listening.md#virtual-stage) with independent
  group controls and repeatable playback, seeks and loops.
- [ ] Evaluate it with the [lighting presets](docs/integrations/lighting-presets-v1.md)
  on drops, gradual builds and quieter phrases before considering a separate export.

## Live integration

Live validation is independent of the release schedule. Follow the [djay OSC rehearsal steps](docs/integrations/djay-osc.md#rehearse-before-enabling-output) with the receiving application.

Measure player and decoder time offsets, handling of delayed OSC packets, pitch changes and hardware behavior with the real receiving application before relying on live cues.
