# Roadmap

## Tempo, key and energy accuracy

Use SonicContour's current key and tempo estimates as the baseline. Compare
all candidates on the same independently annotated recordings across genres.
Keep tuning tracks separate from evaluation tracks.

- For **key detection**, compare Krumhansl–Kessler, Temperley, Aarden–Essen and
  [EDMA](https://essentia.upf.edu/reference/std_Key.html) profiles using
  the same chroma features. Evaluate KeyFinder separately as a complete
  key detector.
- Evaluate **tempo estimation** across musical genres on independently labeled
  recordings, including a separate held-out set.
- Explore letting users choose key and tempo algorithms independently if the
  comparison shows clear advantages for different kinds of music.
- Compare short changes, ramp timing and half-time or double-time errors
  on those recordings where the estimators support each task.
- Report exact key matches and common confusions by genre.
- Assess how reliably quality scores flag ambiguous tempo and key estimates
  on independently labeled recordings.
- Check CPU and CUDA agreement on key and energy transitions and evaluate
  tempo differences on independently labeled recordings.
- Use [blind listening feedback](docs/calibration.md) to refine energy rankings
  and peak selection across genres and mastering levels.

## Faster analysis

Target a median [uncached analysis time](docs/performance.md#measure-a-change)
below 500 ms for a four-minute stereo MP3, including decoding and frame
checks. Preserve transition timing and track peak memory use.

- Measure how much decoding and MP3 integrity checks contribute to total
  analysis time on CPU and CUDA, separating GPU startup from warm runs.
- Evaluate whether tuning worker limits to the mix of file lengths and
  codecs improves throughput for large library imports.

## Stable interfaces

- Define compatibility guarantees for the Python API, CLI and JSON format,
  including how older readers should handle new optional fields.
- Define a deprecation policy and migration paths for incompatible changes.

## Audio formats, tags and lighting

- Evaluate support for AAC and ALAC, including M4A containers.
- Offer an opt-in preview and update of MP3 tags for BPM, key and energy.
  Keep analysis read-only by default and preserve artwork and unrelated tags.
- Explore standalone [lighting plan](docs/integrations/lighting-plan-v1.md)
  exports and improve [live cue timing](docs/integrations/djay-osc.md) with external players and fixtures.
