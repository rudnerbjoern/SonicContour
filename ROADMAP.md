# Roadmap

## 0.6.0 — Tempo, key and energy accuracy

- Identify where tempo estimates miss short changes or report half or double the beat rate.
- Assess how reliably quality scores flag ambiguous tempo and key estimates.
- Use [blind listening feedback](docs/calibration.md) to refine energy rankings
  and peak selection across genres and mastering levels.

## 0.7.0 — Faster analysis

Target a median [uncached analysis time](docs/performance.md#measure-a-change)
below 500 ms for a four-minute stereo MP3 while preserving transition timing
and keeping memory use in check.

## 1.0.0 — Stable interfaces

Define compatibility guarantees for the Python API, CLI and JSON format across
releases and how incompatible changes will be introduced.

## Under consideration

- Evaluate support for AAC and ALAC, including M4A containers.
- Offer an opt-in preview and update of MP3 tags for BPM, key and energy.
  Keep analysis read-only by default and preserve artwork and unrelated tags.
- Explore standalone [lighting plan](docs/integrations/lighting-plan-v1.md)
  exports and improve [live cue timing](docs/integrations/djay-osc.md) with external players and fixtures.
