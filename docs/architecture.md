# Architecture

SonicContour works in two stages. The offline stage measures an MP3 and returns a self-contained `Track`. The playback stage queries that object or loads it from JSON, even on a machine without the original audio.

## Offline analysis

```mermaid
flowchart TD
    mp3["MP3 file"] --> decode["Decode audio"]
    decode --> info["Measurements and metadata"]
    decode --> mono["12 kHz mono signal"]
    mono --> rhythm["Rhythm features"]
    mono --> tonal["Tonal features"]

    rhythm -->|Band power and onsets| tempo["Tempo"]
    rhythm -->|Band power and onsets| energy["Energy"]
    tempo -->|Local periods and window mode| energy
    tonal -->|Pitch classes| energy
    tonal -->|Pitch classes and bass| key["Key"]

    info --> track(["Track"])
    rhythm -->|Onsets| ramps["Tempo ramps"]
    tempo -->|Candidate sections| ramps
    ramps --> track
    energy -->|Calibrated levels| trends["Long energy trends"]
    trends --> track
    energy --> track
    key --> track
```

All package modules live in [src/soniccontour](../src/soniccontour/).

| Module | Responsibility |
| --- | --- |
| `__init__.py` | Export public analysis, playback and lighting APIs |
| `analyzer.py` | Prepare one recording and apply settings to its features |
| `batch.py` | Bound concurrent inputs by CPU and memory and collect ordered results |
| `cache.py` | Verify content, settings and version and atomically store opt-in results |
| `audio.py` | Decode, measure original audio, resample and extract rhythmic features |
| `tempo.py` | Estimate pulse and sustained tempo regions and supply local analysis periods |
| `contours.py` | Track gradual tempo motion and summarize long energy rises and falls |
| `tonality.py` | Build pitch-class profiles, score keys and track modulations |
| `energy.py` | Estimate intensity, locate transitions, evaluate persistence and sample the overview |
| `lighting.py` | Precompute ten integer levels with hysteresis for repeatable position queries |
| `models.py` | Define typed values, serialization, state and preview queries |
| `cli.py` and `__main__.py` | Expose the same analysis through a console command and Python module |

The numerical stages use NumPy and SciPy. They share features derived from a reduced-rate signal. The integrated loudness and sample levels come from the original decoded channels. The decoder reads the recording into memory, so give long tracks adequate memory and keep this stage off playback threads.

Pydantic models define the public data contract. The wheel includes a [schema](../src/soniccontour/track.schema.json) and a `py.typed` marker. Keep the generated schema consistent with `Track.model_json_schema()`. Package versions and data versions evolve independently. When updating a model, check that the [sample analysis](../tests/fixtures/demo-v1.json) still loads and that the Python API and CLI agree.

## Playback

The track stores a time-ordered flow, transitions, long trends and optional tempo and key sections. A tempo ramp carries its own samples for interpolation. Energy windows use the original local periods. Neither the ramp estimates nor the long trends feed back into energy detection. Position queries select nearby entries by binary search. They keep no playback cursor, so a query after a seek works like any other query. Transition boundaries add anchors between overview samples. This lets a controller respond immediately even with a coarse overview.

The [djay example](integrations/djay-osc.md) keeps transport state separately for each deck. The application owns the receiver, clock, mixer policy, scheduling and outputs. A single saved track can serve multiple independent playheads.

## Data ownership

The analyzer opens the original recording for reading. By default it writes no files. The [optional cache](performance.md) stores validated results separately from user exports. A JSON result can identify the file, artist and title. Keep personal analyses and listening notes separate from test fixtures. Use [the synthetic demo](../examples/generate_demo.py) to reproduce behavior in bug reports.

See [Analysis methods](algorithms.md), [Python API](python-api.md), [CLI](cli.md) and [JSON reference](json.md).
