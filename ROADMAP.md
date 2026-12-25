# Roadmap

## Tempo, key and energy accuracy

Use SonicContour's current key and tempo estimates as the baseline. Compare
all candidates on the same independently annotated recordings across genres.
Keep tuning tracks separate from evaluation tracks.

- For **key detection**, compare Krumhansl–Kessler, Temperley, Aarden–Essen and
  [EDMA](https://essentia.upf.edu/reference/std_Key.html) profiles using
  the same chroma features. Evaluate KeyFinder separately as a complete
  key detector.
- For **tempo estimation**, compare Percival–Tzanetakis, the global tempo estimator from
  [Ellis's beat tracker](https://www.ee.columbia.edu/~dpwe/pubs/Ellis07-beattrack.pdf)
  and Essentia's [RhythmExtractor2013](https://essentia.upf.edu/reference/std_RhythmExtractor2013.html)
  with both `multifeature` and `degara`.
- Explore letting users choose key and tempo algorithms independently if the
  comparison shows clear advantages for different kinds of music.
- Identify where tempo estimates miss short changes or report half or double the beat rate.
- Report exact key matches and common confusions by genre. Measure tempo
  errors separately for steady passages and changes.
- Assess how reliably quality scores flag ambiguous tempo and key estimates.
- Check whether CPU and CUDA rounding differences affect reported tempo,
  key or transition times.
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
