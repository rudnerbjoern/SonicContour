# Analysis methods

A track can keep playing at 120 BPM while the bass disappears for two seconds. SonicContour estimates tempo, key and intensity separately. That lets it describe the dropout and the return without inventing a change of tempo.

## From samples to features

1. Detect the format from the stream and decode mono or stereo samples to floating-point audio with SoundFile. Read bitrate and optional title and artist with SoundFile and Mutagen. Stored key, BPM and energy annotations play no role in the estimates.
2. Measure RMS across decoded samples and channels and take the largest absolute sample as the peak. Convert positive amplitudes to dBFS using `20 × log10(amplitude)`. Silence has no finite logarithmic level. A decoded sample peak can exceed 0 dBFS. Measure integrated loudness with pyloudnorm for recordings at least 0.4 seconds long and report finite results in LUFS.
3. Average the channels. If severe phase cancellation leaves less than 2% of the original mean square in the stereo downmix, use the first channel. Resample the analysis signal to 12 kHz.
4. Calculate short-time spectra in 512-sample Hann windows every 10 ms. Sum power in seven bands. Track positive spectral changes after logarithmic compression. Scale each band using its 97th percentile with a floor, combine the bands and subtract a moving background to emphasize attacks.

## Tempo

Autocorrelation measures how strongly the attack pattern repeats at a given interval. Test candidate pulse rates from 65 to just under 196 BPM. Combine evidence at the first eight multiples of the period and apply a broad preference centered on 120 BPM. Refine the period using correlation peaks over longer spans. Also examine rhythmic subdivisions up to 500 attacks per minute. Alternative counts can span 30–300 BPM. The optional preferred range remains within 65–250 BPM. For example, a repeating pulse at 100 BPM with strong activity at 200 and 400 can compete with a grouping at 133⅓ BPM. Local evidence for the original subdivision helps distinguish that grouping from an actual tempo change.

A repeated pattern can suggest several counting rates. To distinguish them, take the median attack spectrum across overlapping excerpts of up to 24 seconds. A shared subdivision can refine an existing fast pulse but does not by itself justify doubling or halving the autocorrelation estimate. For example, 360 attacks per minute fit both eighth notes at 180 BPM and sixteenth notes at 90 BPM.

When autocorrelation instead groups every three attacks, check for independent support for the two-attack beat. If compression obscures the accents, check the original band power for the same dominant subdivision and a distinct beat peak. With sufficient evidence, compare the recurrence of attacks in separate frequency bands after two, four, eight and sixteen fast beats. A stronger pattern over the longer intervals or a weak fast backbeat favors half-time. Short local windows check whether the subdivision persists before treating an apparent change as another way of counting.

### Isolated pulses and tempo changes

For isolated clicks or kicks, fit the attack times against the beat number. Try broadband onsets first, then increases in log power below roughly 305 Hz. Each run needs at least four intervals. Split it when no single period fits the accumulated times within 12.5 ms of the first attack. Fit each slope separately, leaving out the interval across the edit. The resulting rates can range from 30 to 300 BPM. Check quiet broadband attacks before accepting an octave jump. A repeating offbeat may indicate a change of accent instead. Discard a preferred count if it would rescale a verified octave change or take a fitted rate outside the supported range.

Across a break, a regular pulse can still be recovered if at least three quarters of the gaps agree and the other gaps fit integer beat counts. The cumulative timing error must stay within 15 ms. For less regular material, use the strong-attack interval estimate or repeat the autocorrelation estimate in local windows every half second. Compare possible octave shifts with the global pulse before assessing a change. Weak local evidence can trigger fixed-duration analysis windows.

Automatic step detection requires a 2.5% change sustained for three seconds when a sequence of fitted pulses supports it. Other estimates require 5% for eight seconds. Set `tempo_percent` and `tempo_seconds` independently to override these thresholds. Require the minimum duration on both sides, then place the change at the first qualifying observation. A sustained return closes an excursion symmetrically. A rise from 120 to 126 BPM is 5%, while the return is about 4.76%.

### Evidence and ambiguity

The starting periodicity score is 2.5 times the winning weighted score divided by the sum of its weights, capped at 1. For a locally analyzed track, multiply by 0.5 plus half the fraction of observations within 4% of the representative average. A positive correlation at half a beat discounts the result by up to a further 30%. A high value can still accompany a wrong counting rate. Compare the alternatives when choosing between half and double time.

