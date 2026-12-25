# Python API

Use `analyze` for one recording and `analyze_batch` for a collection. Each successful
analysis gives you a `Track`. Call `track.summary()` to extract a typed
`TrackSummary` for a music catalog. See the [JSON reference](json.md)
for fields and units. Run examples with the package installed.

## Analyze one recording

```python
from pathlib import Path
from soniccontour import Settings, Track, analyze

settings = Settings(interval_s=1.0, min_change=1.0)
track: Track = analyze(Path("song.mp3"), **settings.model_dump())

print(track.bpm.average, track.key.name, track.key.camelot)
print(track.energy.global_level, track.energy.normalized_level)
print(track.energy.minimum, track.energy.maximum)
for event in track.energy.changes:
    print(event.start_s, event.kind, event.delta, event.persistent)

with Path("analysis.json").open("x", encoding="utf-8") as output:
    output.write(track.to_json(indent=2))
```

`analyze(path, *, interval_s=1.0, min_change=1.0, min_beats=2.0, persistent_beats=8.0, tempo_percent=None, tempo_seconds=None, bpm=None, bpm_range=None, cache_dir=None, device="auto") -> Track` accepts a string or a path-like object yielding a string. All other arguments are keyword-only. You can pass them directly or unpack a validated `Settings` object as above. See the [settings table](cli.md#settings) for ranges and units.

The analysis reads a local [audio file](../README.md#supported-audio), leaves it unchanged and returns an immutable result. Invalid settings, invalid paths and unreadable audio can raise `ValueError`. Saving JSON is a separate operation. Opening a file in exclusive creation mode (`"x"`) protects existing output and raises `FileExistsError` on a name collision.

## Analyze decoded PCM

The Python PCM API accepts audio from any decoder. It never opens the name,
reads tags or uses the file cache. Use the original channel layout and sample
rate to preserve loudness and level measurements.

```python
import soundfile as sf
from soniccontour import PCMSource, Settings, analyze_pcm, prepare_pcm

samples, rate = sf.read("song.flac", dtype="float32", always_2d=True)
source = PCMSource(samples, rate, name="song.flac", format="FLAC", codec="FLAC")
options = Settings(interval_s=0.5)
track = analyze_pcm(source, options, device="cpu")
print(track.summary())

# For multiple settings, prepare once instead of repeating analyze_pcm.
prepared = prepare_pcm(source, options)
print(prepared.analyze().energy.global_level)
print(prepared.analyze(Settings(min_change=1.5)).energy.changes)
```

- `PCMSource(samples, sample_rate_hz, name="pcm", title=None, artist=None, format=None, codec=None, bit_depth=None, bitrate_kbps=None, shared_memory=None)`
  borrows a native-endian NumPy float32 array shaped `(frames, channels)`.
  Use at least one frame, one or two channels and an integer rate from 8000
  through 768000 Hz. Convert a mono vector with `mono[:, None]`. Full scale is
  1. Peaks above 1 are valid. Masked arrays, nonfinite values and magnitudes
  above 1e12 are rejected to protect spectral power calculations.
- Supply a nonempty display name. The optional format is one of `MP3`, `WAV`,
  `AIFF`, `FLAC` or `OGG`. For external formats use e.g. `name="song.m4a",
  codec="AAC"` and leave format unset. Bit depth and bitrate describe the
  original encoding in positive integer bits and positive kbit/s. Supply the
  same tags and encoding details as file analysis for identical file metadata.
- `analyze_pcm(source, settings=None, *, device="auto") -> Track` and
  `prepare_pcm(source, settings=None, *, device="auto") -> PreparedTrack`
  validate at call time and raise `ValueError` on invalid input. Neither
  result retains PCM. A snapshot can outlive the source memory.
- `analyze_pcm_batch(sources, *, settings=None, workers=None, backend="auto", device="auto") -> BatchReport`
  returns one row per input in order, including duplicates. Match by position.
  Each row has `path=Path(source.name)` as a label and either `track` or
  `error`. Invalid execution options and unavailable required CUDA raise
  `ValueError` for the whole call. Use `workers=1` for sequential analysis or
  select `backend="thread"` or `"process"` with a higher ceiling.

### Decode directly into shared memory

```python
from contextlib import ExitStack
from multiprocessing.shared_memory import SharedMemory
from pathlib import Path

import numpy as np
import soundfile as sf
from soniccontour import PCMSource, analyze_pcm_batch

with ExitStack() as stack:
    sources = []
    for path in (Path("first.wav"), Path("second.flac")):
        with sf.SoundFile(path) as audio:
            shape = (len(audio), audio.channels)
            block = SharedMemory(create=True, size=len(audio) * audio.channels * 4)
            stack.callback(block.close)
            stack.callback(block.unlink)
            target = np.ndarray(shape, dtype=np.float32, buffer=block.buf)
            samples = audio.read(out=target)
            sources.append(
                PCMSource(samples, audio.samplerate, name=path.name, shared_memory=block)
            )
    results = analyze_pcm_batch(sources, workers=2, backend="process")
    del sources, samples, target

for row in results:
    print(row.path, row.track.summary() if row.track else row.error)
```

Keep all buffers open, named and unchanged until the call returns or raises.
A shared array must be C-contiguous within the supplied open mapping.
Slices starting at a byte offset are supported. Only the owner closes and
unlinks caller blocks. Never use an array after its mapping closes.
See [memory and device behavior](performance.md#decoded-inputs).

## Build a music library

Both `analyze_batch()` and `analyze_pcm_batch()` return a `BatchReport`.
Existing loops over the return value still work. For a tuple of rows, use
`report.results`. See [Upgrading](json.md#upgrading) for the CLI equivalent.

```python
from pathlib import Path
from soniccontour import analyze_batch

extensions = {".mp3", ".wav", ".wave", ".flac", ".aif", ".aiff", ".aifc", ".ogg", ".oga"}
paths = sorted(
    p for p in Path("Music").rglob("*") if p.suffix.lower() in extensions and p.is_file()
)
report = analyze_batch(paths, cache_dir=".music-cache")
print(report.integrity_summary.model_dump())
for item in report.results:
    if item.track is None:
        print(item.path, item.error)
        continue
    entry = item.track.summary()
    print(item.path, entry.bpm, entry.key, entry.energy, entry.normalized_energy)
    if entry.integrity:
        for issue in entry.integrity.issues:
            print(item.path, issue.severity, issue.code, issue.time_s)
```

The extension filter selects candidates. SonicContour checks the actual
stream, so an unsupported codec such as Ogg Opus produces a per-file error.
For a usable recording with source problems, `item.error` stays `None` and
`item.track.integrity` holds the [warning](json.md#integrity-warnings).
Check for warnings separately from handling failed rows.

Use `entry.model_dump()` to pass the fields to a database adapter.
Keep `item.path` as the source identifier. For previously analyzed files,
`Track.from_json(payload).summary()` reads the same fields without audio.
Older results can lack normalized or peak energy. Those fields remain
`None` until you analyze the recording again.

## Integrate with a background job

If your application already groups files, pass those groups directly to
`analyze_batch`. Call this function once per import on a background thread.
The first group can load while CUDA initializes. The job saves each batch
before requesting the next one.

```python
from collections.abc import Callable, Iterable
from pathlib import Path

import soniccontour as sc


def import_library(
    chunks: Iterable[Iterable[Path]],
    save_batch: Callable[[sc.BatchReport], None],
) -> sc.IntegritySummary:
    ready = sc.warmup(background=True, idle_timeout_s=None)
    totals = sc.summarize_integrity(())
    try:
        for index, chunk in enumerate(chunks):
            if index == 0:
                print("CUDA ready" if ready.result() else "Using CPU")
            report = sc.analyze_batch(chunk)
            save_batch(report)
            totals = sc.summarize_integrity(report, previous=totals)
        return totals
    finally:
        sc.shutdown()
```

In `save_batch`, store `item.track.summary()` for each successful file and
record `item.path` and `item.error` when `item.track is None`.
`ready.result()` can block, so keep it off the UI thread. With
`idle_timeout_s=None`, the worker stays available across long pauses.
If several jobs share a Python process, move `shutdown()` to the code that
waits for all jobs to finish.

See [Import a library in chunks](performance.md#import-a-library-in-chunks)
for a standalone script that discovers MP3 files and groups them by size.

## Repeated analysis

Use `prepare(path, settings=None, *, device="auto") -> PreparedTrack` to capture a recording in
memory and `prepared.analyze(settings=None) -> Track` to adjust the thresholds.
For a collection, `analyze_batch(paths, *, settings=None, workers=None, cache_dir=None, backend="auto", device="auto")`
returns a [`BatchReport`](json.md#batch-reports). Iterate it directly or
access its `results` tuple. Each `BatchResult` contains `path`, `track` and
`error`. Read `integrity_summary` for the batch totals.
Choose `backend="thread"` or `backend="process"` to override automatic selection.
Use `workers=1` to run sequentially. Specify a private `cache_dir` for persistent results with either `analyze` or
`analyze_batch`. See [examples and cache invalidation](performance.md).

The `device` keyword on `analyze`, `prepare` and `analyze_batch` accepts
`"auto"`, `"cpu"` or `"cuda"`. Auto uses the same GPU operations as CUDA
with CPU fallback for both individual tracks and batches, including decoded PCM. See
[GPU requirements and fallback behavior](performance.md#nvidia-cuda).

Use `warmup(device="auto", *, background=False, idle_timeout_s=60)` before
a series of calls. It returns a boolean, or a `Future[bool]` when run in
the background. Call `shutdown()` to wait for active GPU work and release
the shared worker. See [Import a library in chunks](performance.md#import-a-library-in-chunks).

## Tempo selection

For a rhythm that admits several ways to count, inspect `track.bpm.alternatives`. To prefer a fast pulse or use a known source tempo, choose one of these calls.

```python
preferred = analyze("song.mp3", bpm_range=(160, 190))
fixed = analyze("song.mp3", bpm=174)
```

A range leaves tempo changes enabled and may yield a candidate outside the range. Fixed BPM applies to the whole track, including passages with weak rhythmic evidence. It sets the duration of a beat for change filtering and persistence. For equivalent counting rates the analyzer can use the same [energy window](algorithms.md#energy). For example, at 200 BPM it groups two beats per window to match one beat at 100 BPM. The fixed result has zero measured quality and no tempo sections.

### Follow a changing tempo

Both step thresholds now default to `None` for [automatic selection](algorithms.md#isolated-pulses-and-tempo-changes). Pass `tempo_percent=5.0, tempo_seconds=8.0` for the previous fixed limits. Setting only one leaves the other automatic.

`track.bpm.main` gives the main pulse. For tracks with steps or continuous ramps this is the BPM of the longest stable section. `track.bpm.average` includes the time spent accelerating and slowing down. For earlier saved results use `track.bpm.main or track.bpm.average`. Either estimate can be unknown.

```python
print(track.summary().bpm, track.bpm.average)
for section in track.bpm.changes:
    if section.kind == "step":
        print(section.start_s, section.bpm)
for ramp in track.bpm.ramps:
    print(ramp.start_s, ramp.end_s, ramp.direction)
    for point in ramp.points:
        print(point.time, point.bpm)
```

## Lighting controls

Call `lighting(track, hysteresis=0.2)` once after analysis or when loading a saved
`Track`. The result is a `LightingTrack`. It supports the same position and preview
queries, returning `LightingState` and `LightingChange` objects with integer levels.
Build it once per recording and margin. All queries are independent of playback
order, including seeks and loops.

```python
from pathlib import Path

from soniccontour import LightingTrack, Track, lighting

track = Track.from_json(Path("analysis.json").read_bytes())
controls = lighting(track, hysteresis=0.2)
print(controls.energy.global_level, controls.at(5).level)
for change in controls.upcoming_changes(5, 10):
    print(change.start_s, change.before, change.after, change.delta)

with Path("song.lighting.json").open("x", encoding="utf-8") as output:
    output.write(controls.model_dump_json(indent=2))
saved = LightingTrack.model_validate_json(Path("song.lighting.json").read_bytes())
```

The margin must be finite and in `[0, 0.5)`. Zero disables hysteresis. Invalid
margins raise `ValueError`. The source `Track` stays unchanged. See the
[lighting format](json.md#lighting-format) for timing and rounding.

## Query a saved result

```python
from pathlib import Path
from soniccontour import Change, State, Track

saved = Track.from_json(Path("analysis.json").read_bytes())
position = min(5.0, saved.file.duration_s)

state: State = saved.at(time_s=position)
print(state.level, state.relative, state.activity)
print(state.bpm, state.key, state.camelot)

preview: tuple[Change, ...] = saved.upcoming_changes(time_s=position, lookahead_s=8.0)
for event in preview:
    print(event.start_s - position, event.direction, event.delta)
```

Both queries use original-file seconds. A position must be finite and between zero and `file.duration_s`, inclusive. The preview duration must be finite and nonnegative. Out-of-range values raise `ValueError`. Each call depends only on the saved data and the supplied times. A seek or loop requires no reset.

### Track.at(time_s) → State

Returns `time`, absolute `level`, track-relative `relative`, rhythmic `activity`, local `bpm`, key name in `key` and `camelot` code. During a tempo ramp the query interpolates between adjacent BPM measurements. Elsewhere tempo and key follow the current section when present. Otherwise they use the track-wide estimates. Check optional values for `None` before using them.

The query interpolates between overview samples, adding anchors at event boundaries. A step at 39.65 s takes effect at that position, even with samples at 39 and 40 s. A ramp interpolates between the estimated levels at its edges. Activity follows the overview. The final sample extends to the end of the recording, subject to any later transition.

### Track.trend_at(time_s) → EnergyTrend or None

Look up a sustained rise or fall by source time. The start is included and the end is excluded. A position outside the file raises `ValueError`. The same query on a lighting track returns a `LightingTrend` with integer levels. For example, a controller can choose a color palette from the trend direction and still respond to individual changes in brightness.

```python
position = 0.0  # Replace with the player's source position in seconds.
active = track.trend_at(position)
if active is not None:
    print(active.direction, active.after, active.end_s - position)
for trend in track.energy.trends:
    if position < trend.start_s <= position + 60:
        print("Upcoming trend", trend.start_s, trend.direction)
```

### Track.upcoming_changes(time_s, lookahead_s) → tuple of Change

This query returns individual changes. Long trends are available separately in `track.energy.trends`. Events qualify by **start time** in the half-open interval `(time_s, time_s + lookahead_s]`. An event starting exactly now belongs to the current state. A ramp already in progress will therefore be absent from the preview. A zero-length window returns an empty tuple.

For continuous playback, the events crossed between `previous` and `current` come from `track.upcoming_changes(previous, current - previous)`. Check for seeks and loops before interpreting that interval as played audio. The [OSC guide](integrations/djay-osc.md) demonstrates this distinction.

## Find the strongest passage

New analyses include the highest sustained energy and its time range.
The [peak window](algorithms.md#peak-energy) covers up to 15 seconds.
Earlier analyses can omit these fields. Reanalyze the source to populate them.

```python
energy = track.energy
if energy.peak_level is not None:
    print(energy.peak_level, energy.peak_start_s, energy.peak_end_s)
```

## Sort recordings by energy

Use `track.energy.normalized_level` to compare tracks with different mastering
levels. It uses [partial loudness compensation](algorithms.md#sorting-by-energy).
A saved analysis that predates this field returns `None`. Reanalyze the
recording for a consistent comparison, or fall back to the original score.

```python
from pathlib import Path

from soniccontour import Track


def sorting_level(track: Track) -> float:
    score = track.energy.normalized_level
    return track.energy.global_level if score is None else score


tracks = [Track.from_json(path.read_bytes()) for path in Path("analyses").glob("*.json")]
ordered = sorted(tracks, key=sorting_level, reverse=True)
```

`track.energy.global_level` and `lighting(track)` retain the original scale.
Use `track.at(position_s)` or the lighting timeline for playback.

## Serialization

| Call | Result |
| --- | --- |
| `track.to_json()` | Compact JSON text |
| `track.to_json(indent=2)` | Indented JSON text |
| `track.model_dump(mode="json")` | Python dictionary with JSON-compatible values |
| `Track.from_json(data)` | Validated track from JSON text or bytes |
| `Track.model_json_schema()` | Dictionary describing the data contract |

Invalid JSON or a payload that fails model validation raises a Pydantic validation error, a subclass of `ValueError`. Loading JSON performs no audio decoding. The model requires known fields and finite numbers. Data producers must also preserve the time ordering described in the [JSON reference](json.md).
