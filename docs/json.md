# JSON reference

The package release and the analysis format evolve independently.
For example, SonicContour 0.7.0 reads and writes full tracks with
`schema_version` equal to the string `"1.0"`. Read the installed release
with `importlib.metadata.version("soniccontour")`. A full track does not
identify the package that produced it. Store that version separately if
you need provenance. The lighting export has its own `format` identifier.
Summaries and batch envelopes have no track schema version of their own.

- [Complete synthetic example](../tests/fixtures/demo-v1.json)
- [Machine-readable schema](../src/soniccontour/track.schema.json)
- [Python serialization and loading](python-api.md#serialization)

The CLI writes one UTF-8 JSON document for a single recording or one
[batch report](#batch-reports) for `--batch`. The [persistent worker](worker.md) uses JSON Lines,
one reply per request. Export the schema for a single track with
`soniccontour --schema`. The playback and OSC examples print individual
state and event objects on separate lines.

## Load and validate a saved analysis

Use the installed package and a full track export named `analysis.json`.
No source audio is needed. A summary, lighting export or entire batch
cannot be loaded as a `Track`.

```python
from importlib.metadata import version
from pathlib import Path

from soniccontour import Track

try:
    track = Track.from_json(Path("analysis.json").read_bytes())
except OSError as error:
    raise SystemExit(f"Cannot read analysis: {error}") from error
except ValueError as error:
    raise SystemExit(f"Invalid or incompatible track: {error}") from error

print(version("soniccontour"), track.schema_version)
print(track.summary().normalized_energy)
payload = track.to_json()
```

The schema describes structure. Python validation also checks relationships
such as peak boundaries and tempo point ordering. Unknown fields and
nonfinite numbers are rejected. Keep arrays in source order even where
the loader does not check ordering. `track.to_json()` omits unset defaults
when re-exporting an older result. For a dictionary with the same selection
use `track.model_dump(mode="json", exclude_unset=True)`.

### Missing fields and null measurements

- Required nullable fields include `file.title`, `artist`, `bitrate_kbps`,
  `rms_dbfs`, `peak_dbfs`, `integrated_lufs`, `bpm.average`, section BPM,
  global key name and Camelot code, change `rate_per_s` and issue `byte_offset`.
  Preserve their keys even when the value is `null`.
- Missing encoding fields, `bpm.main`, `energy.normalized_level` and peak
  measurements load as `None`. A measured peak requires all three values
  and `0 <= peak_start_s < peak_end_s <= file.duration_s`. Reanalyze to
  add missing scores. A global energy fallback changes the comparison.
- Omitted ramps, tempo alternatives and trends default to empty tuples in
  Python. Omitted section kind defaults to `stable`. Absent relative change
  anchors can require an estimate from the level and relative scale.
  Unavailable `integrity` and `missing_bytes` are omitted on export.
- The `settings` object is required. Omitted options take their [defaults](cli.md#settings).
  Tempo ramps default to `kind="ramp"` and energy and lighting trends to
  `kind="trend"`. The lighting model defaults an omitted `format` to
  `soniccontour-lighting-v1`. Preserve the discriminator when exporting.

## Upgrading

When moving from 0.6 to 0.7, keep reading `schema_version` as `"1.0"`.
The [frozen example](../tests/fixtures/demo-v1.json) still loads. Opening a
saved analysis preserves its estimates. Reanalyze the audio to apply the
new tempo detection. If you use the [optional cache](performance.md#optional-result-cache),
the first run after upgrading creates a new entry.

| Integration | Change in 0.7 | What to update |
| --- | --- | --- |
| Full track JSON | Automatic tempo thresholds are `null` | Allow a positive number or `null` independently for `settings.tempo_percent` and `settings.tempo_seconds`. Numeric values still set explicit limits. |
| CLI `--batch` | An object replaces the root array | Iterate `results` and read `integrity_summary` once per batch. A single input without `--batch` still returns the individual result. |
| Python file and PCM batches | Both return an iterable `BatchReport` | Keep iterating the report or use `report.results` for the tuple of rows. Read totals from `report.integrity_summary`. |
| Persistent worker | Analysis and shutdown replies include totals | Use the [shutdown reply](worker.md) for the entire import. Adding it to the individual batch counts would count each input twice. |

For a library containing exports from both versions, read the rows of a
[CLI batch](cli.md#multiple-files-and-optional-caching) saved as `library.json`.
The envelope check works for all three export modes. Decode a successful
full track dictionary with `Track.model_validate(row["track"])`.

```python
import json
from pathlib import Path

report = json.loads(Path("library.json").read_text(encoding="utf-8"))
rows = report if isinstance(report, list) else report["results"]
for row in rows:
    if row["error"] is not None:
        print(row["path"], row["error"])
    elif row["track"].get("integrity"):
        print(row["path"], row["track"]["integrity"]["issues"])
```

A successful row can carry warnings. Allow the optional `integrity` field
on full tracks, summaries and lighting exports. Each issue includes a
`severity`. If a development build saved issues without a severity,
reanalyze those recordings before importing them.

## Track summary

Use `soniccontour song.mp3 --summary` or `track.summary()` for a compact
catalog entry. Export its schema with `soniccontour --summary --schema`.
All eight keys are required in current summaries. Unavailable measurements are `null`.
Use `TrackSummary.model_validate_json(data)` for one such export. An older
summary missing required keys needs migration or regeneration from a full track.

| Field | Source in a full analysis |
| --- | --- |
| `bpm` | `bpm.main`, falling back to `bpm.average` |
| `key` | `key.name`, including major or minor |
| `camelot` | `key.camelot` |
| `energy` | `energy.global_level`, whole-track intensity from 1 to 10 |
| `normalized_energy` | `energy.normalized_level`, sorting score from 1 to 10 |
| `peak_energy` | `energy.peak_level`, strongest passage from 1 to 10 |
| `duration_s` | `file.duration_s`, seconds |
| `lufs` | `file.integrated_lufs`, integrated loudness in LUFS |

A summary preserves analysis precision. Use the complete `Track` JSON for
playback queries, detailed transitions and optional lighting calculations.
All three exports include the optional `integrity` field when present.

## Batch reports

Every batch returns an object with `integrity_summary` and `results`.
Applications that previously read a root array should iterate `results`.
Each row retains its `path`, `track` and `error` in input order. The same
report structure applies to full, summary and lighting exports. For example,
an import with three inputs, one failed file and two issues on a single
usable recording has this `integrity_summary`.

```json
{
  "total_inputs": 3,
  "failed_inputs": 1,
  "warned_inputs": 1,
  "total_issues": 2,
  "by_severity": {"low": 0, "medium": 1, "high": 1},
  "by_code": {"invalid_mpeg_header": 1, "truncated_mp3_frame": 1}
}
```

Duplicates count separately. A failed input has no track. A warned input
has a usable track with one or more issues. Both breakdowns count issues.
All severity levels appear even when zero. Only observed codes appear.
Decoded PCM has no container to inspect, so its counts cover inputs and
failures with zero integrity warnings.

## Integrity warnings

If the decoder reports an unknown length, SonicContour reads blocks of
1,024 sample frames. It also retries failed bulk reads in blocks. If the
decoder stops with an error, all measurements describe only the usable
prefix. A warning keeps the analysis in `track`
and leaves `error` at `null`, even at high severity. An input without usable
audio remains a per-file error. For example, inserting 13 bytes after
50 frames of 128 kbit/s MPEG-1 Layer III at 48 kHz gives this field.

```json
{
  "integrity": {
    "status": "warning",
    "issues": [
      {
        "code": "invalid_mpeg_header",
        "time_s": 1.2,
        "byte_offset": 19200,
        "skipped_bytes": 13,
        "recovered": true,
        "severity": "medium"
      }
    ]
  }
}
```

| Severity | Code | Evidence |
| --- | --- | --- |
| Low | `container_size_mismatch` | WAV or AIFF declares more bytes than are present, with no confirmed loss of samples, for example a missing alignment byte |
| Low | `missing_ogg_eos` | No end marker for the first Ogg logical stream |
| Medium | `invalid_mpeg_header` | Two consecutive MP3 frames confirm synchronization after a gap |
| High | `truncated_mp3_frame` | A final MP3 header or frame is incomplete |
| High | `mp3_frame_count_mismatch` | The Xing or Info header indicates a short stream beyond what internal gaps can explain |
| High | `truncated_wav_data`, `truncated_aiff_data` | The WAV (including WAVEX and RF64) or AIFF audio chunk extends past the end of the file |
| High | `flac_sample_count_mismatch` | Fewer decoded sample frames than the known STREAMINFO total |
| High | `truncated_ogg_page` | The final page header, segment table or payload is incomplete |
| High | `partial_decode` | Blockwise recovery yielded samples without a more specific diagnosis |

`time_s` estimates the position from preceding MP3 frames or decoded duration,
rounded to milliseconds. Encoder delay and padding can shift it relative to
a player. `byte_offset` is the zero-based position of the affected frame,
page or file boundary, or `null` if unknown. Only a recovered gap sets
`recovered` to true and has a positive `skipped_bytes` count. When a length
is available, `missing_bytes` gives the shortfall. No file is modified.

Absence of warnings means no issue was recorded. These structural checks
cannot verify all payloads or detect every cut at a complete frame boundary.
MP3 scanning requires standard bitrate indices and excludes trailing ID3v1
and APE tags. Whole-frame loss may be undetectable without a reliable frame
count. A secondary read failure
preserves the analysis and any confirmed gaps.

## Lighting format

The optional lighting export has `format` set to `soniccontour-lighting-v1`. Its `file`,
`settings`, `bpm` and `key` come from the standard analysis. The top-level
`hysteresis` stores the margin. `energy` contains integer `global_level`,
`minimum` and `maximum`, plus `flow`, `changes` and optional `trends`. The global summary rounds
to the nearest integer, with ties rounded up. The extrema describe the held
control levels. Times, durations, rates, thresholds and BPM keep their precision.

Read `flow` in time order. It includes overview times, event boundaries,
interpolated stage crossings and the recording end. Hold `level` from each
point until the next point. A stage crossing between samples can be significant
even when it is absent from the filtered event list. Relative energy and
activity are rounded percentages from 0 to 100. The Python query interpolates
these percentages and rounds the result.

The initial stage is the nearest integer. A margin of 0.2 raises the upward
threshold from 6.5 to 6.7 and lowers the downward threshold to 6.3. With a
positive margin, points within half an energy window of an abrupt step use the corresponding
side of the step to avoid early switching from a blended overview sample.
A step crosses multiple stages at once. A ramp can cross them one by one.

Each retained event keeps the detected start, end, duration and persistence.
`delta` equals integer `after` minus integer `before`. A ramp's `rate_per_s`
uses that difference. Events with zero difference are omitted. Use
`soniccontour --lighting --schema` for the lighting schema. The following
sections describe the standard analysis.

## Top-level fields

| Field | Contents |
| --- | --- |
| `schema_version` | `"1.0"` |
| `integrity` | Optional [source warnings](#integrity-warnings) |
| `file` | Technical measurements and descriptive metadata |
| `settings` | Effective [analysis settings](cli.md#settings) using Python keyword names |
| `bpm` | Track tempo, quality and tempo sections |
| `key` | Track key, quality, alternatives and key sections |
| `energy` | Summary, sampled flow and transitions |

All positions and durations use seconds in the original recording, starting at the first decoded sample. Lists of observations, events and sections are ordered by source time. An empty change list means the analyzer detected no change. Optional measurements use `null` when unavailable. Preserve nullable fields and avoid adding application-specific fields to the schema. Store application state separately.

## File

With `PCMSource`, the name and optional tags and encoding details come
from the caller. An omitted `bitrate_kbps` stays `None` even if `bit_depth`
is supplied. No container or tag reader runs on decoded arrays.

| Field | Unit or meaning |
| --- | --- |
| `name`, `title`, `artist` | Filename and optional title and artist. These can identify the recording. |
| `duration_s` | Decoded duration in seconds |
| `sample_rate_hz`, `channels` | Original sample rate in Hz and number of channels |
| `format` | Detected source format, one of `MP3`, `WAV`, `FLAC`, `AIFF` or `OGG` |
| `codec` | Encoding such as `MPEG_LAYER_III`, `PCM_24`, `FLOAT`, `FLAC` or `VORBIS` |
| `bit_depth` | Source bits per sample for PCM, floating point or FLAC. Null for MP3 and Vorbis. Older analyses may omit all three encoding fields. |
| `bitrate_kbps` | Stream bitrate in kbit/s when available. For PCM files in WAV or AIFF this is sample rate × channels × bits per sample divided by 1000. |
| `rms_dbfs`, `peak_dbfs` | RMS and decoded sample peak in dBFS, or null without a finite level |
| `integrated_lufs` | Integrated loudness in LUFS, or null when unavailable |

## Tempo and key

For [automatic thresholds](algorithms.md#isolated-pulses-and-tempo-changes),
leave both tempo settings unset. To keep the previous step limits, set
`tempo_percent=5` and `tempo_seconds=8`. See [Upgrading](#upgrading) for
the JSON representation.

- `bpm.main` gives the rate of the longest stable section, including tracks with steps alone. Without sections it equals `bpm.average`. Older files can omit it.
- `bpm.average` gives the representative BPM, weighted by duration across sections and ramps. Unknown BPM is null.
- `bpm.changes` contains constant sections with `start_s`, `end_s`, `bpm` and `kind`. A `stable` section can open the track or follow a ramp. A `step` starts a new rate at its boundary. Earlier sections can omit `kind`.
- `bpm.ramps` contains continuous tempo changes. Each has `kind` set to `ramp`, `direction` (`up` or `down`), `start_s`, `end_s` and ordered `points` with `time` and `bpm`. Supply at least two points with positive BPM in strictly increasing time order, including both boundaries. Use linear interpolation between consecutive points. Outside ramps use the current section, falling back to the average.

`bpm.alternatives` lists other plausible pulse rates in BPM when available. They are counting choices, not extra sections. The field defaults to an empty list. `settings.bpm_range` is a preferred pair of bounds. A non-null `settings.bpm` identifies a fixed tempo. Its measured quality is zero and there are no tempo changes.

`key.name` includes the mode, for example `"D major"`. Its `camelot` value is `"10B"`. Each entry in `key.alternatives` has `name`, `camelot` and `quality`. Each entry in `key.changes` also has `start_s` and `end_s`. Well-supported local keys can appear even when there is no reliable global key.

The `quality` fields in `bpm` and `key` range from 0 to 1. Competing
subdivisions and inconsistent local rates can lower `bpm.quality` even
when the catalog BPM stays the same. Recheck any quality cutoff used to
select tracks. Both [scores](algorithms.md#evidence-and-ambiguity) are uncalibrated.

## Energy

| Field | Interpretation |
| --- | --- |
| `global_level` | Original track-wide estimate on the 1–10 scale |
| `peak_level` | [Highest mean local energy](algorithms.md#peak-energy) over 15 seconds on the 1–10 scale. Shorter recordings use their full duration. |
| `peak_start_s`, `peak_end_s` | Earliest strongest passage in source seconds, including the start and excluding the end. Older results may omit all three peak fields. |
| `normalized_level` | [Loudness-compensated sorting score](algorithms.md#sorting-by-energy) from 1 to 10. Can exceed the local maximum. Equals `global_level` without a loudness measurement. Older results may omit it. |
| `minimum`, `maximum` | Lowest and highest detailed local levels before sampling the overview |
| `relative_center`, `relative_span` | Center and span on the detector scale before absolute calibration |
| `window_beats` | Beats per short energy window in metered sections. Older results default to 1. A value of 2 groups double-time beats in pairs. |
| `window_mode` | `"beats"` for tempo-based windows, `"seconds"` for fixed windows or `"mixed"` for a combination |
| `flow` | One or more samples on a grid starting at zero with nominal spacing `interval_s` |
| `changes` | Detected changes at independent timestamps |
| `trends` | Long rises and falls in smoothed intensity |

Each trend has `kind` set to `trend`, `direction` (`up` or `down`), `start_s`, `end_s`, `duration_s`, `before`, `after` and signed `delta`. The endpoints describe the smoothed curve. The lighting export rounds the endpoints to whole levels and recomputes the difference. Trends can overlap individual changes. Treat missing `energy.trends` and `bpm.ramps` as empty lists.

Overview timestamps are rounded to six decimal places in seconds. The
last point can coincide with the file end. For some custom intervals it
can even round slightly past `file.duration_s`. This is a known limitation.
In that case `lighting(track)` can raise `ValueError` when querying that
point. Reanalyze with a different spacing such as `interval_s=1.0`.
Use the decoded duration as the upper bound for playhead queries.

Each flow point gives `time`, `level` (1–10), `relative` (0–100 within the track) and `activity` (rhythmic activity, 0–100). A short effect can fall between coarse samples. Use the event list for timing.

### Reading a change

This object is the first event from the synthetic example. Its timestamp falls between overview points.

```json
{
  "time": 8.16,
  "start_s": 8.16,
  "end_s": 8.16,
  "duration_s": 0.0,
  "effect_s": 2.01,
  "before": 4.47,
  "after": 1.0,
  "delta": -3.47,
  "direction": "down",
  "kind": "step",
  "persistent": false,
  "rate_per_s": null
}
```

The energy falls from 4.47 to 1.0. The step is immediate and its effect lasts about two seconds. At 120 BPM the effect lasts roughly four beats, below the default eight-beat persistence threshold.

| Field | Interpretation |
| --- | --- |
| `time` | Step timestamp or ramp midpoint |
| `start_s`, `end_s`, `duration_s` | Transition boundaries and width in seconds |
| `effect_s` | Estimated time from the transition end to a qualifying reversal or the recording end |
| `before`, `after`, `delta` | Local levels and their signed difference, after minus before |
| `relative_before`, `relative_after` | Relative intensity at each event edge, before rounding to integer controls. Older files may omit these values. |
| `direction` | `"up"` or `"down"` |
| `kind` | `"step"` or `"ramp"` |
| `persistent` | Whether the estimated effect meets the configured persistence threshold |
| `rate_per_s` | Mean signed change in levels per second during a ramp, null for a step |

The displayed energy uses a fixed [calibration curve](algorithms.md#energy). Read the relative values directly, since the top of the absolute scale can saturate. A detailed event may have zero displayed delta at the ceiling. Its direction follows the detector.

When scheduling a ramp, use `start_s` to begin the transition. A query at `time` already lies halfway through the ramp.
