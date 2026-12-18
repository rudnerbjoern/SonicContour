# Faster offline analysis

Use a saved `Track` for playback. Prepare a recording once when adjusting detection
settings, or enable a disk cache for repeated runs with the same options.

## Adjust thresholds in memory

```python
from soniccontour import Settings, lighting, prepare

prepared = prepare("song.mp3")
original = prepared.analyze()
stronger = prepared.analyze(Settings(min_change=1.5, min_beats=3))
controls = lighting(stronger, hysteresis=0.25)
print(controls.at(12.5).level)
```

A snapshot contains measured features, key, tempo and energy windows. It releases
the decoded audio. Repeated calls use the same source timeline even after a seek,
file replacement or deletion. Prepare again to see changes to the recording.
Each supplied `Settings` replaces the complete configuration. An omitted argument
uses the settings passed to `prepare`. Changing the fixed BPM, preferred range,
tempo threshold or minimum tempo duration triggers fresh timing and window
calculations. Changes to lighting hysteresis need only a new `lighting(track)`.

The [listening room](listening.md) shares the decoded channels between the
analyzer and peak display. Each server keeps the last snapshot and waveform in
memory and verifies the uploaded bytes before reuse.

## Optional result cache

```python
from pathlib import Path
from soniccontour import analyze

directory = Path.home() / ".soniccontour" / "results"
track = analyze("song.mp3", cache_dir=directory)
```

The cache is disabled by default. Choose a trusted, private directory outside the
repository. Entries contain a checksum and detailed analysis JSON, including
filenames and any artist or title. Anyone able to write to that directory could
replace both the checksum and the result. Use `Track.to_json()` for an export.

A lookup hashes all source bytes, including tags, with SHA-256. The filename,
all analysis settings, package version and analysis revision are part of the key.
The same input and settings share results between Python, CLI and batch calls.
Lighting is derived on demand. A hit still requires reading the file, so storage
speed and file size matter. Use `Track.from_json()` for playback without the file.

Invalid checksums, malformed results and read errors cause fresh analysis.
Writes use a temporary file in the same directory and atomic replacement.
Concurrent misses may compute twice. A failed cache write leaves the analysis
usable. Avoid editing a recording during analysis. Old entries remain until
you delete them. To clear space, remove the generated `.cache` files when idle.
Increment `_ANALYSIS_REVISION` in `cache.py` for changes affecting results between
package releases.

## Analyze multiple files

```python
from soniccontour import Settings, analyze_batch

results = analyze_batch(["first.mp3", "second.mp3"], workers=2, settings=Settings(min_change=1.5))
for result in results:
    if result.track is None:
        print(result.path, result.error)
    else:
        print(result.path, result.track.energy.global_level)
```

Results follow input order, including duplicates. Pass `cache_dir` for persistent
reuse. Each worker processes one file without creating another analysis pool.
A single-file `analyze` call can overlap the native-rate loudness measurement
with musical feature extraction. Both modes use the same full-resolution audio.

Threads share the scientific libraries and avoid starting a Python interpreter
per worker. Two concurrent files are the default upper bound. Set `workers=1`
for sequential operation. A higher requested limit is capped by the file count,
logical CPUs and estimated free memory. The estimate reserves 512 MiB for the
host and at least 512 MiB per worker, increasing with the largest decoded file.
Unknown memory budgets fall back to one worker. This is a scheduling estimate.
Long recordings can still exhaust memory. The list retains results for all
inputs, so split very large collections into smaller batches. If the host already
parallelizes files, pass one worker per batch to avoid competing for CPUs.

## Measure a change

Run in a locked checkout. No music library or network service is required.

```sh
uv run --locked python -m examples.benchmark --batch 2 --workers 1
uv run --locked python -m examples.benchmark --batch 2 --workers 2
uv run --locked python -m examples.benchmark "song.mp3"
```

The default is a deterministic four-minute, 44.1 kHz stereo signal with a
changing bass pattern, synthetic drums and a tone. Temporary recordings and
cache entries are removed automatically. Keep reports outside the repository.
Record CPU, memory, OS, VM or physical host and the Python environment alongside
the report. Use the same script and dependencies on both revisions. To test an
older checkout without the script, copy just `examples/benchmark.py` into its
`examples` directory. Earlier versions run the batch sequentially. Alternate
revisions, compare medians of at least three runs on an idle host and divide
old time by new time for each speedup. Compare hashes on the same machine and
codec versions. Different encoders may produce different inputs.

| Field | What it measures |
| --- | --- |
| `import_process_ms` | Fresh Python process including package import and exit |
| `cold_process_analysis_ms` | Fresh process including imports, one uncached analysis and exit |
| `uncached_ms` | First analysis in the benchmark process with listening and numerical imports already loaded |
| `listening_with_waveform_ms` | Server computation, JSON serialization and parsing, excluding HTTP, upload and browser rendering |
| `waveform_ms` | Time inside the peak generator, included in the listening measurement. Includes a second decode on older revisions |
| `listening_reanalysis_ms` | Same review after changing the minimum change to 1.5 |
| `reanalysis_ms` | Median of five threshold analyses of a prepared track |
| `cache_fill_ms`, `cache_hit_ms` | Initial analysis with cache write, then median of nine verified reads |
| `json_load_ms`, `query_ms` | Mean of 25 loads from memory and 1,000 playback queries respectively |
| `batch_ms`, `tracks_per_minute` | Uncached repetitions of the same input including worker startup and shutdown |
| `peak_mib`, `peak_after_batch_mib` | Process high-water marks after first analysis and after batch, including setup where available |

Process startup leaves OS file caches intact. Timings overlap and should be
compared independently. The result hashes cover detailed and lighting JSON,
including timestamps. The waveform has its own hash. Synthetic benchmarks
measure throughput and reproducibility. Use independent listening examples
to assess musical accuracy.
