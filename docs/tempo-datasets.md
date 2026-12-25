# Choose tempo and beat references

Use the [CPU tempo benchmark](tempo-benchmark.md) offline. Keep source
annotations, rights records, audio, split files and all results private.
The runner never retrieves music, reads BPM tags or uses catalog metadata
as a timing label. Check permission for the specific use of **both** the
recording and the labels. Public access alone does not establish that
permission. Preserve notices and cite the source release and its authors.

## Sources and limitations

| Source | Available labels and coverage | Recommended use and checks |
| --- | --- | --- |
| [GTZAN tempo and beats](https://github.com/TempoBeatDownbeat/gtzan_tempo_beat/tree/fd9cafdebb6426fee41c3718791be61306323dd7) | 999 pairs in this snapshot for a [1,000-excerpt collection](https://www.tensorflow.org/datasets/catalog/gtzan) of roughly 30 s each. Ten genres include jazz, hip-hop, rock, reggae and classical music. | Broad pilot coverage. The repository gives little detail on annotation method. Verify count and provenance before use. [Sturm](https://arxiv.org/abs/1306.1461) documents repetitions, mislabeling and distortions. Check the actual version and remove replicas. |
| [Ballroom](https://github.com/CPJKU/BallroomAnnotations/tree/1db08914a8ae15edb01f104046e30bad88effe67) | 698 short dance excerpts. Beat positions within bars cover styles such as waltz, tango, samba, quickstep and rumba. Manual bar labels were interpolated by a tracker and manually corrected. | Good for dance meter and beat timing. The chosen pulse depends on style conventions. Exclude unlabeled intros. Resolve the authors’ four exact and nine recording replica pairs before splitting. No audio in the annotation repository. |
| [GiantSteps Tempo](https://github.com/GiantSteps/giantsteps-tempo-dataset/tree/d51ab2422e76abacfaa86616a57054bc222ec9fd) | 664 Beatport previews, usually 120 s. EDM including techno, trance and drum and bass. The original set selected disputed forum labels. [Schreiber and Müller](https://archives.ismir.net/ismir2018/paper/000220.pdf) collected alternative counts by crowdsourcing. | Prefer v2 MIREX files for global tempo and ambiguity. Selection favors difficult cases. Three no-tempo entries are unavailable for scoring. No beat times. Verify each preview and its duration, including shorter exceptions. Ignore download scripts. |
| [Harmonix Set](https://github.com/urinieto/harmonixset/tree/64abeb509429e73d74559fb98e621dac866efea1) | Human beats, downbeats and functional sections for 912 Western popular songs. Longer context than the excerpt sets. | Useful for beat grids after verifying the exact studio master, time origin and drift. Videos and alternate edits can differ. Functional sections do not identify tempo changes. Ignore metadata BPM. Mel spectrograms cannot replace source PCM. |

The linked GTZAN, Ballroom and GiantSteps snapshots give no explicit
general license for reusing their annotations. Confirm rights with the
providers. The [Harmonix MIT notice](https://github.com/urinieto/harmonixset/blob/main/LICENSE)
covers software and associated documentation and requires retention of
copyright and permission notices. Check annotation scope separately.
Spectrograms have their own terms. None of these repository notices
establishes permission to use the commercial recordings.

A separate [Beat This! annotation collection](https://github.com/CPJKU/beat_this_annotations)
includes GTZAN, Ballroom and a modified Harmonix set under a repository
[MIT notice](https://github.com/CPJKU/beat_this_annotations/blob/main/LICENSE).
Keep revisions and upstream attributions distinct. Verify time bases and
formats before substitution. Never count multiple label releases as
independent recordings. None of the four sources provides exhaustive
step and ramp ground truth. Use independently marked timelines for that.

## Prepare a blind split

1. A curator checks authorization, annotation provenance, the exact version
   and the first decoded frame. Check beats early, midway and late against
   audio without seeing any estimator output. Exclude offsets, edits, drift,
   unclear metrical levels and internal annotation gaps until resolved.
   Keep the evidence and any corrections in a private review log.
2. Assign one opaque family ID to all versions, remasters, excerpts and
   duplicates of a recording across corpora. Remove exact copies. Allocate
   whole families across pilot, tuning and holdout, balancing genre and
   [tempo bands](tempo-benchmark.md#reading-the-scores) where possible.
   Record sparse or unavailable strata. A hash cannot recognize a remaster.
3. Freeze one label-free registry for the study. Keep the holdout manifest,
   timing files and audio separately sealed. The curator supplies the SHA-256
   of the sealed manifest and its anonymous assignments. The benchmark never
   opens that manifest or verifies its contents. A pilot may precede the
   holdout freeze. Tuning requires a nonempty reserved set and its digest.
   Use the same frozen registry for both comparisons and retain its digest
   independently. Changing both files constitutes a different study.
4. Supply a separate private batch for **one** development split, exactly
   once per item in registry order. Never put holdout labels or paths in it.
   Use only anonymous report fields. Review the genre and band counts in
   each run’s `aggregates.json`. Report each split separately.

### File formats

The following pilot-only example uses placeholders for lowercase SHA-256
hex strings. Keep the example files under `.local-work/`.

```json
{
  "version": 1,
  "items": [{
    "item": "r01", "family": "f01", "split": "pilot",
    "audio_sha256": "<file digest>", "pcm_sha256": "<sample digest>",
    "beats_path_sha256": "<beat path digest>"
  }]
}
```

For a frozen study, add the other assignments to `items` and set
`holdout_manifest_sha256` at the top level. Avoid repeated IDs, hashes
and cross-split families. Omit both audio hashes only for an unavailable
development recording with no audio path. Pin every timing path with
`beats_path_sha256` or `tempo_path_sha256`, including at least one per
holdout item. The curator computes these on the study machine before
sealing the holdout. The checks reject reassigned paths and resolved
symlink aliases before parsing. Keep the source tree immutable. Path
digests cannot identify copies, hard links or replacements in place.
Compute the file and registry
digests over exact bytes, including line endings. On already authorized
audio use the locked interpreter to obtain both recording digests and
the exact duration in seconds.

```python
import hashlib
from pathlib import Path

import soundfile as sf
from benchmarks.tempo.dataset import path_digest

path = Path(".local-work/audio/r01.wav")
samples, hz = sf.read(path, dtype="float32", always_2d=True)
print(hashlib.sha256(path.read_bytes()).hexdigest())
print(hashlib.sha256(samples.tobytes()).hexdigest(), len(samples) / hz)
print(path_digest(Path(".local-work/labels/r01.beats")))
print(hashlib.sha256(Path(".local-work/registry.json").read_bytes()).hexdigest())
```

Example private `pilot.json`, with paths relative to its directory.

```json
{
  "split": "pilot", "registry_sha256": "<registry digest>",
  "items": [{
    "item": "r01", "genre": "waltz", "duration_s": 30,
    "corpus": "ballroom", "revision": "1db08914a8ae15edb01f104046e30bad88effe67",
    "audio": "audio/r01.wav", "beats": "labels/r01.beats",
    "authorized": true, "alignment_checked": true, "review": "beats"
  }]
}
```

`authorized` confirms permission for all supplied material.
`alignment_checked` confirms manual verification against the hashed audio.
Only set these flags after review. The runner checks file identity before
decoding, then sample bytes and duration within half a sample before any
estimator runs. It cannot verify permission or alignment by itself.

| `corpus` | Relative paths in `beats` or `tempo` |
| --- | --- |
| `gtzan` | `beats/*.beats` (seconds, beat in bar) and/or `tempo/*.bpm` (one positive BPM). Paired files must have the same stem. |
| `ballroom` | `*.beats` (seconds, beat in bar). |
| `harmonix` | `dataset/beats_and_downbeats/*.txt` (seconds, beat in bar, bar number). |
| `giantsteps-v2` | Prefer `annotations_v2/mirex/*.mirex` (lower and higher BPM, weight of the lower BPM). A single count uses zero for the second BPM and weight one for the first. Alternatively use `annotations_v2/tempo/*.bpm` only after independently resolving ambiguity. |

The parser accepts whitespace-separated columns, strictly increasing
seconds in [0, duration) and positive integer indices. A zero v2 BPM or
all-zero MIREX row means missing reference. Two supported tempi remain
unranked alternatives even with unequal weights. Do not rank using outputs.

- `beats` retains only independent beat times. `catalog` accepts a
  representative published count with unknown stability. Neither adds
  an item to the clear steady denominator.
- `steady` requires a blind steady-tempo review. Without a published rate,
  use 60 times the number of beat intervals divided by elapsed seconds
  between first and last beat. A disagreement over 4% of a published BPM
  flags a count conflict using the Accuracy1 tolerance. A steady judgment
  alone never creates a local span.
- `ambiguous` requires two MIREX alternatives for scoring. Otherwise the
  label stays weak. `weak` suppresses timing labels. Missing, invalid and
  weak labels remain visible as unannotated items. Missing audio and
  identity failures count as misses where a reference is eligible.
  Keep the report private because it contains normalized labels.

```sh
uv run --locked python -m benchmarks.tempo --suite development --manifest .local-work/registry.json --files .local-work/pilot.json --estimator all
uv run --locked python -m benchmarks.tempo --suite development --manifest .local-work/registry.json --files .local-work/tuning.json --estimator all
```

Compare the registry digest in both protocols. Each run records source
revisions, normalized annotation and PCM identities. Record zero available
items explicitly when a batch cannot be assembled. Do not substitute
synthetic scores for a genre comparison.
