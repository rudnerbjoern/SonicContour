# Optional lighting plan for multiple fixture groups

Version 1.0 of the design proposal · [Available detection presets](lighting-presets-v1.md) · [djay transport](djay-osc.md)

Give each musical signal a different job. A bass return can open a wash and
reveal a prepared moving-head position on the same beat. During the next
phrase the track can move between levels 7 and 8 without restarting the
movement or changing the palette.

The [virtual stage](../listening.md#virtual-stage) implements a local preview
for one recording. The receiver connection and separate plan format below
are proposals. The existing analysis, lighting JSON and CLI remain unchanged.

## From one track to several controls

```mermaid
flowchart LR
    A["Detailed analysis"] --> P["Optional lighting plan"]
    B["Held lighting stages"] --> P
    P --> S["Scene, brightness, motion and accents"]
    D["djay position, deck mix and beat phase"] --> R["Existing receiver"]
    S --> R
    O["Operator limits and fixture patch"] --> R
    R --> W["PARs and bars"]
    R --> M["Moving heads"]
    R --> G["Mirror-ball spots"]
    R --> X["Accent routing"]
    X --> F["Selected fixture groups"]
```

SonicContour would prepare a time-ordered plan in source seconds. The
receiver would own the fixture patch, colors, travel limits, fades, device
latency, beat alignment and DMX output. A plan could be reused on a different
rig. Removing a fixture group would leave the other groups operational.

| Independent control | Musical input | Response |
| --- | --- | --- |
| Wash brightness | Local held stage | Follow the intensity with a fade inside the current scene |
| Palette | Persistent change or a deliberate scene cue | Keep the current colors through small fluctuations |
| Bar pattern | Rhythmic activity and the receiver's beat phase | Vary the spread and speed of a continuous chase |
| Moving-head motion | Ramp, long trend and sustained stage | Widen or narrow the path gradually. Let the receiver limit speed and travel |
| Mirror-ball focus | A sustained quiet passage or a selected scene | Fade the spot in or out while the rest of the rig leaves visual space |
| Accent | A distinct step or an operator mark | Send one cue with a direction and strength. A color reveal is the default |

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

A receiver could add manual cues and use a measured lead to prepare slower
devices before revealing their new positions at the musical cue.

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

An illustrative cue at 32 seconds could look like this.

```json
{
  "time_s": 32.0,
  "stage": 9,
  "wash": {"brightness": 0.9, "palette": "contrast"},
  "bars": {"pattern": "spread", "motion": 0.7},
  "heads": {"path": "wide", "motion": 0.6},
  "mirror_ball": {"spot": 0.0},
  "accent": {"id": "rise-32", "type": "reveal", "strength": 1.0}
}
```

Brightness, motion, spot and strength use relative values from 0 to 1.
The receiver maps these requests into its own allowed ranges. The cue does
not specify a DMX address, a motor position or a flash rate.

## Strobe accents

A dedicated strobe has its own fixture group. PARs, LED bars, moving heads
and mirror-ball spots can also have a strobe channel. SonicContour identifies
the musical cue once. The receiver can map it to one or more available groups
and choose how to render it. The preview uses a steady color on two panels so
the direction of the cue is visible even on a paused frame.

## Rehearsal checklist

- Replay a four-beat break and verify that both edges have one visual response.
- Replay a ramp and an adjacent oscillation. The first should build smoothly,
  the second should keep the selected scene.
- Compare two passages at the same stage with different rhythmic activity.
- Disable moving heads and mirror-ball spots. Wash and bars should still work.
- Pause, seek across a cue and loop a passage. The same source position should
  produce the same look without replaying missed cues.

Multiple decks, fixture routing and hardware timing belong to the receiver.
A separate plan export remains a proposal.
