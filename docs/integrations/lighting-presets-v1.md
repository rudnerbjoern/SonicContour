# Lighting presets for clear drops and calmer phrases

Version 1.0 · [Parameter file](lighting-presets-v1.json) · [Listening room](../listening.md) · [djay and OSC](djay-osc.md)

Start with **electronic** for a mixed set. Keep a strong change on its musical
cue. Allow small movements inside a phrase to adjust brightness within the
current scene. Reserve a new scene for a clear jump or sustained movement.
These are rehearsal settings. SonicContour leaves the choice of scenes and
fixture timing to your controller.

## Choose a starting point

| Listening room control | Electronic | Dynamic | Steady |
| --- | ---: | ---: | ---: |
| Fixed BPM | Auto | Auto | Auto |
| Minimum change | 1.0 | 1.0 | 1.0 |
| Minimum beats | 2 | 2 | 2 |
| Persistent after (beats) | 8 | 8 | 8 |
| Lighting hysteresis | **0.30** | **0.20** | **0.35** |

- **Electronic** suits house, techno and drum & bass with clear breaks and
  drops. Check the first beat of the return and the progression into it.
- **Dynamic** preserves the default response. Try it for a subtle change
  in a vocal arrangement, a hip-hop beat cut, a rock chorus or a live band.
  Use it whenever a wanted single-stage accent disappears.
- **Steady** suits a busy groove that repeatedly crosses the same threshold.
  Check whether the opening of a chorus or the first hit after a break still
  reaches the intended stage. Back off to 0.30 if the response feels late.

Choose by musical behavior. The analyzer identifies steps, ramps and long
trends. It does not label verses, choruses, drops or phrase boundaries.
Use djay beat and phase information if the controller needs musical alignment.

## Apply the settings

In the listening room, select **Lighting levels** to show the lighting
settings. Clear **Fixed BPM** for Auto. Enter the other four values under
**Detection**, select **Reanalyze** and enable **Light preview**. Use **Save lighting** to export the held stages.
The preset file is a versioned reference for Python and manual entry. The
listening room and CLI have no preset importer.

For the electronic preset, run this command from the project root with an
existing [audio file](../../README.md#supported-audio) and a fresh output filename.

```sh
uv run --locked soniccontour "song.mp3" --interval-s 1 --min-change 1 --min-beats 2 --persistent-beats 8 --lighting --hysteresis 0.30 -o "song.electronic.v1.json"
```

In Python, one analysis serves all three presets. Select a different
hysteresis without decoding again.

```python
import json
from pathlib import Path

from soniccontour import analyze, lighting

path = Path("docs/integrations/lighting-presets-v1.json")
config = json.loads(path.read_text(encoding="utf-8"))
track = analyze("song.mp3", **config["analysis"])
controls = lighting(track, **config["presets"]["electronic"])

position_s = 5.0
stage = controls.at(position_s).level
upcoming = track.upcoming_changes(position_s, 4.0)
```

Read `stage` at each source position. Keep the detailed track for the
detector's steps, ramps and trends. An event can disappear from the lighting
export when its rounded endpoints coincide. A held stage can also change
between detected events. A controller using only the lighting JSON can
query `controls.upcoming_changes` for the visible events.

## Why these settings work together

**Detection** identifies changes worth marking. Two beats at 120 BPM last
one second. Keeping this threshold low leaves room for short breaks. A
four-beat break can be detected without being persistent. Eight beats set
the persistence flag and impose no waiting time during playback. A minimum
change of 1.0 applies before the upper energy scale is expanded.

**Hysteresis** controls how easily the integer output crosses a boundary.
With a margin of 0.30, a light on 6 moves up to 7 at 6.80. Once on 7 it
moves back down at 6.20. Small oscillations around 6.50 leave the current
stage alone. The margin is measured in energy levels. It cannot guarantee
a minimum time between switches. Larger margins can also shift a ramp
crossing or reduce the size of a jump.

Leave the overview at one second initially. Coarsening it can obscure short
movement. Raising **Minimum beats** or **Minimum change** can remove useful
event anchors while the sampled curve continues to cross stage boundaries.
Check the tempo first if the beat count looks wrong. Use a fixed BPM only
for a known constant tempo. It disables tempo change detection.

## Optional controller policy for slow fixtures

The [optional lighting plan proposal](lighting-plan-v1.md) illustrates how
to apply these decisions separately to PARs, bars, moving heads, mirror-ball
spots and dedicated strobes.


The following policy belongs in the OSC/DMX receiver. The JSON file above
contains only settings SonicContour accepts today. Try the presets first.

| Incoming movement | Suggested scene response |
| --- | --- |
| Step of two or more stages in either direction | Apply the target on the event. Bypass any pending single-stage hold. |
| One-stage accent explicitly marked as important | Allow it on the cue, even if it is short. |
| Unmarked 6 → 7 → 6 within one second | Keep scene 6. Optionally vary brightness inside that scene. |
| One-stage change that holds | Use the new scene at the crossing if the preview confirms it will hold. |
| 6 → 7 → 8 → 9 during a build | Treat it as one rise. Fade a continuous parameter along the ramp and keep the movement pattern until the next clear accent. |

Use the precomputed timeline to look ahead. Start with **one second of real
playback time** for an adjacent excursion. Increase to 1.5 seconds if the
rig still hunts between two scenes, or reduce to 0.5 seconds if small musical
accents disappear. This is a proposed controller setting. Do not delay all
changes by that amount.

1. Collapse consecutive equal values in the held lighting flow. For a move
   from A to B with a difference of one, inspect the next distinct stage C.
2. Suppress the excursion only if C returns to A inside the time limit and
   no protected cue or intended ramp would be lost. A continuing rise or fall
   passes through. If the future is unknown, keep the original cue.
3. Keep the scene decision separate from the energy reading. Use the original
   energy and activity for subtle dimmer changes. Prepare slow movements in
   advance and keep the visible accent on the beat.
4. Convert real seconds to source seconds using playback speed. Never preview
   past an active loop boundary. After a seek, deck change or loop wrap, clear
   pending actions and read the appropriate state at the new position. Follow
   the [transport rules](djay-osc.md#handle-seeks-loops-and-duplicate-messages).

## Rehearse on the actual rig

1. Start with a preview or a single dimmer. Mark a hard drop, a four-beat
   break, a gradual build, a quieter section and a busy 16-beat phrase.
   Use the same positions and playback speed for each comparison.
2. Compare 0.20, 0.30 and 0.35. Count one-stage returns in under a second.
   Separately record missed cues, the stage reached on each cue and any lag
   between the musical hit and the visible response.
3. In the [listening room demo](../listening.md#try-the-demo), check the fall
   near 36.52 s and the drop at 37.50 s. For a four-beat timing check, open
   the 120 BPM [command-line example](../../README.md#try-it-locally).
   Confirm the fall near 8.17 s and return near 10.17 s. Keep both changes
   even though the break is shorter than eight beats.
4. If the selected stage is correct on time but the fixture arrives late,
   measure the rig. Record the command and visible response together over
   several repetitions. Test dimmer, color and movement separately. Use the
   measured delay as a starting lead for that fixture or effect only. Check
   fades and speed limits on the desk before changing the analysis.
5. Keep the smallest margin that removes distracting returns while preserving
   the intended accents. Try the controller policy only if none of the three
   margins works. Record the preset version, track position, playback speed,
   fixture, margin, missed cues, rapid returns and measured lag for each run.

The [track summaries](../json.md#energy) help select music. Use the live
position and the local lighting timeline to drive the show. No preset sends
OSC or DMX commands or changes the source recording.
