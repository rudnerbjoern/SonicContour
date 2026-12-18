# Virtual stage and fixture groups

The [virtual stage](../listening.md#virtual-stage) previews one recording
in the browser. The wash, LED bars, moving heads, mirror-ball spots and
accent panels can be enabled independently. The preview sends no hardware
commands and adds no fields to the exported analysis or lighting JSON.

Use local energy for the overall intensity and activity for the amount
of movement. Two passages at level 7 can look different. A sustained chord
can have an open, nearly still wash. A percussion-heavy passage at the same
level can move across the bars while the wash stays steady.

## Preview behavior

The stage uses the current detection settings. Try the
[electronic preset](lighting-presets-v1.md) first for dance music.

- **One stage.** Keep the palette, moving-head path and mirror-ball decision.
  Fade a single level over 0.8 seconds. Skip an adjacent return within one
  second in the wash unless a strong step or ramp intervenes. The chart and
  exported lighting timeline still show every crossing.
- **Detected step of two or more stages.** Apply the new wash on the step.
  Open the LED bars and cross the floor beams on a rise. Pull the bars
  inward and narrow the beams on a fall. Hold this formation for a second
  and ease it back over 0.6 seconds. The panels show amber for a rise and
  blue for a fall. User annotations remain independent listening references.
- **Ramps and longer trends.** Interpolate movement and brightness. Give
  local changes priority within a long trend. Crossing a level boundary
  does not retrigger an accent.
- **Scene selection.** Choose the initial palette by stage, Lagoon for 1–4,
  Aurora for 5–7 and Ember for 8–10. Reconsider the palette at the end of
  a persistent change of at least two stages. At these decisions, automatic
  mirror-ball spots fade in over 1.5 seconds at levels 1–4, fade back at
  6 or above and keep the previous choice at 5.
- **Timing.** Integrate rhythmic activity along source time to determine the
  phase of the chase and head movement. Pausing, jumping between sections
  and returning to a loop start produce repeatable frames.

The track-wide, normalized and peak scores can help an operator browse music.
They never grant permission for effects or predict the next beat.

## Example passage

This invented timeline illustrates the same decisions for a dance break
and a band returning to a chorus. Section names are optional operator notes.

| Source time | Energy | PARs and bars | Moving heads | Mirror-ball spots | Accent |
| --- | --- | --- | --- | --- | --- |
| 0–16 s | Sustained 3 | Quiet single-color wash | Rest | Fade in | None |
| 16–30 s | Ramp 3 → 6 | Open the wash, increase chase speed | Gradually widen travel | Fade back as the build establishes itself | None |
| 30–32 s | Short fall to 4 | Pull back, retain palette | Prepare the next position | Stay off | Single dimmer dip |
| 32 s | Step 4 → 9 | Reveal the new palette | Reveal the prepared position | Off | One coordinated reveal |
| 32–48 s | 9 → 8 → 9 | Keep the look through a short dip | Continue the same path | Off | No repeated trigger |
| 48 s | Sustained fall to 3 | Return to a soft wash | Slow down | Fade in | Release |

## Strobe accents

The preview shows the direction of a step as a steady color on two
panels. Pause at a step to inspect the cue without a flashing effect.

## Playback and seeking

Seeking to a source position restores the same visual state. Looping a
passage repeats its cues. Skipped cues do not fire when playback resumes.
For integration with a player, see [djay transport](djay-osc.md).
