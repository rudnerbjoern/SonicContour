# Analysis methods

A track can keep playing at 120 BPM while the bass disappears for two seconds. SonicContour estimates tempo, key and intensity separately. That lets it describe the dropout and the return without inventing a change of tempo.

## From samples to features

1. Detect the format from the stream and decode mono or stereo samples to floating-point audio with SoundFile. Read bitrate and optional title and artist with SoundFile and Mutagen. Stored key, BPM and energy annotations play no role in the estimates.
2. Measure RMS across decoded samples and channels and take the largest absolute sample as the peak. Convert positive amplitudes to dBFS using `20 × log10(amplitude)`. Silence has no finite logarithmic level. A decoded sample peak can exceed 0 dBFS. Measure integrated loudness with pyloudnorm for recordings at least 0.4 seconds long and report finite results in LUFS.
3. Average the channels. If severe phase cancellation leaves less than 2% of the original mean square in the stereo downmix, use the first channel. Resample the analysis signal to 12 kHz.
4. Calculate short-time spectra in 512-sample Hann windows every 10 ms. Sum power in seven bands. Track positive spectral changes after logarithmic compression. Scale each band using its 97th percentile with a floor, combine the bands and subtract a moving background to emphasize attacks.

## Tempo

Autocorrelation measures how strongly the attack pattern repeats at a given interval. Test candidate pulse rates from 65 to just under 196 BPM. Combine evidence at the first eight multiples of the period and apply a broad preference centered on 120 BPM. Refine the period using correlation peaks over longer spans. Also examine rhythmic subdivisions up to 500 attacks per minute. A supported double-time count up to 250 BPM can appear as an alternative or be selected with a preferred range. For example, a repeating pulse at 100 BPM with strong activity at 200 and 400 can compete with a grouping at 133⅓ BPM. Local evidence for the original subdivision helps distinguish that grouping from an actual tempo change.

A repeated pattern can suggest several counting rates. To distinguish them, take the median attack spectrum across overlapping excerpts of up to 24 seconds. Compare a fast pulse with its half-time and two-thirds alternatives when they share a strong subdivision. Select the fast interpretation only with independent support at the beat itself. When the fast pulse has support, compare the recurrence of attacks in separate frequency bands after two, four, eight and sixteen fast beats. A stronger pattern over the longer intervals or a weak fast backbeat favors half-time. Short local windows check whether that subdivision persists before treating an apparent change as another way of counting. Genuine changes can still occur at these ratios.

Tempo quality is 2.5 times the winning weighted score divided by the sum of its weights, capped at 1. It describes periodicity, not confidence in one counting rate. The optional BPM range prefers a candidate already under consideration. A fixed BPM supplies the reported tempo for the whole track. The signal can still inform the length of the energy window. If global evidence is insufficient in automatic mode, report unknown tempo and use 0.5 seconds per analysis unit. This fallback does not imply a measured tempo of 120 BPM.

For a regular train of clicks or kicks, estimate stable rates directly from intervals between strong attacks. Otherwise repeat the periodicity estimate in local windows every half second. Check apparent half or double tempo against the reference pulse before evaluating changes. Weak local evidence can trigger fixed-duration windows in parts of a track.

Require the configured minimum duration for both the opening tempo and a new tempo. Place a confirmed change at the first qualifying observation. A sustained return to a previous baseline can close an excursion symmetrically. For example, 120 to 126 BPM is +5%, while 126 back to 120 is about −4.76%. With confirmed sections, the average is duration-weighted. Without sections, the result uses a single representative pulse estimate.

### Continuous tempo motion

For recordings of at least 30 seconds with a detected pulse and no fixed BPM, look for a gradual acceleration or slowdown. Use six-second Hann windows on attack strength, advanced one second at a time. Start from the longest candidate section and look for the clearest repeating beat, eighths or sixteenths. Follow that subdivision in both directions. Limit movement to about 4% per second, reinforce the second and third harmonics and smooth the rates with a five-sample median.

Require movement over at least 15 seconds or `tempo_seconds`, whichever is longer, with a total change of at least `tempo_percent`. Require rhythmic support through at least 80% of the interval and progress in each third. These checks help reject isolated jumps. Replace step estimates inside a qualifying ramp with the sampled rates. Retain confirmed steps away from ramp edges. Hold the adjacent rate across an opening or tail without further evidence.

The longest remaining stable section supplies the main BPM. Integrate the sampled ramps and constant sections over source time to compute the average. Without a ramp the existing representative BPM supplies both values. Subdivisions can be ambiguous and quiet passages can obscure the ends of a ramp. Use the local estimates for following motion. They do not locate individual beats.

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

A nearly flat recording stays near the center. A relative level of 90 means the passage is intense for this track. Use the absolute level to compare different recordings.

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
