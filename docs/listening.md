# Listening room

Open an audio file to check BPM, key and energy in your browser. The room starts in
**Detailed analysis**. Use **Save summary** for the [eight catalog fields](json.md#track-summary)
or **Save analysis** for the full recording timeline. Both downloads leave
the recording untouched.
Start in the project root after [setting up the environment](../README.md#try-it-locally).

```sh
uv run --locked python -m examples.listen
```

Keep the terminal open. The command prints a loopback URL and opens the default
browser. Use `--no-browser` to open the URL yourself or `--port 8765` to choose
a local port. Stop the server with Ctrl+C. This optional example ships in the
source archive. It requires a checkout or extracted source and a browser with
audio playback. Choose **Open audio** or drop a mono or stereo MP3, WAV,
FLAC, AIFF or Ogg Vorbis file. If the browser cannot decode it, the room
sends the original to the same loopback server again for a temporary
16-bit PCM WAV preview. Analysis, timing and file identity use the original.

For a [blind comparison of energy estimates](calibration.md), enable **A/B review**
on the demo before opening a fresh recording. Both previews play the same audio.
The comparison varies the local curve and global energy while leaving the
normalized sorting score unchanged. Save those ratings separately from marks.

## Compare CPU and CUDA

With a [CUDA 13 compatible NVIDIA driver](performance.md#nvidia-cuda), run

```sh
uv run --locked --extra cuda python -m examples.listen
```

The room opens on **Auto** and uses CPU while CUDA warms up in the background.
Once **CUDA ready** appears, Auto uses CUDA on the next analysis and retries
on CPU if the GPU fails. Choose **CUDA** to require GPU acceleration. Choose
**CPU** to switch back. The room preserves your playback position and marks.
If CUDA is unavailable, you can still use the CPU. Stop the server with
Ctrl+C to release the GPU resources.

Select **Compare CPU & CUDA** to run two fresh analyses with the same
settings. The bars show elapsed seconds, with shorter bars indicating less
time. The CPU runs first. Both timings include the content check, decoding,
waveform calculation and analysis. They exclude upload, GPU warm-up and
browser rendering. Other GPU operations may still need initialization for a
new recording. One pair of timings illustrates the current workload. Repeat
the comparison across several tracks before drawing performance conclusions.

The selected device determines which result stays on screen. **Reanalyze**
can reuse features on that device when you adjust thresholds. The room
labels these quicker runs separately. Device controls are disabled during
an A/B review. Exported track and summary JSON remain unchanged.

## Try the demo

The room opens with **Neon Tides**, a 60-second house track at 128 BPM.
Select **Load demo** to return to it after opening your own recording. The local
server synthesizes the track once per session. The arrangement starts with
an intro, then a chorus at 7.5 s, a build-up at 22.5 s, a drop at 37.5 s
and an outro at 52.5 s. SonicContour detects energy changes from the audio
independently of these section times.

1. Press **Play**. The top waveform shows the audio and the green curve shows
   energy on a 1–10 scale. The vertical white line follows playback.
2. Select **Listen** beside the rise at **37.50 s**. With the default three-second
   pre-roll, playback starts near 34.50 s. Listen for the brief break at the end
   of the build-up and the kick and bass coming back together.
3. Click a time to jump directly to a change. Drag across the timeline to seek.
   Use **+** and **−** to zoom around the playhead. The previous and next buttons
   follow your annotations in **My marks**, long movements in **Trends** and detected events elsewhere.
4. Toggle **Detected changes** to hide the event flags. Green flags indicate rises,
   coral flags indicate falls and gold flags show your marks. Shading spans ramps.
5. Turn on **Light preview** above the waveform. The virtual stage opens
   below the player. Replay the drop and watch the stage respond to the fall
   near **36.52 s** and the rise at **37.50 s**. Compare the energy during the
   drop with the quieter outro.

## Virtual stage

Open an audio file and enable **Light preview**. Pause on a change or drag the
playhead back to repeat a passage. The stage always follows the source
position, even during a passage loop. In A/B review it follows the selected
preview after you lock your ratings. Blind listening hides the stage.

| Group | What to look for |
| --- | --- |
| PARs | The overhead wash opens and brightens with the local lighting level. A brief one-level return can leave it unchanged. |
| LED bars | The row across the back follows rhythmic activity. Compare a sustained note and a drum pattern at the same energy. |
| Moving heads | Four floor beams fan out on a build and narrow as energy falls. Their travel follows activity. |
| Mirror-ball spots | **Auto** favors sustained quiet scenes. Use **On** for a disco passage at any level or **Off** to remove the reflections. |
| Strobes | Two panels hold the color of each strong step for one second, then fade over 0.6 seconds. Pause on the cue to inspect it. |

Beside each switch, a percentage shows the current preview control.
Read the values as wash spread for PARs, rhythmic activity for LED bars,
motion intensity for moving heads, accent strength for strobes and spot
intensity for the mirror ball. Hover over a value for its meaning. Arrows
mark rising and falling accents. Disabled groups show 0%. The mirror-ball
value follows the selected override. These are relative preview values,
independent of any DMX channel numbering.

Uncheck a group to isolate the others. The stage header names the palette,
current movement and rhythmic activity. **Hold** keeps the scene while the
pattern can still move. **Build** and **Ease** follow energy ramps and trends.
**Rise** and **Fall** take priority on detected steps of at least two levels.
Even within one palette, a fall pulls the wash and LED bars inward and a
rise opens them across the stage. A build spreads the beams progressively.
The header shows the detected endpoints, for example **Build 5 → 7**.
Activity sets a continuous animation speed. It does not identify individual
beats. The browser's reduced-motion preference freezes the chase and pan.

To try the [electronic preset](integrations/lighting-presets-v1.md), use the
default detection settings with **Lighting hysteresis** at **0.30** and
select **Reanalyze**. Compare **0.20** for more response or **0.35** for
steadier levels. The preview leaves the applied settings alone.

The [stage design](integrations/lighting-plan-v1.md) runs locally and uses
the lighting timeline in either display mode. Fixture switches affect only
this view. Both JSON exports keep their existing formats. The preview has
no DMX or OSC output.

## Listen to long changes

Open a recording with a gradual buildup and select **Trends**. The list combines long energy changes and tempo ramps in source-time order. Green and coral bars above the energy plot mark rises and falls. White curves over the waveform show tempo motion, scaled independently for each ramp. Check the BPM values in the list to compare their ranges.

Select a timestamp to jump to the beginning or **Listen** to hear the lead-in. Compare the live BPM with the energy level as the track plays. The **Main BPM** summary stays fixed during a ramp. **Detected** still lists the individual energy changes. Blind listening hides trends and disables the tab.

## Check the tempo

**Main BPM** shows the catalog tempo. On a track with tempo changes, it
comes from the longest stable section. Compare it with the live BPM during
a short change or a gradual slowdown. The main value stays fixed as you
seek. Other plausible counting rates appear below it when available.

To try a known tempo, enter a number from 30 to 300 in **Fixed BPM** and
press **Reanalyze**.
Decimals are allowed. The summary labels your value as fixed. This uses one
tempo for the whole recording, including the beat-based duration thresholds,
and keeps your position and marks. Clear the field and press **Reanalyze**
to restore automatic detection. Loading a new track also resets this field.

To compare counting rates, try 100 and 200 on the same recording. The short
energy window is 0.6 seconds in either case. A two-beat minimum lasts 1.2 seconds
at 100 BPM and 0.6 seconds at 200 BPM, so some short events may appear only at
the faster count.

## Choose the energy display

**Peak** shows the average intensity of the strongest 15 seconds or the
entire recording if shorter. Select the time range to jump to the beginning
of the passage. This preserves the current play or pause state. Blind
listening and A/B reviews hide the value and the jump button.

**Track energy** shows the original global value. **Normalized** shows the
[loudness-compensated score](algorithms.md#sorting-by-energy) for comparing
recordings. It has no effect on the light preview. Both values use whole
numbers in the lighting view and two decimal places in the detailed view.
The sorting score stays hidden during blind listening and A/B reviews.

Select **Lighting levels** to switch to the optional lighting view.
The green staircase shows the held integer
level from 1 to 10. The global level, current level, event endpoints and changes
use integers too. The global level summarizes the entire recording, so it can
differ from the current level. **Detailed analysis** shows the continuous curve
and fractional values. Switching views keeps the position and listening marks.

**Lighting levels** and **Light preview** reveal the lighting controls.
The first request reuses the loaded analysis. The optional **A/B review**
also requests these levels to compare lighting timing. To adjust the
response, set **Lighting hysteresis** and click **Reanalyze**. At the default 0.2, level 6
rises to 7 at 6.7 and level 7 falls to 6 at 6.3. Set 0 for ordinary rounding.
The screen accepts 0 to 0.49 in 0.01 increments. The light preview uses the
integer levels in either view. **Save lighting** exports the applied settings
and [lighting timeline](json.md#lighting-format). **Save analysis** always
exports the full analysis.

The event list, audio preview and comparison follow the selected view. A transition
with no change of stage is omitted from the lighting list. Use **Detailed
analysis** when scoring the detector itself.

## Review a recording

Enable **Blind listening** before dropping a file or choosing **Open audio**.
The app hides the estimates, event list, comparison and light preview. It keeps
the waveform and your annotations visible.

| Control | Action |
| --- | --- |
| Space | Play or pause when the keyboard focus is on the page |
| Left / right arrow | Seek by one second |
| Shift + left / right arrow | Seek by 0.05 s |
| M | Mark an abrupt change at the playhead |
| R | Start a ramp, then press again at its end |
| Escape | Cancel an unfinished ramp |

Use **My marks** to correct times in seconds or remove a mark. **Save marks**
downloads a separate `.marks.json` file. **Load marks** checks the SHA-256 digest
of the recording, so use the same file, including its tags. Save before closing the
page or switching tracks. The browser does not automatically persist marks.

Turn off blind listening to compare. For each shape, the tool pairs the closest
times first and uses each detection once. A positive timing error means the
estimate is late. The target is ±0.25 s for a step and ±1.00 s for **each** ramp
boundary. For ramps the larger absolute error determines the match. Errors up to
twice the tolerance are shown as off target. More distant candidates remain
unpaired. An unpaired mark counts as missed and an unpaired detection as extra.
Review nearby events by ear, especially when working with an incomplete set of
marks. The counts describe the entire recording.

## Tune the detector

Start with the [lighting presets](integrations/lighting-presets-v1.md) to
compare three switching margins at the same musical cues.

Hover over a setting label, focus its **i** button with Tab or tap it to see
what lower and higher values do. Press Escape to close the hint. The five
hints cover fixed BPM, minimum change, minimum beats, persistence and lighting
hysteresis.

Change the minimum level difference, minimum hold in beats or persistence
threshold, then select **Reanalyze**. Playback pauses while the app processes
the same audio. The playhead and your marks stay in place. The elapsed time
includes the content check, analysis and initial waveform calculation. It excludes
file transfer and browser rendering. The server keeps the latest feature snapshot
and waveform in memory until another track replaces them or the server stops.
For the same upload, changing energy thresholds reuses these measurements.
**Save analysis** downloads the [standard analysis JSON](json.md) without
listening marks. Keep tuning and evaluation tracks separate.

## Local files and timing

Use the server on your own computer. It binds to `127.0.0.1` and accepts one
analysis at a time. The browser sends the selected file to that local process.
It analyzes a temporary copy and removes it after processing. The source stays
unchanged. No external service receives the audio. The upload limit is 100 MiB.
Long recordings also need enough memory for decoded samples. Saved analyses
can contain titles, artists and filenames. Keep downloads outside the repository.

Browser decoding, audio output latency and human reaction time can shift marks.
Pause, zoom and refine a boundary before judging small errors. The comparison
is a listening aid. A real lighting setup also needs a [live timing check](integrations/djay-osc.md#rehearse-before-enabling-output).
