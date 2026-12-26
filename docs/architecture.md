# Architecture

SonicContour analyzes audio files offline for tempo, key and energy. Each recording
produces a self-contained `Track`. A music library can use `track.summary()`
to extract catalog fields. Playback queries and lighting controls are optional
uses of that same analysis.

## Offline analysis

```mermaid
flowchart TD
    source["MP3, WAV, FLAC, AIFF or Ogg Vorbis"] --> decode["Identify and decode audio"]
    pcm["PCMSource from a host decoder"] --> native["Read-only native channels"]
    decode --> native
    native --> info["Measurements and metadata"]
    native --> mono["12 kHz mono signal"]
    mono --> rhythm["Rhythm features"]
    mono --> tonal["Tonal features"]

    rhythm -->|Band power and onsets| tempo["Tempo"]
    rhythm -->|Band power and onsets| energy["Energy"]
    tempo -->|Local periods and window mode| energy
    tonal -->|Pitch classes| energy
    tonal -->|Pitch classes and bass| key["Key"]

    info -->|Integrated LUFS| sorting["Normalized track energy"]
    energy -->|Long-window terms| sorting
    sorting --> track
    info --> track(["Track"])
    rhythm -->|Onsets| ramps["Tempo ramps"]
    tempo -->|Candidate sections| ramps
    ramps --> track
    energy -->|Calibrated levels| trends["Long energy trends"]
    energy -->|Calibrated levels| peak["Strongest 15-second passage"]
    peak --> track
    trends --> track
    energy --> track
    key --> track
    track --> summary["TrackSummary for a music library"]
    track --> json["Complete analysis JSON"]
    track -. optional .-> playback["Playback queries"]
    track -. optional .-> controls["Lighting controls"]
```

All package modules live in [src/soniccontour](../src/soniccontour/).

| Module | Responsibility |
| --- | --- |
| `__init__.py` | Export public analysis, playback and lighting APIs |
| `pcm.py`, `_pcm_memory.py` | Validate decoded input, describe shared buffers and scope mappings to process jobs |
| `analyzer.py` | Prepare one recording and apply settings to its features |
| `batch.py`, `_batch_resources.py` | Select threads or processes, estimate file costs and schedule ordered results within CPU and memory budgets |
| `_batch_pool.py`, `_batch_worker.py` | Reuse child interpreters and exchange analysis requests and results over private pipes |
| `_device.py`, `_cuda.py`, `_device_pipe.py` | Select optional CUDA operations and serve worker requests on one reusable GPU thread per process |
| `cache.py` | Verify content, settings and version and atomically store opt-in results |
| `_formats.py` | Identify supported streams and read encoding details, titles and artists |
| `_mp3.py`, `_integrity.py` | Inspect MP3 frames, container lengths, FLAC sample counts and Ogg page boundaries |
| `audio.py` | Decode, measure original audio, resample and extract rhythmic features |
| `tempo.py` | Fit regular attacks, compare counting rates and detect tempo steps for local analysis |
| `contours.py` | Refine tempo ramps, select the longest stable section for catalog BPM and summarize energy trends |
| `tonality.py` | Build pitch-class profiles, score keys and track modulations |
| `energy.py` | Estimate intensity, locate transitions, evaluate persistence and sample the overview |
| `lighting.py` | Provide the optional lighting API and preserve existing imports |
| `_lighting.py` | Load control types and compute held integer levels only when requested |
| `models.py` | Define typed values, serialization, state and preview queries |
| `cli.py` and `__main__.py` | Expose the same analysis through a console command and Python module |
| `worker.py`, `protocol.py` | Validate [JSON Lines requests](worker.md) and manage CPU and GPU resources across CLI batches |

The numerical stages use NumPy and SciPy. They share features derived from a reduced-rate signal. The integrated loudness and sample levels come from the original decoded channels. The decoder reads the recording into memory, so give long tracks adequate memory and keep this stage off playback threads.

Pydantic models define the public data contract. The wheel includes a [schema](../src/soniccontour/track.schema.json) and a `py.typed` marker. Keep the generated schema consistent with `Track.model_json_schema()`. Package versions and data versions evolve independently. When updating a model, check that the [sample analysis](../tests/fixtures/demo-v1.json) still loads and that the Python API and CLI agree.

## Catalog and optional views

The Python API, CLI and listening room use `Track.summary()` for the
[same eight fields](json.md#track-summary) and any integrity warnings.
The scanner tracks offsets per input, independently of decoder diagnostics
on shared stderr. A failed bulk read triggers a blockwise retry to recover a
decodable prefix. Snapshots and cached tracks preserve warnings.
File and PCM batches return an iterable `BatchReport`. The CLI serializes its
ordered `results` and `integrity_summary` in one [object](json.md#batch-reports).
The worker retains counts across requests and releases completed rows.
The listening room initially requests only analysis data. Its optional
lighting and A/B views can request held levels from the current snapshot.
The server reuses prepared features when the recording digest and analysis
device match. Lighting and A/B requests also have to match the active
settings and hysteresis.

## Playback

The track stores a time-ordered flow, transitions, long trends and optional tempo and key sections. A tempo ramp carries its own samples for interpolation. Energy windows use the original local periods. Neither the ramp estimates nor the long trends feed back into energy detection. Position queries select nearby entries by binary search. They keep no playback cursor, so a query after a seek works like any other query. Transition boundaries add anchors between overview samples. This lets a controller respond immediately even with a coarse overview.

The [djay example](integrations/djay-osc.md) keeps transport state separately for each deck. The application owns the receiver, clock, mixer policy, scheduling and outputs. A single saved track can serve multiple independent playheads.

## Data ownership

Both entry points feed the same snapshot builder with native channels,
RMS and source metadata. Only the file adapter decodes and reads tags.
PCM bypasses path inspection and caching. For process jobs each pool thread
holds its shared block through the worker reply and releases owned blocks
on exit, including exceptions. Workers only attach and close. POSIX workers
open read-only mappings without enrolling in a separate resource tracker.
Windows uses named shared memory until the last handle closes. The parent
retains the input for GPU requests and sequential recovery.

For file input the analyzer opens the original recording for reading. By default it writes no files. The [optional cache](performance.md) stores validated results separately from user exports. A JSON result can identify the file, artist and title. Keep personal analyses and listening notes separate from test fixtures. Use [the synthetic demo](../examples/generate_demo.py) to reproduce behavior in bug reports.

See [Analysis methods](algorithms.md), [Python API](python-api.md), [CLI](cli.md) and [JSON reference](json.md).

## Documentation sources

The README and public guides are the integration reference for humans and
[Context7](../CONTRIBUTING.md#context7). The repository configuration
selects those sources directly. The website renders a separate template
and generated demo. Python examples in the guides run as tests against
the package, without a second copy for indexing. Index refresh is external
to analysis, package installation and release workflows.
