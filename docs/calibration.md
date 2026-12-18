# Blind energy comparison

Use this opt-in experiment to ask whether a score reflects musical drive. The
control is the current analysis of the recording. The challenger adjusts the contribution of
loudness, rhythmic activity or bass. Both previews use the **same audio**.
Switching A/B changes the analysis and lighting preview while playback continues.

The standard analysis also reports a separate `normalized_level` for sorting.
This experiment compares changes to `global_level` and the local curve.
The sorting score stays fixed and hidden throughout the review.

## Try two recordings

From a source checkout with the [locked environment](../README.md#try-it-locally), run

```sh
uv run --locked python -m examples.listen
```

1. Click **A/B review** on the demo **before** opening your first recording. The demo
   shows estimates at startup, so it is for practice. Open a fresh recording
   with the review panel active. Look for **Calibration**. Use **Practice only**
   to explore freely. Practice reviews are excluded from blind scoring.
2. Listen at a consistent perceived volume. Record any manual adjustment in
   **Level adjustment**. Rate the whole track from 1 to 10. A few peak seconds
   need not determine the global rating.
3. Pick a quiet, a typical and a peak passage. Use **Set in** and **Set out**
   or enter source seconds. Give each passage a whole-number rating and click
   **Add passage**. Click its loop button to repeat it. Click again to stop
   looping. Browser seeks are approximate.
4. Mark abrupt changes with **M** and both ends of a ramp with **R**. Choose
   passages with enough context on either side. Check **All rated passages
   fully marked** only if you annotated every change in every rated passage.
   Otherwise the report leaves timing evidence open.
5. For calibration you can **Save review** now. To practice the comparison,
   try the example target of −14 LUFS and 30% compensation. Click **Lock
   ratings & compare**, then **A** or **B** while a passage loops. Try both
   **Lighting levels** and **Detailed analysis**. Use **Light preview** for
   the integer stages. The recording, playhead and markers are shared.
6. Judge **Intensity** and **Light timing** independently. Choose **Equivalent**
   or **Unsure** when appropriate. Click **Reveal** to see the assignment.
   The active curve is solid and the alternate dashed. Open **Lighting and
   timing details** to inspect crossings, annotated events and clipping.
   Use **Save review** and keep the downloaded `.review.json` with that recording.
7. Reload the review with the same recording and settings. Check the passages,
   marks and assignment. Repeat with a second recording. Include both in the
   calibration group if the ratings were blind.

A/B assignment is randomized locally. The review file contains the assignment,
so keep it closed during scoring. Revealing estimates before rating or revising
after preview flags the review for practice within the session. A new browser
session cannot know which recordings you have heard. Keep a log of prior
exposure. A saved review binds the settings and SHA-256 digest of the complete
file, including tags. A temporary re-encode or a metadata edit changes that digest.

Summary, analysis and lighting exports are hidden during comparison. Close A/B
to return to the original result. Regular marks files retain their existing
format. Only the latest prepared snapshot is available to the loopback server.
If another tab replaces it, reopen the recording and restore your review.

## Calibrate and freeze a challenger

Use one manifest per listening study. Start with **12 calibration and 12 new
evaluation tracks** from different styles and mastering levels. Pick one version
of each song. Use the same anonymous group ID for related edits and alternate
masters so duplicates are rejected. The software can catch reused IDs, paths
and exact recording bytes. You must identify related music. Keep previously
auditioned material on the calibration side.

Create a private folder outside the repository. Keep audio, manifests,
reviews, frozen plans and reports there. Do not share paths, recording hashes,
notes or machine-specific measurements. The following small example shows
the structure of `split.json`. Extend both lists before fitting. Paths are
relative to the manifest. Each group, audio path and review path must be unique.
The evaluation paths can be declared before those reviews exist.

```json
{
  "calibration": [
    {"group": "c01", "audio": "c01.mp3", "review": "c01.review.json"},
    {"group": "c02", "audio": "c02.mp3", "review": "c02.review.json"}
  ],
  "evaluation": [
    {"group": "e01", "audio": "e01.mp3", "review": "e01.review.json"}
  ]
}
```

From the project root, substitute your private folder for `../study`.

```sh
uv run --locked python -m examples.calibration fit ../study/split.json ../study/plan.json ../study/trials.json
```

Only calibration files are opened. Give all recordings the same detection
settings and hysteresis (default 0.2). The tool uses the median finite integrated
LUFS of the eligible calibration recordings, one vote each. It recomputes all
variants against the blind ratings, independent of any preview used in practice.

- Compare 0%, 25%, 30% and 35% compensation with unchanged weights.
- Compare rhythm, kick, bass and all three together at +10% each, first without
  compensation and then with the best eligible nonzero fraction.
- Exclude trials with detector changes or reversed events. Rank by mean passage
  error, then whole-track error, then fewer adjustments and a lower fraction.
  The best alternative is saved even if the control wins. Check
  `calibration_beats_control` before interpreting the result.

The frozen plan includes the selected variant, target, settings, revision,
selection rule, calibration digests and manifest fingerprint. Preserve the plan
and original split. Changing files or thresholds after seeing evaluation results
requires a new study with fresh held-out recordings.

## Evaluate the fixed plan

Keep A/B review active while opening a new evaluation track. Load
`plan.json` with **Load plan** and verify **Frozen comparison** before collecting
the blind ratings. Keep the same thresholds and hysteresis throughout. If they
differ, leave A/B and match the settings on a practice recording first.
Review all three passages, complete both judgments, reveal and save. Store the
review at the path declared in the manifest. Repeat without tuning the variant.

```sh
uv run --locked python -m examples.calibration evaluate ../study/split.json ../study/plan.json ../study/report.json
```

The command checks the plan fingerprint, settings, assignment data, split
and recording digests. Edited reviews are excluded. Both commands require fresh
output filenames. Keep each report for reproducibility. Fingerprints check
consistency and cannot authenticate a listener or prevent deliberate editing.

### Read the scorecard

The median detailed level is sampled every 10 ms from passage start up to
but excluding the end. Average absolute errors within a recording first, then
across recordings. The global error compares the detailed global level with the
whole-track judgment. High-passage error covers passages rated 9 or 10.
Identical held timelines are counted separately from timing preferences.

Only completely annotated ranges count for event timing. Overlapping ranges
are merged. Match the closest step or ramp once within each range. The limits
are ±0.25 s per step and ±1 s for **each** ramp end. A match up to twice the
limit counts as off target. Report unmatched marks and events as misses and
extras. Positive errors are late. Compare lighting stages separately by the
direction and half-level boundary crossed within one second. Reversals within
250 ms merit inspection. Durations at levels 9 and 10 integrate held intervals
through the end of the recording.

The pilot requires at least 0.2 levels less passage error, no increase in global
error, more intensity wins than losses, unchanged detector timing and no worse
lighting detection or timing errors. A timing vote in favor of the control
across more recordings also blocks a recommendation. Review every lost switch,
new reversal, flat contour and saturated result. The report flags lost crossings
within 250 ms of a marked step or within a marked ramp plus one second on either side. An incomplete pilot, missing timing evidence
or conflicting observations favor the control. Even a passing report requires
an owner decision. No command changes defaults.

## Reproduce the engineering checks

```sh
uv run --locked python -m examples.calibration_benchmark
uv run --locked python -m examples.benchmark
```

The first command prints a JSON comparison of 14 synthetic recordings across
20 combinations. It uses a fixed demonstration target of −14 LUFS, 120 BPM
and 0.2 hysteresis. It checks control identity and detector invariance. Inspect
`gain_spread`, the sparse and dense pair, the four-beat burst, the annotated
build and drop, and the plateau near the ceiling. Compare errors to independent
annotations even when both variants agree. The second command measures the
[standard four-minute analysis](performance.md#measure-a-change). Neither
command provides human ratings.

For a track with a finite measurement the offset is
`fraction × (target LUFS − measured LUFS)` in dB. It affects the absolute
loudness term before clipping. At 30%, a track 5 LU below target receives
+1.5 dB in that term. Missing loudness yields zero offset. Inspect large
corrections on very quiet material. Rhythm and kick multiply the original
1.35 and 2.5 contributions before activity saturation. Bass multiplies
both referenced low-band terms, originally weighted 0.09 and 0.085.
The report separates existing and newly saturated activity windows. It
keeps the original reported activity, relative intensity, detector windows
and audio measurements. The challenger recomputes absolute levels and trends
using the original 78/22 blend and the 60th percentile of the longer windows.
No additional upper-scale curve is fitted without listener evidence.

## Private report template

| Evidence | Record for each comparison |
| --- | --- |
| Study | Revision, plan ID, listener, calibration and evaluation counts, exclusions |
| Scores | Passage, global and high-passage errors for each variant and per-track outliers |
| Preferences | Intensity and timing wins, ties, unsure votes and identical timelines |
| Timing | Median and worst error for steps and both ramp boundaries, misses, extras and off-target counts |
| Lighting | Seconds and percentage at 9 and 10, lost or shifted crossings, rapid reversals |
| Diagnostics | Gain spread, large corrections, saturation, collapsed events and changed trends |
| Performance | Platform, CPU, median score and comparison time, baseline and peak memory |
| Decision | Keep control or review with owner, unresolved regressions and missing evidence |
