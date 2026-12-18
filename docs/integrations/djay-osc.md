# Use SonicContour with djay Pro and an existing OSC receiver

A lighting controller can use SonicContour to decide **what to prepare** and djay to decide **when to play it**. Keep the saved analysis in memory and query it with each new source position. The controller applies faders and other live controls before choosing a scene.

Use the [lighting presets and rehearsal guide](lighting-presets-v1.md) to reduce
rapid stage reversals and keep important changes on the beat.

## How the signals reach the lights

```mermaid
flowchart TD
    file["Audio file"] --> analysis["SonicContour offline analysis"]
    analysis --> saved["Saved JSON analysis"]
    saved --> bridge["DjayBridge"]

    player["djay Pro"] -->|OSC| receiver["Your OSC receiver"]
    receiver -->|Track, position, BPM and loop| bridge
    receiver -->|Beat, phase and mixer controls| controller["Lighting controller"]

    bridge --> state["Current energy"]
    bridge --> upcoming["Upcoming changes"]
    bridge --> crossed["Changes just crossed"]
    state --> controller
    upcoming --> controller
    crossed --> controller
    controller -->|DMX| lights["Lighting fixtures"]
```

Analyze each [supported recording](../../README.md#supported-audio) once before the set. During playback, `DjayBridge` matches each of the four decks to a saved analysis and looks up the current position. Your receiver decodes the OSC packets. Your controller decides which decks are audible, schedules effects and sends DMX commands.

## Try it without hardware

Run the [adapter example](../../examples/djay_osc.py) from a checkout with the [saved synthetic analysis](../../tests/fixtures/demo-v1.json). This simulates decoded messages for deck 1. It opens no sockets and sends no lighting commands.

```sh
uv run python examples/djay_osc.py tests/fixtures/demo-v1.json --time 5
```

The first JSON line describes the current state. Each following line describes one upcoming transition. At normal speed the ten-second preview includes both edges of the four-beat bass break.

| File position | Energy (1–10) | What the controller can do |
| --- | --- | --- |
| 5.00 s | 4.47 | Keep the current scene and prepare a quieter one. The bass will drop out in 3.16 seconds. |
| 8.16 s | 1.00 | Reduce movement as the bass drops out. |
| 10.17 s | 4.48 | Restore movement and add a single accent when the bass returns. |

To reproduce the track from audio, follow the [CLI demo](../cli.md#try-a-complete-analysis) and pass `demo.json` in place of the fixture. The simulation requires title and artist metadata and uses the track-wide tempo as a stand-in for the live BPM.

## Read a playback update

A fresh `playback/time` message for a playing, identified deck produces a `Frame`. The command above simulates one position. A live receiver supplies successive positions so the bridge can also detect crossings.

| Field | Meaning | Lighting example |
| --- | --- | --- |
| `frame.state` | File position, energy (`level`, 1–10), relative energy and rhythmic activity (both 0–100), local BPM, key and Camelot code when known | Set base brightness from energy and movement speed from activity. |
| `frame.upcoming` | Transitions expected within the preview, limited by the active loop | Position moving heads before a rise or prepare a color change. |
| `frame.crossed` | Transition starts passed since the previous continuous position update | Fire one accent for a step or start a gradual fade for a ramp. |
| `frame.source_speed` | Estimated file seconds per real second, or `None` if unknown | At 126 live BPM and 120 file BPM, divide the remaining file seconds by 1.05 to estimate the wait. |

The first JSON line shows the state at five seconds. The next two lines describe the bass dropout at 8.16 s and recovery at 10.17 s. At normal speed the first boundary is 3.16 seconds away. Prepare a quieter scene now, then apply it when the playhead crosses that boundary.

## Connect the receiver

Keep one `DjayBridge` instance for the session. From the repository root, put saved SonicContour JSON files in `analyses/` and pass each decoded OSC address and value to `on_osc_message`. For a first run with the bundled demo, set `analysis_dir = Path("tests/fixtures")` instead. The [adapter](../../examples/djay_osc.py) lives in the checkout. If your receiver runs elsewhere, include the example module and adjust the import.

```python
from pathlib import Path
from time import monotonic

from examples.djay_osc import DjayBridge
from soniccontour import Track

analysis_dir = Path("analyses")
tracks = [Track.from_json(path.read_bytes()) for path in analysis_dir.glob("*.json")]
bridge = DjayBridge(tracks, preview_s=10.0)


def on_osc_message(address: str, value: str | float | None) -> None:
    frame = bridge.receive(address, value, monotonic())
    if frame is None:
        return

    deck = address.split("/")[2]
    print(deck, "Energy:", frame.state.level, "Relative:", frame.state.relative)
    print(deck, "Activity:", frame.state.activity, "Speed:", frame.source_speed)

    for event in frame.upcoming:
        print(deck, "Prepare:", event.start_s, event.delta)

    for event in frame.crossed:
        print(deck, "Trigger:", event.direction, event.kind, event.delta, event.duration_s)
```

Replace the print statements with your controller's handlers. **Replace the pending preview for that deck on every frame**, even when the new preview is empty. A transition can appear in many previews. Use `crossed` to trigger it once per pass.

For example, consecutive updates at 8.14 s and 8.17 s cross the step at 8.16 s. The first update previews the drop. The second triggers it and still previews the recovery. A repeated update at 8.17 s triggers nothing.

According to [Algoriddim’s OSC reference](https://help.algoriddim.com/user-manual/djay-pro-mac/settings/osc), position and meter values arrive 60 times a second while many other fields arrive only when they change. Keep the latest values per deck. A message can update the bridge without producing a frame. Your controller must also cancel pending actions on pause, unload, lost reception or a change of identity.

## Use whole-number levels

For stable lighting, import `lighting` from `soniccontour` and build the bridge
with `DjayBridge([lighting(track, hysteresis=0.2) for track in tracks])`. Each
deck then returns integer energy, relative energy and activity. The level at
a position stays the same after a loop or seek. Playback time and BPM retain
their precision. Precompute this once when loading the library.

You can also load [lighting exports](../json.md#lighting-format) directly with
`LightingTrack.model_validate_json(path.read_bytes())`. Use one representation
per song in the library so the metadata lookup has a unique match.

## Identify the playing track

Pass full OSC paths. The table shows suffixes after `/djay/turntable1/`. The other deck prefixes end in `turntable2/`, `turntable3/` and `turntable4/`.

| Suffix | How to use it |
| --- | --- |
| `song/loaded` | 1 marks a loaded deck. A value of 0 clears metadata, playback and position history. |
| `song/title`, `song/artist`, `song/duration` | Compare title, artist and duration in seconds with saved `file` fields. |
| `playback/playing` | A pause clears the prior position used for triggers. A fresh position while playing establishes the new reference. |
| `playback/time` | Query `track.at(time_s)` with the reported source seconds. Only an identified, playing deck at a valid position produces a frame. |

The song messages have no unique file path. Resolve djay text escapes such as `\123` in the receiver before matching. The adapter normalizes Unicode to NFC, folds case, trims outer whitespace and allows a duration difference of up to 0.5 s. It activates exactly one match. Missing fields, no matches or multiple matches leave the deck without analysis.

When a matched deck changes identifying metadata without an unload, the adapter discards the old values. It waits for fresh metadata and playback state. If some fields never arrive again, keep the deck inactive until a complete update. If an external library provides a reliable track ID, prefer it for distinguishing edits with identical metadata. Untagged recordings remain analyzable even though this automatic matcher cannot identify them.

## Relate the two clocks

The recording and the controller advance on different clocks. The adapter uses `playback/time` directly for the current state. The monotonic receipt time helps reject jumps and stale packets.

- `song/bpm` is the overall library estimate. Use it for a plausibility check.
- `frame.state.bpm` estimates the original recording’s tempo at the current position.
- `playback/bpm` includes local tempo changes and live speed adjustments.

For a positive live rate and an available local estimate, the adapter uses the following approximation.

```text
source_speed = playback BPM / local file BPM
preview in file seconds = preview in wall seconds × source_speed
wall seconds to transition = (start_s − playback/time) / source_speed
```

At 132 live BPM and 120 file BPM, four wall seconds cover 4.4 file seconds. At position 5.0 s the step at 8.16 s is about 2.87 wall seconds away. The step at 10.17 s falls outside this preview. **Keep the current position at 5.0 s.**

If either tempo is unavailable, the time-based preview is empty. A mistaken half-time estimate, scratching, future tempo changes or a seek can invalidate a forecast. Update it continually and compare reported position progress with elapsed time when diagnosing drift.

## Handle seeks, loops and duplicate messages

- At startup or after a seek, apply the current continuous state without replaying skipped effects. Repeating the same position produces no new crossings.
- In normal forward playback the adapter checks starts in `(previous, current]`. It treats a gap of up to 0.25 s and travel of at most the expected advance plus 0.06 s as continuous. When speed is unknown, this continuity test assumes normal playback speed. Small seeks may pass that heuristic.
- Check `loop/active` explicitly. The value in `loop/beats` can describe a future loop. For an active loop the valid range is `[loop/inTime, loop/outTime)` in source seconds. Both previews and triggers exclude events at or beyond loop-out, even when a position update lands exactly on the boundary. Missing or invalid boundaries suppress both until the adapter receives a valid range. A position outside the loop has no preview.
- When consecutive updates lie within 0.1 s of the respective loop edges and arrive within 0.25 s, the adapter recognizes a wrap. It accounts for the end of the last pass and includes any event exactly at loop-in on the new pass. Later events can trigger again. Longer gaps cause the adapter to skip catch-up effects.
- A jump into the middle of a ramp should use the current interpolated level, even though its start has already passed.

## Choose a scene for the audible mix

The adapter reports file intensity per deck. The existing controller can use these additional djay fields to decide which deck drives the lights.

| Address or suffix | Application |
| --- | --- |
| `playback/beat`, `playback/phase` | Beat number 1–4 and progress 0–1 within the beat. Detect phase wrap because an exact zero can be missed. |
| `playback/bar`, `playback/barPhase` | Bar number from 1 and progress 0–4 within a bar. Use the player grid for synchronized movement. |
| `playback/segment/type`, `playback/segment/upcomingType` | Optional context for a scene. Use detected transitions for the timing and size of intensity changes. |
| `song/key`, `playback/key` | Numeric key codes from the library and live deck. Live pitch changes can differ from the original key in the analysis. |
| `/djay/mixer/turntable1/lineFader`, `/djay/mixer/turntable1/externalLineFader` | Use the applicable channel fader to suppress accents from a closed channel. External readings need compatible mixer feedback. |
| `/djay/mixer/crossfader` | From 0 on the left through 0.5 in the center to 1 on the right. Account for deck assignments and the configured fader curve. |
| `/djay/mixer/turntable1/meter` | The dB meter is upstream of the fader and output limiter. Even a high reading can occur on a silent channel. |
| `/djay/mixer/turntable1/eq/low` | Reduce bass-driven accents when low frequencies are cut. |
| `neuralmix/bass/audibleVolume`, `neuralmix/drums/audibleVolume` | Use the audible contributions of stems when a performance changes the original arrangement. |

For a base scene, combine absolute levels weighted by estimated deck contributions. Two equally audible decks at levels 4 and 8 give a control value of 6. With all channels silent, use the idle scene. For sharp accents, prefer one dominant deck and require a clear lead before switching decks. This reduces flicker during a crossfade.

Use relative energy for variation within a track and rhythmic activity for movement density. A short change can drive a temporary accent and a persistent one a new base scene. For a ramp, multiply `rate_per_s` by the estimated playback factor to approximate the change per wall second. For a step use the signed difference `delta`.

## Rehearse before enabling output

1. Disable lighting output. Check track identity and the time origin against a known transition at normal speed and with pitch changes.
2. Seek across the transition. Verify that the new state appears immediately without replaying skipped accents.
3. Loop over a boundary and check for one trigger per pass. Pause, unload and load a different edit.
4. Play a second deck with its fader closed. Confirm that it cannot take over the scene. Simulate lost packets and verify that stale schedules are cleared.

Simulated messages cover the adapter logic. Real playback latency, decoder alignment and mixer behavior need a separate check on the target system.