If broadband periodicity is too weak on a recording of at least ten seconds, retry the global search on positive log-power changes above the two lowest bands. This avoids treating low-frequency drift as evidence. This fallback uses the global score alone. With insufficient evidence, report unknown tempo and use 0.5 seconds per analysis unit. A fixed BPM overrides detection and has zero measured quality.

### Continuous tempo motion

For recordings of at least 20 seconds with a detected pulse and no fixed BPM, look for a gradual acceleration or slowdown. Without a section anchor, require quality of at least 0.16. Use six-second Hann windows on attack strength, advanced one second at a time. Follow the strongest beat, eighths or sixteenths from a stable region in both directions. Limit movement to about 4% per second, reinforce the second and third harmonics and interpolate interior spectral peaks with a parabola. Smooth the rates with a five-sample median.

Require movement over at least ten seconds or `tempo_seconds`, whichever is longer, with at least 5% total change unless `tempo_percent` is set. Require support through at least 80% of the interval and progress in each third. Runs shorter than 15 seconds need stronger harmonic evidence and a more consistent slope. Check the first third for a slow onset and trim flat padding introduced by centered windows. Recheck support after adjusting the edges. Replace steps inside a qualifying ramp with the sampled rates. Retain confirmed steps away from ramp edges and hold the adjacent rate across an opening or tail without further evidence.

The longest stable section supplies the main BPM, even on tracks with only abrupt changes. Ties favor the earliest section. Integrate the sampled ramps and constant sections over source time to compute the average. A single representative rate supplies both fields when there are no sections. These local estimates do not locate individual beats.

