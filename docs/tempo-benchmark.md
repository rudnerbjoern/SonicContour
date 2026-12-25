# Evaluate tempo estimates

From the repository root, synchronize the locked development environment with
`uv sync --locked`. Both commands below run offline once the environment is ready.
The smoke suite checks a small sample. Use the synthetic suite to compare
[automatic tempo detection](algorithms.md#isolated-pulses-and-tempo-changes)
against scheduled beats, steps and ramps. Historical eligibility thresholds
stay fixed for comparisons across releases.

```sh
uv run --locked python -m benchmarks.tempo --suite smoke --device cpu
uv run --locked python -m benchmarks.tempo --suite synthetic --device cpu
```

Each run creates a new UTC-stamped directory under
`.local-work/benchmarks/tempo/`. Keep its contents local.

| File | Contents |
| --- | --- |
| `report.md` | Accuracy, coverage, error summaries, event sensitivity and IDs to review |
| `items.json` | One reference and prediction per input, failure or exclusion codes, matched and unmatched events, generator recipes, versions, settings and identities |
| `aggregates.json` | Overall and common-range scores, genre means and breakdowns by corpus, split, genre, BPM band, stability, transition type and reference status |
| `runtime.json` | Machine details, UTC start and per-ID preparation and analysis times in seconds |
| `diagnostics.json` | Catalog misses, alternative matches, periodicity bins, event recall by direction, duration, magnitude and tempo band, and signed offsets for missed changes |

Compare all except `runtime.json` byte for byte on repeated runs with the same
code, checkout state and environment. The reports include Git HEAD, a dirty
flag and SHA-256 digests of the Python sources, validated annotations and
decoded float32 sample bytes. Read the input digest with its channel count
and sample rate. Preparation includes generation or decoding and hashing.
Analysis includes the complete public CPU analysis and tempo extraction.
These baseline timings do not isolate the detector. For throughput use the
[hardware benchmark](benchmarks.md).

## Compare five estimators

The default `--estimator soniccontour` and `--estimator ellis` need only the
locked project environment. For `percival`, `multifeature`, `degara` or `all`,
prepare a separate interpreter. On Linux x86-64 run the following from the
checkout root. On Windows run these two commands inside the default WSL
Linux distribution with the checkout mounted and Linux uv available.

```sh
uv venv --python 3.14.4 .local-work/essentia
uv pip install --python .local-work/essentia/bin/python essentia==2.1b6.dev1438 numpy==2.4.2 pyyaml==6.0.3 six==1.17.0
```

Run the comparison from the original project shell. Use `--essentia-python`
to specify another worker interpreter path as seen by Linux. The worker
verifies Python and all four distribution versions at startup. A missing
or mismatched environment exits with code 2. Each request carries only
the algorithm name, byte count and mono float32 samples over a private pipe.
Requests are synchronous, so no file paths, IDs or labels are needed.

```sh
uv run --locked python -m benchmarks.tempo --suite smoke --estimator all
uv run --locked python -m benchmarks.tempo --suite synthetic --estimator all
```

With `all`, the runner decodes or generates each input once and passes the
same PCM to each adapter in turn. Open the comparison's `report.md` and
the files in each named subdirectory. Verify identical ordered item
IDs, sample rates, channels, PCM and annotation hashes across methods.
Compare deterministic files across repeats, including the root report.
For independent smoke checks against direct Essentia calls, set
`TEMPO_REFERENCE_PYTHON` to the same worker path in the project shell and
run `uv run --locked pytest tests/test_tempo_comparison.py`.

All challengers use the arithmetic channel mean and SciPy polyphase
resampling with default filtering. They process the complete signal.
No estimate is folded into the common range or replaced on silence.
Zero BPM indicates an abstention. Positive outputs outside a configured
search range are retained. The controls measure these false positives.

| Method | Configuration and outputs |
| --- | --- |
| [Percival–Tzanetakis](https://essentia.upf.edu/reference/std_PercivalBpmEstimator.html) | Essentia PercivalBpmEstimator at 44.1 kHz, 50–210 BPM. Frame/hop 1024/128 samples and 2048/128 on the onset signal. Global only. |
| [Ellis Global Tempo](https://www.labrosa.org/~dpwe/pubs/Ellis07-beattrack.pdf) | Independent implementation of the revised pair search in section 3.2, equations 5–8. Both BPM values retained. No beat tracker. |
| [Multifeature and Degara](https://essentia.upf.edu/reference/std_RhythmExtractor2013.html) | Separate RhythmExtractor2013 instances at 44.1 kHz, 40–208 BPM. Global BPM and raw tick seconds. Only Multifeature has tick confidence, stored on its original scale. |

Ellis uses the section 3.1 front end with explicit implementation choices.
Use 8 kHz, complete 256-sample Hann frames every 32 samples and 40 triangular
HTK Mel bands over 0–4 kHz. Floor magnitudes at 80 dB below the maximum or
1e-12, whichever is larger. Sum positive dB differences, block DC with pole
0.99, smooth with a 21-frame Gaussian (20 ms full width at half maximum)
and normalize by standard deviation. Weight the unnormalized autocorrelation
at positive lags up to four seconds with the 0.5 s, 0.9 octave prior.
Require both neighboring lags of the slower candidate. Use 0.33 as printed
in equation 8. Maximize the joint score, favoring duple then shorter lag
on ties. Rank the pair by original weighted period strength, faster first
on ties. Abstain without a positive joint score. The tests compare the
vectorized search with scalar equations on identical onset envelopes. This
checks the published equations, without claiming MATLAB sample parity.

For both beat trackers, keep native `local` empty. The fixed offline rule
for `tick_local` uses each complete half-open interval between increasing
ticks in the source span. Divide 60 by the median duration of that interval
and its immediate neighbors, truncating the neighborhood at either edge.
Sample every 0.5 s with no extrapolation. This requires the next interval
when available. Missing grid points reduce coverage. The stable and ramp
aggregates describe these derived rates only when `tick_derived` is true.
Unsupported tasks have empty event maps or zero denominators and null
fractions. Only SonicContour supplies native local rates, an average and
transition events. There are no sliding-window or derived event estimates.

`runtime.json` reports per-item seconds and mean, median and P95 across
timed calls. Analysis includes preprocessing, transfer and output conversion.
For Essentia, `resample_s` includes downmix and `reference_s` measures
construction and invocation inside the worker. Its shared startup is
reported separately in each of the three files. Count it once. Compare
costs with care across process boundaries and with full catalog analysis.

### Licensing and platform limits

The [pinned Essentia release](https://pypi.org/project/essentia/2.1b6.dev1438/)
is a pre-release with CPython 3.14 wheels for Linux x86-64 and macOS 15+
on Intel and Apple silicon. This setup targets Linux, including WSL.
The installed distribution declares AGPL-3.0-only and includes COPYING.txt
and AUTHORS. See [UPF licensing](https://essentia.upf.edu/licensing_information.html)
and the [license terms](https://github.com/MTG/essentia/blob/master/COPYING.txt)
before redistribution, network deployment or commercial integration.
The benchmark runs the unmodified installation locally. It bundles no
Essentia binaries, models or third-party source. The independent Ellis
implementation uses the published equations and includes no MATLAB code.
SonicContour remains GPL-3.0-only with unchanged runtime dependencies.

## Synthetic inputs

Smoke selects eight cases from the full schedule with unchanged seeds.
The complete set has 159 distinct mono signals at 12 kHz. Synthetic genre
labels identify signal families. They do not measure performance on musical
genres.

| Family | Count | Construction |
| --- | ---: | --- |
| Pulse | 46 | Impulses and kicks at 23 rates from 48 to 255 BPM, including fractional and search-edge values |
| Meter | 15 | Subdivisions, alternating accents and syncopation at five rates. Two deliberately ambiguous counts are 87/174 and 100/200 |
| Step | 6 | Up, down, doubling, halving, two-thirds and three-halves |
| Threshold | 63 | Excursions from 120 BPM by 2, 3, 4.9, 5, 5.1, 7 or 10% for 2, 4, 6, 7.9, 8, 8.1, 10, 15 or 30 seconds, then a return |
| Ramp | 23 | Both directions, linear and curved motion over 14.9, 15, 15.1, 30 and 45 seconds. The longest include a later step. Three extra cases bracket 30 seconds of recording |
| Control | 6 | Noise, silence, six-second pause, omitted kicks, changing accents and up to 18 ms of jitter |

The schedule precedes synthesis. Integrate each linear BPM segment exactly,
carry beat phase across boundaries and solve for integer crossings. Curved
motion uses twelve linear pieces through quadratic reference knots. Place
attacks at the nearest sample. The pause and missing kicks retain an underlying
clock. Jitter perturbs the rendered beat times around the nominal rate.
The generator uses PCG64 seeded with 417 plus the zero-based case number.
It creates one PCM array at a time. No recordings are required.

## Scientific references

Use the [reference data guide](tempo-datasets.md) for GTZAN, Ballroom,
GiantSteps Tempo v2 and the Harmonix Set. The `development` suite checks
one complete pilot or tuning batch against a shared split registry.
The simpler `annotated` suite below accepts standalone manual timelines.
It cannot enforce separation across files.

## Local annotations

Use only authorized recordings with independent timing labels. Keep paths in
a separate private JSON object. Provide one development split per run.
Group related recordings, remasters and excerpts under the same family
before splitting. The manifest validator rejects duplicate IDs and families
across splits within a manifest. Check family assignments across separate
files before evaluation. The runner leaves the holdout closed.

```sh
uv run --locked python -m benchmarks.tempo --suite annotated --device cpu --manifest .local-work/labels.json --files .local-work/files.json
```

A minimal `labels.json` for one complete, independently timed excerpt follows.

```json
{
  "version": 1,
  "items": [{
    "item": "r001", "family": "f001", "split": "pilot", "genre": "house",
    "source": "excerpt", "duration_s": 40, "origin_s": 0,
    "provenance": "collectionA", "method": "manual",
    "status": "clear", "stability": "changing",
    "spans": [
      {"kind": "stable", "start_s": 0, "end_s": 10, "bpm": 120, "exhaustive": true},
      {"kind": "step", "start_s": 10, "end_s": 20, "bpm": 130, "exhaustive": true},
      {"kind": "ramp", "start_s": 20, "end_s": 36, "bpm": 130, "end_bpm": 110,
       "points": [{"time": 28, "bpm": 125}], "exhaustive": true},
      {"kind": "gap", "start_s": 36, "end_s": 40}
    ]
  }]
}
```

For example, `files.json` can contain `{"r001": "audio/r001.wav"}`. Relative
paths resolve beside this map. Use a pre-cut file for an excerpt. Time zero
is its first decoded frame. Duration must match within half a sample.
The runner cannot detect a different recording of the same length.
Missing files, decoding problems and analysis errors remain visible by ID.
A malformed configuration exits with code 2 before analysis.

- Use anonymous labels of 1–64 ASCII letters, digits, underscores or hyphens
  starting with a letter or digit. All labels appear in reports. Keep titles,
  personal information and paths out of every manifest field.
- Local source is `recording` or `excerpt`, split is `pilot` or `tuning`.
  Optional `beats` are strictly increasing source seconds in [0, duration).
- Use `clear` with `stability` of `steady`, `changing` or `unknown`.
  Supply a positive `primary` for a steady item. For changes, include it
  only with an independent representative count. Use `acceptable` for other
  counts. For `ambiguous`, omit the primary and give at least two unranked
  acceptable BPM values. Use `unmetered` for known no-pulse controls and
  `unannotated` for missing labels, both with unknown stability and gaps.
- Cover the recording in ordered half-open spans. A step marks the boundary
  at its start and holds its new BPM until its end. The preceding endpoint
  supplies its incoming rate. Ramp points are optional interior knots in
  chronological order. Mark uncovered time explicitly with `gap`, including
  the whole duration for catalog-only labels. Set `exhaustive` only where
  every transition has been annotated. It defaults to false. An unmetered
  control may mark its gap exhaustive.

## Reading the scores

The SonicContour estimator receives only native float32 PCM through `analyze_pcm` with
default settings, CPU selection and no cache. No annotations, tags, fixed
BPM or preferred range enter estimation. See the [signal path](algorithms.md).
The common range requires all known counts and endpoints in [65, 196) BPM.
Bands use lower-inclusive cutoffs of 65, 100, 140 and 196 BPM on the primary
reference. Items without a primary have their own group.

- **Catalog.** The primary score uses `track.summary().bpm` within ±0.5 BPM
  on clear steady tracks. Also inspect ±0.1 BPM, ±1 BPM, ±1% and Accuracy1
  (±4%). Accuracy2 accepts ±4% relative to the reference, half, double,
  third or triple. Two-thirds and three-halves have separate categories.
  A secondary candidate within 4% can explain an Accuracy1 miss without
  changing the score. Ambiguous acceptance uses 4% around any accepted count.
  Unmetered false positives count reported tempos. Quality measures periodicity.
- **Denominators.** Thresholds are inclusive before display rounding. Failed
  and unknown eligible items stay in hit-rate denominators. Absolute errors
  use finite predictions only. Empty metrics are null. Equal genre means
  average defined per-genre fractions with one vote per genre.
- **Timeline.** Compare `bpm.at(t)` on a 0.5-second grid starting at zero
  in clear labeled regions. Pool stable samples, including step holds,
  separately from ramps. Compare `bpm.average` with the integrated rate
  only for complete clear timelines. The internal half-second fallback
  leaves unknown estimates missing. SonicContour has no beat predictions.
- **Beat references.** Use only clear, continuously annotated beat sequences
  with two or more beats. The beat reference grid applies the same
  three-interval median rule as the tick grid to the independent annotations.
  Compare native or tick-derived BPM on that grid separately from labeled
  stable and ramp spans. Do not infer changes from beat jitter. For beat
  trackers only, match each tick and reference at most once, earliest
  compatible pair first, within an inclusive ±70 ms
  ([F-measure convention](https://mir-eval.readthedocs.io/latest/api/beat.html#mir_eval.beat.f_measure)).
  Keep the opening beats. Limit predicted ticks to the recording and the
  first through last reference expanded by that tolerance. Pool matched,
  predicted and reference counts across tracks for precision, recall and
  F1. A failure adds all reference beats to misses. Unsupported tasks and
  absent references have null fractions. For generated cases the target
  follows the scheduled pulse through intended pauses and omitted attacks.
- **Transitions.** Match by type and direction, maximizing pair count then
  minimizing total absolute boundary error. Both ramp endpoints must pass
  ±2 seconds, with sensitivity at ±1 and ±4 seconds. Measure new step BPM
  and endpoint errors on matches. Unmatched detections count as false alarms
  only inside exhaustive regions. Others remain unverified. A mistimed ramp
  can cause both a miss and an extra detection. The eligibility breakdown
  checks 5% change and eight seconds on each side of a step, allowing
  symmetric returns. Eligible ramps require 15 seconds of motion and a 30-second
  recording for this breakdown. These historical labels stay fixed across
  estimators and changes to [automatic detection](algorithms.md#tempo).

## Diagnose known errors

The synthetic and labeled suites keep the original primary score. For each
catalog miss inspect the two rescue flags in `diagnostics.json`. A null
flag means the primary passed that test. A false flag only describes
exported alternatives. It cannot establish which candidates were tested
internally. The five SonicContour periodicity bins are lower-inclusive,
with 1 in the last bin. Ambiguity counts independently ambiguous labels
among all scored items. Accuracy and half/double rates use clear steady
items. Low-score review takes the first 5%, 10% and 20% of scored clear
steady items, rounding up and breaking ties by ascending ID. Error capture
uses only misses in that pool. Failures and absent scores remain separate.

Track durations use cutoffs of 30 and 60 seconds. Event groups use the
annotated step hold or ramp duration (8 and 15 seconds), the absolute
percentage change from the incoming pulse (5 and 10%) and each endpoint's
tempo band. A symmetric return can therefore be eligible below 5%.
Assignment precedes grouping at every tolerance. For diagnosis only,
remaining same-direction detections of the same kind are paired with
misses once across the whole track at the primary tolerance. Signed
offsets are observed minus scheduled seconds. Check both endpoints.

## Explore a development directory

Use an authorized directory or a Windows UNC share. One music library can
contain both development and reserved tracks. Use a private selection file
to limit the run to development tracks before opening audio. No annotations
or copies of the recordings are needed.

On Windows, pass the UNC root directly in PowerShell. For example, with
`{"Dance/track.wav": null}` in `.local-work/pilot.json`, this command
selects only that recording, relative to the library root.

```powershell
uv run --locked python -m benchmarks.tempo --suite library --root '\\server\share\Music' --families .local-work/pilot.json --seed 42 --estimator all
```

Use the same root and selection file for transformations or device
comparisons. The Windows process reads the input. The optional WSL worker
receives samples through a pipe and needs no access to the share. Keep
reports and the private file map in the local checkout. Use one canonical
path for each library across runs. Drive letters, server aliases and UNC
names can refer to the same storage under different reservation identities.
Device namespaces and absolute paths inside a selection file are rejected.

For a directory containing development recordings only, a bounded or
complete scan can omit the selection file. A limit alone does not protect
reserved tracks.

```sh
uv run --locked python -m benchmarks.tempo --suite library --root "path/to/development-only-audio" --limit 50 --seed 42 --estimator all
uv run --locked python -m benchmarks.tempo --suite library --root "path/to/development-only-audio" --estimator all
```

The root is mandatory for `library`. Repeat `--exclude PATH` for directories
or files to skip before descent. Relative command-line paths start at the
working directory. Use canonical paths and an immutable tree. Links,
junctions, reparse points and multiply linked files are skipped. Discovery
recognizes WAV, AIFF, FLAC, MP3 and Ogg Vorbis extensions. The pilot takes
the lowest seeded SHA-256 ranks of opaque relative-path IDs before decoding.
The limit counts candidates, including duplicates and unreadable files.
The runner retains one recording's PCM at a time, keeping small comparison
records and identities across the scan. Duplicate decoded samples with
identical rate and channel count count once. Inspect warning codes on
usable audio and separate counts for unreadable files, inaccessible paths
and empty scans. No available development root means no real-audio result.

### Optional private selection

For an existing family assignment use `--families PATH` with a private JSON
object mapping relative paths under the root to opaque recording families.
Only listed files are considered. For example, two versions of one recording
can share `"f1"`. Use null for uncertain identity. Unknown families,
including all files discovered without a map, are exploratory. Keep them
out of subsequent evaluation until independent family review. Paths and
byte identity cannot distinguish remasters, edits or related excerpts.

For an unsplit source with known families, add `--reserve 20 --freeze study`
to reserve the first 20% of distinct known families in seeded hash order,
rounded up, before accessing recordings. Keep the resulting
`reservation-*.private.json` in the output parent across runs. Reuse the
same root, map bytes, name, percentage and seed in every suite. The runner
rejects conflicting or missing reservations on overlapping roots. The
reservation file contains only private assignment information. Keep the
curated mapping and source tree unchanged and do not run concurrent splits.

Alternatively add `--registry PATH` for the [split registry](tempo-datasets.md).
In that mode the map values must be registry **item** IDs. The registry
supplies the families. Use a curator-verified path mapping because a
digest alone cannot select files before access. Holdout assignments are
filtered before path inspection. Both file and decoded digests are checked
on the selected development inputs. Never supply the sealed manifest.

### Agreement and blind review

`items/` contains predictions by anonymous ID. `agreement.json` ranks
recordings by number of review reasons, with ties by ID. `summary.json`
and `report.md` summarize the run. Only `lookup.private.json` connects IDs
to paths. Optional `--tags` saves numeric BPM tags separately in
`bpm-tags.private.json`. Tags never participate in estimation or voting.
All outputs stay private. No source file or tag is written.

Pair coverage uses all distinct decoded inputs. The agreement denominator
is valid pairs only. Ratios compare the second method to the first within
4%. Values outside the nominal search remain visible. Each estimator
votes once. The full span of a group must be at most 0.5 BPM. Equal
largest groups remain unresolved and only five matching votes are
unanimous. A SonicContour alternative must fit every member of a unique
largest cluster of at least three **other** methods. High periodicity
starts at 0.8. Fewer than three votes signal insufficient evidence.

Use `blind.json` with the private lookup alone. Controls are drawn first
from up to ten seeded families regardless of agreement, followed by up
to ten half/double conflicts and ten other disagreements beyond 4%.
No family repeats. The blind order uses a separate seeded ranking.
Inspect group membership, unanimous controls and shortfalls in the summary
only after blind review. Disagreements are review leads. No vote provides
a timing label or an accuracy estimate.

## Check controlled transformations

```sh
uv run --locked python -m benchmarks.tempo --suite metamorphic --estimator all --seed 42
uv run --locked python -m benchmarks.tempo --suite metamorphic --root "path/to/development-only-audio" --limit 3 --seed 42 --estimator all
```

Without a root the source is generated stereo percussion at 12 kHz.
The default takes three seeded inputs from seven 60-second clocks.
Use `--limit 7` for all. With a root the same library selection rules
apply, with a default limit of three. Each variant is transient and all
methods receive the same samples. Inspect identity first. The other tests
apply −6 dB, polyphase resampling to 16 kHz (24 kHz from 16 kHz), an
arithmetic mono mix, first and last equal excerpts of up to 20 seconds
each on recordings of at least 20 seconds, and speed factors 1.05 and
0.90. Mono is skipped on single-channel inputs. Flag mono power below
2% of stereo mean power and channel power ratios above four separately.

Speed is source seconds per output second. At 44 seconds or longer,
insert a 1.10 speed step at 10 s returning at 30 s, or ramp linearly
from 1 to 1.15 or 0.85 over that same interval, holding the final speed.
Integrate speed from zero to output time for the source position. Round
the output length to the nearest frame. Interpolate linearly between
adjacent input samples, clamping at the edges. This speed test changes
pitch and can alias. Duration-preserving resampling instead filters both
channels on a shared grid, rounding the length up to a whole frame.

At each overlapping half-second output point, compare with the same
method's native or tick-derived source rate at the mapped time multiplied
by instantaneous speed. Global-only outputs have no local comparison.
Variable speeds have no single catalog target. Inspect signed boundary
shifts within four seconds by type and direction, alongside unmatched
events and original predictions. Existing changes, local coverage below
80% or a local spread above 4% of the minimum flag inconclusive responses
to excerpts or imposed changes. Summary means include these diagnostics.
Use only independently scheduled events for recall and false alarms.
A consistent response can still be at half tempo.

## Compare devices and runtime

```sh
uv run --locked --extra cuda python -m benchmarks.tempo --suite synthetic --device compare --repeat 3
uv run --locked --extra cuda python -m benchmarks.tempo --suite smoke --device cuda
uv run --locked --extra cuda python -m benchmarks.tempo --suite library --root "path/to/development-only-audio" --limit 50 --seed 42 --device compare
```

Run serially on an idle host. Explicit device trials use SonicContour
alone. The synthetic comparison includes the complete suite and 240- and
600-second stereo pulse trains. The first call per device in a fresh
process measures cold analysis, excluding interpreter and fixture setup.
Each item then has three warmed calls by default. The probe counts
completed CUDA operations and synchronizes the device on the worker
thread. CPU-only paths, unavailable CUDA and failed calls do not enter
paired results. Inspect `items/` for numerical differences, known/unknown
switches, metrical changes, ordered alternatives and event shifts.
Decision flags use changes over 0.5 BPM or two seconds. Event assignment
allows up to four seconds per endpoint to expose larger shifts.

`runtime.json` contains raw warm trials, median, P95, throughput in audio
seconds per wall second, process peak RSS and maximum observed reserved
CUDA pool bytes after operations. The latter excludes non-pool allocations
and can miss transient peaks. File decoding, transforms and report writing
are separate from full analysis. An isolated SonicContour tempo cost is
unavailable. On external CPU runs, transfer and conversion include pipe
communication and result handling after subtracting downmix/resampling
and worker computation. Pure WSL transport is unavailable. Exclude runtime
files from deterministic comparisons.
