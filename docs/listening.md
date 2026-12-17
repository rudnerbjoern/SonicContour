# Listening room

Use the browser to audition energy changes and compare them with your own marks.
Start in the project root after [setting up the environment](../README.md#try-it-locally).

```sh
uv run --locked python -m examples.listen
```

Keep the terminal open. The command prints a loopback URL and opens the default
browser. Use `--no-browser` to open the URL yourself or `--port 8765` to choose
a local port. Stop the server with Ctrl+C. This optional example ships in the
source archive. It requires a checkout or extracted source and a browser with
MP3 support.

## Try the demo

1. Press **Play**. The top waveform shows the audio and the green curve shows
   energy on a 1–10 scale. The vertical white line follows playback.
2. Select **Listen** beside the first detected step. With the default three-second
   pre-roll, playback starts near 5.16 s. Listen for the bass to disappear at
   8.17 s and return two seconds later. The demo has a constant tempo of 120 BPM.
3. Click a time to jump directly to a change. Drag across the timeline to seek.
   Use **+** and **−** to zoom around the playhead. The previous and next buttons
   follow your annotations in **My marks**, long movements in **Trends** and detected events elsewhere.
4. Toggle **Detected changes** to hide the event flags. Green flags indicate rises,
   coral flags indicate falls and gold flags show your marks. Shading spans ramps.
5. Turn on **Light preview** for a simple illustration of how the current level
   could drive beam width, brightness and color. The preview sends no DMX commands.

## Listen to long changes

Open a recording with a gradual buildup and select **Trends**. The list combines long energy changes and tempo ramps in source-time order. Green and coral bars above the energy plot mark rises and falls. White curves over the waveform show tempo motion, scaled independently for each ramp. Check the BPM values in the list to compare their ranges.

Select a timestamp to jump to the beginning or **Listen** to hear the lead-in. Compare the live BPM with the energy level as the track plays. The **Main BPM** summary stays fixed during a ramp. **Detected** still lists the individual energy changes. Blind listening hides trends and disables the tab.

## Check the tempo

By default, the BPM summary shows the detected tempo. When the analyzer finds
other plausible estimates, it lists them below the main value. To try a known
tempo, enter a number from 30 to 300 in **Fixed BPM** and press **Reanalyze**.
Decimals are allowed. The summary labels your value as fixed. This uses one
tempo for the whole recording, including the beat-based duration thresholds,
and keeps your position and marks. Clear the field and press **Reanalyze**
to restore automatic detection. Loading a new track also resets this field.

To compare counting rates, try 100 and 200 on the same recording. The short
energy window is 0.6 seconds in either case. A two-beat minimum lasts 1.2 seconds
at 100 BPM and 0.6 seconds at 200 BPM, so some short events may appear only at
the faster count.

## Choose the energy display

**Lighting levels** is the default. The green staircase shows the held integer
level from 1 to 10. The global level, current level, event endpoints and changes
use integers too. The global level summarizes the entire recording, so it can
differ from the current level. **Detailed analysis** shows the continuous curve
and fractional values. Switching views keeps the position and listening marks.

Set **Lighting hysteresis** and click **Reanalyze**. At the default 0.2, level 6
rises to 7 at 6.7 and level 7 falls to 6 at 6.3. Set 0 for ordinary rounding.
The screen accepts 0 to 0.49 in 0.01 increments. The light preview uses the
integer levels in either view. **Save lighting** exports the applied settings
and [lighting timeline](json.md#lighting-format). **Save analysis** always
exports the full analysis.

The event list, preview and comparison follow the selected view. A transition
with no change of stage is omitted from the lighting list. Use **Detailed
analysis** when scoring the detector itself.

## Review a recording

Enable **Blind listening** before dropping an MP3 or choosing **Open MP3**.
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
of the MP3, so use the same file, including its tags. Save before closing the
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
analysis at a time. The browser sends the selected MP3 to that local process.
It analyzes a temporary copy and removes it after processing. The source stays
unchanged. No external service receives the audio. The upload limit is 100 MiB.
Long recordings also need enough memory for decoded samples. Saved analyses
can contain titles, artists and filenames. Keep downloads outside the repository.

Browser decoding, audio output latency and human reaction time can shift marks.
Pause, zoom and refine a boundary before judging small errors. The comparison
is a listening aid. A real lighting setup also needs a [live timing check](integrations/djay-osc.md#rehearse-before-enabling-output).