For background on timing evidence, see [Dixon on inter-onset intervals](https://webspace.eecs.qmul.ac.uk/s.e.dixon/pub/2002/icmc.pdf) and [Grosche on local pulse estimation](https://audiolabs-erlangen.de/content/05_fau/professor/00_mueller/01_group/2012_GroschePeter_MusicSignalProcessing_PhD-Thesis.pdf).

### Check tempo estimates against annotations

Compare `track.summary().bpm` with an independent steady pulse in BPM.
Report the tolerance and count unknown estimates separately. A half-time
or double-time match can explain an error without being an exact match.
For changing tempo, compare `track.at(time_s).bpm` at known source times
and score step times and ramp endpoints in seconds. See the [evaluation
methods](tempo-benchmark.md#reading-the-scores) for the full metrics.

## Musical key

Estimate spectral peaks five times per second using longer windows. Map the peaks to a logarithmic pitch scale relative to A4 at 440 Hz, estimate the recording's tuning offset and fold the corrected peaks into twelve pitch classes. Compute a separate bass profile between 42 and 185 Hz.

Compare the normalized profiles with major and minor templates in all twelve keys. The bass term has weight 0.18. Divide the resulting score by 1.18 and clamp to 0–1 to obtain key quality. Include up to two plausible alternatives. A strong match to a related key is possible, especially with ambiguous harmony.

For sections, score overlapping 20-second windows at two-second intervals. Dynamic programming rewards retaining the same key between observations and includes evidence from the whole track. This discourages assigning a new key to every chord. If no single key explains the whole track, strongly supported sections can still appear.

**Interpreting quality.** Both tempo and key scores describe evidence for a model. Neither score is a calibrated probability. The scores use different scales internally and should be interpreted separately.

## Energy

SonicContour combines the following signals over several window lengths.

- Mean spectral power and variation in amplitude.
- Relative sub-bass, bass and high-frequency power.
- Positive changes in low-band power as a proxy for kick attacks.
- Spectral attacks and the spread of energy over pitch classes.

The same level mapping applies across tracks. Mastering level and frequency balance can therefore influence intensity. Rhythmic activity combines spectral flux and low-frequency attacks, scaled to 0–100. The activity trace blends the short estimate (55%) with a window four times as long (45%).

The short window usually spans one beat. For a single tempo above 195 BPM, group two beats per window. For other fixed or preferred tempos, compare with the pulse supported by the audio. If the chosen count is close to half or double that pulse, use half or two beats per window respectively. A recording with confirmed tempo changes keeps one local beat per window. Unmetered passages keep the fixed 0.5-second fallback.

For example, one beat at 100 BPM and two beats at 200 BPM both give a 0.6-second window. This keeps the contour and candidate timing stable. The minimum effect duration and persistence still count reported beats. With the default two-beat minimum, a 0.9-second dip can qualify at 200 BPM and be too short at 100 BPM.

The overview combines short-window energy (78%) and long-window energy (22%). The global level uses the 60th percentile of long-window energy. The minimum, maximum and relative scaling parameters come from the detailed local contour before sampling the overview.

The detector, event filters and relative scale use the original contour. After detection, convert absolute values with a fixed curve. Levels through 6 stay unchanged. Above 6 each additional unit adds 1.7 output levels, capped at 10. For example, 8 becomes 9.4. This expands the strongest passages without forcing every track to reach the maximum. Recompute event deltas and ramp rates from the displayed endpoints. When both endpoints saturate, the detailed event keeps its musical direction and time with a zero displayed delta. The lighting export omits changes that leave the integer stage unchanged.

For the relative scale, let `low` and `high` be the 5th and 95th percentiles. Use their midpoint as the center and at least three absolute levels as the span.

```text
center   = (low + high) / 2
span     = max(3, high - low)
relative = clamp(50 + 100 × (level - center) / span, 0, 100)
```

A nearly flat recording stays near the center. A relative level of 90 means the passage is intense for this track. Use the absolute level for the original intensity at a position. For catalog comparisons across different mastering levels use the [normalized score](#sorting-by-energy).

### Long energy trends

Take the median calibrated level in each complete second and apply a seven-second median filter. Compare levels four seconds apart. Look for movement exceeding 0.07 levels in the same direction, bridging gaps of up to three seconds. Require at least 20 seconds of distributed movement and a net change of at least two levels. Reject strong reversals and isolated jumps. Record the smoothed endpoints at the centers of the corresponding seconds.

Trends summarize a sustained direction. A short change can occur inside one. The trend pass leaves the original levels, transition times and lighting stages intact. Changing `interval_s` only changes the overview resolution.

### Peak energy

`energy.peak_level` measures the strongest sustained passage. Average the
calibrated local levels over 15 seconds, moving the window every 10 ms.
Select the highest mean before rounding it to three decimal places. For
equal means, keep the first passage. The start is inclusive and the end
exclusive, both in source seconds. Shorter recordings use every frame
starting before the end of the recording.

A single second at level 10 surrounded by level 1 can raise the mean by
at most 0.6 levels. A continuous 15-second drop can fill the window.
A longer window gives more weight to extended plateaus. This choice is
a practical compromise for browsing music.

The score uses the same local contour as the trend analysis. It is
independent of the exported overview interval, event thresholds and
loudness compensation. `energy.maximum` describes a single peak on that
contour. `file.peak_dbfs` measures the largest decoded audio sample.

### Sorting by energy

`energy.normalized_level` is a second track-wide estimate on the 1–10 scale.
It reduces the effect of mastering level when comparing recordings. Every
analysis uses the same fixed reference, including batch and cached analyses.

```text
offset_db = 0.35 × (−8.742 − integrated_lufs)
```

Add this offset to the absolute loudness term in each long window before
scoring and clipping. A recording 5 LU below the reference receives +1.75 dB
in that term. Leave silent windows at the floor. If integrated loudness is
unavailable, use zero correction. Apply the same 60th percentile and output
curve as for `global_level`. The two scores can differ even after rounding.

The correction affects only the sorting score. Local minima, maxima and
lighting describe the source as recorded. A quiet recording can therefore
have a sorting score above its local peak. The audio and playback volume
are unchanged.

## Transition detection

1. Compare mean levels on either side of each candidate time on the smoothed short-window contour. Combine contrasts across 1, 4, 8, 16 and 32 short windows with weights 0.32, 0.30, 0.19, 0.12 and 0.07 respectively.
2. Search rises and falls separately. Estimate local levels on both sides and use the 10% and 90% crossings to estimate the full span of a gradual change. Check the fit against a ramp.
3. Check an 80 ms contour for short fades that beat averaging could hide. Inspect bass power for sharp cuts. For step timing, compare raw band power across 60 ms near the candidate.
4. Check for stable levels on both sides and measure how long the new level lasts in local beats. The effect ends when a reversal crosses the midpoint between the two levels, even if the reversal is too small to report on its own. Otherwise it lasts to the decoded end of the recording. Apply the beat thresholds to this duration without rounding to whole beats.
5. Apply event thresholds and record shape and persistence separately. Sample the overview independently of these filters.

The 10 ms frame spacing describes the computation grid. Timing accuracy depends on the music. Dense percussion, overlapping instruments and gradual texture changes can produce ambiguous boundaries. Report missed and extra events alongside timing errors, and score both ends of a ramp separately. See [Review a recording](listening.md#review-a-recording).
