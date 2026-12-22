// SPDX-License-Identifier: GPL-3.0-only
"use strict";

const $ = id => document.getElementById(id);
const audio = $("audio");
const canvas = $("plot");
const ctx = canvas.getContext("2d");
const mint = "#78ebc5", gold = "#ffc573", coral = "#ff9185";
const clamp = (x, a, b) => Math.min(b, Math.max(a, x));
const signed = x => (x > 0 ? "+" : "") + x.toFixed(2);
const blind = () => $("blind").checked;
const duration = () => result.track.file.duration_s;
const position = () => clamp(audio.currentTime, 0, duration());
const wantsLighting = () => $("display").value === "lighting" || $("lights").checked;
const lightingView = () => $("display").value === "lighting" && Boolean(result?.lighting);
const energy = () => lightingView() ? result.lighting.energy : result.track.energy;
const changes = () => energy().changes;
const trends = () => [...energy().trends, ...result.track.bpm.ramps].sort((a, b) => a.start_s - b.start_s);

function tempoAt(t) {
  const tempo = result.track.bpm;
  const ramp = tempo.ramps.find(r => r.start_s <= t && t <= r.end_s);
  if (!ramp) return tempo.changes.find(s => s.start_s <= t && t < s.end_s)?.bpm
    ?? tempo.changes.at(-1)?.bpm ?? tempo.average;
  const pts = ramp.points;
  const i = pts.findIndex(p => p.time >= t);
  if (i <= 0) return pts[0].bpm;
  const a = pts[i - 1], b = pts[i];
  return a.bpm + (b.bpm - a.bpm) * (t - a.time) / (b.time - a.time);
}
const showLevel = n => lightingView() ? String(n) : n.toFixed(2);
const showDelta = n => (n > 0 ? "+" : "") + showLevel(n);

let result, source, busy = false, dirty = false;
let cudaReady = false;
let marks = [], rampStart = null, tab = "detected";
let zoom = 1, left = 0, frame = 0, scrubbing = false;

function clock(t) {
  const ticks = Math.round(t * 100);
  return Math.floor(ticks / 6000) + ":" + String(Math.floor(ticks / 100) % 60).padStart(2, "0")
    + "." + String(ticks % 100).padStart(2, "0");
}

function notify(message) {
  $("status").textContent = message;
  if (message) $("status").scrollIntoView({block: "nearest"});
}

function setBusy(value) {
  busy = value;
  updateDeviceControls();
  for (const id of ["open", "demo", "run", "import", "ramp"]) $(id).disabled = busy;
  $("step").disabled = busy || rampStart !== null;
  for (const input of $("tune").querySelectorAll("input")) input.disabled = busy;
  $("hysteresis").disabled = busy || !wantsLighting();
  $("workspace").inert = busy;
}

function updateDeviceControls() {
  $("device").disabled = busy || review.active;
  $("benchmark").disabled = busy || review.active || !cudaReady || !source;
}

async function checkDevice() {
  try {
    const response = await fetch("/device");
    if (!response.ok) throw new Error();
    const info = await response.json();
    if (info.status === "warming") {
      $("gpuStatus").textContent = "Warming up CUDA…";
      setTimeout(checkDevice, 750);
      return;
    }
    cudaReady = info.status === "ready";
    $("gpuStatus").textContent = cudaReady ? info.name + " · CUDA ready" : "CUDA unavailable · CPU ready";
    $("gpuStatus").classList.toggle("ready", cudaReady);
    $("cudaOption").disabled = !cudaReady;
    updateDeviceControls();
  } catch {
    $("gpuStatus").textContent = "Could not check CUDA availability";
  }
}

function showDevice(data) {
  $("activeDevice").textContent = data.device.toUpperCase()
    + (data.reused ? " features reused · " : " analysis · ") + data.seconds.toFixed(3) + " s";
  $("timings").hidden = !data.benchmark;
  if (!data.benchmark) return;
  const longest = Math.max(data.benchmark.cpu, data.benchmark.cuda, .001);
  for (const device of ["cpu", "cuda"]) {
    const seconds = data.benchmark[device];
    $(device + "Time").textContent = seconds.toFixed(3) + " s";
    $(device + "Bar").style.width = (100 * seconds / longest) + "%";
  }
}

function attachLighting(data, lighting) {
  lighting.file.name = data.track.file.name;
  data.lighting = lighting;
  data.stages = lighting.energy.flow.map(p => [p.time, p.level]);
}

// Request the held timeline once, without uploading or decoding the recording again.
async function ensureLighting() {
  if (result.lighting) return true;
  if (busy) return false;
  setBusy(true);
  try {
    const response = await fetch("/lighting", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({digest: result.digest, device: result.device, settings: result.track.settings, hysteresis: .2})
    });
    if (!response.ok) throw new Error();
    attachLighting(result, await response.json());
    notify("");
    return true;
  } catch {
    notify("Could not load lighting. Reanalyze the recording and try again.");
    return false;
  } finally {
    setBusy(false);
  }
}

async function changeView() {
  if (wantsLighting() && !await ensureLighting()) {
    $("display").value = "analysis";
    $("lights").checked = false;
  }
  refresh();
}

async function load(file, reanalyze = false, benchmark = false) {
  if (busy || (reanalyze && review.active)) return;
  if (!reanalyze && (dirty || rampStart !== null || review.unsaved)
      && !confirm("Discard unsaved marks or review and open another track?")) return;
  if (file && (!file.size || file.size > 100 * 1024 ** 2)) {
    notify("Choose a non-empty audio file up to 100 MiB.");
    return;
  }
  if (!$("tune").reportValidity()) return;
  const settings = new URLSearchParams(new FormData($("tune")));
  settings.set("device", $("device").value);
  if (benchmark) settings.set("benchmark", "1");
  // The optional A/B review scores lighting timing as well as track energy.
  if (review.active && !wantsLighting()) settings.set("hysteresis", "0.2");
  // A fixed tempo is specific to one recording.
  if (!reanalyze || !settings.get("bpm")) settings.delete("bpm");
  if (+settings.get("persistent_beats") < +settings.get("min_beats")) {
    notify("Persistent beats must be at least the minimum number of beats.");
    return;
  }
  audio.pause();
  setBusy(true);
  notify(benchmark ? "Comparing CPU and CUDA on the same recording…" :
    "Analyzing locally… You can resume listening when the analysis is ready.");
  try {
    if (!file) {
      const demo = await fetch("/demo.mp3");
      if (!demo.ok) throw new Error("Could not generate the demo. Try opening an audio file.");
      file = new File([await demo.blob()], "Neon Tides.mp3", {type: "audio/mpeg"});
    }
    const response = await fetch("/analyze?" + settings, {
      method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file
    });
    if (!response.ok) {
      const message = await response.text();
      throw new Error(message.startsWith("<") ? "Local analysis failed. Check the terminal." : message);
    }
    const data = await response.json();
    data.track.file.name = file.name;
    if (data.lighting) attachLighting(data, data.lighting);
    if (!wantsLighting()) $("hysteresis").value = "0.2";
    if (!reanalyze) {
      if (audio.src) URL.revokeObjectURL(audio.src);
      source = file;
      $("fixedBpm").value = "";
      setPlaybackSource(file, data.track.file.format);
      marks = [];
      dirty = false;
      rampStart = null;
      zoom = 1;
      left = 0;
      tab = blind() ? "manual" : "detected";
    }
    result = data;
    showDevice(data);
    review.loaded();
    const track = result.track;
    $("workspace").hidden = false;
    $("title").textContent = track.file.title || source.name;
    $("artist").textContent = [track.file.artist, source.name, track.file.format, Math.round(track.file.sample_rate_hz / 100) / 10 + " kHz"]
      .filter((x, i) => x && (i !== 1 || track.file.title)).join("  ·  ");
    $("bpmLabel").textContent = track.bpm.ramps.length ? "Main BPM" : "BPM";
    $("bpm").textContent = track.settings.bpm != null
      ? track.settings.bpm + " · fixed"
      : (track.bpm.main ?? track.bpm.average)?.toFixed(1) ?? "—";
    const alternatives = track.bpm.alternatives ?? [];
    $("otherBpm").hidden = !alternatives.length;
    $("otherBpm").textContent = "Also " + alternatives.map(value => value.toFixed(1)).join(" · ");
    $("key").textContent = [track.key.name, track.key.camelot].filter(Boolean).join(" · ") || "—";
    $("duration").textContent = "/ " + clock(duration());
    $("analysisTime").textContent = "Analyzed " + duration().toFixed(1) + " s of audio in " + data.seconds.toFixed(2) + " s";
    notify("");
    refresh();
  } catch (error) {
    notify(error.message);
  } finally {
    setBusy(false);
  }
}

function pick(id, process) {
  $(id).onchange = e => {
    const file = e.target.files[0];
    e.target.value = "";
    if (file) process(file);
  };
}
pick("file", file => load(file));
$("open").onclick = () => $("file").click();
$("demo").onclick = () => load(null);
$("device").onchange = () => { if (source) load(source, true); };
$("benchmark").onclick = () => load(source, true, true);
// Only one detection hint can cover the form at a time.
let openHint = null;
function showHint(button) {
  if (openHint) {
    $(openHint.getAttribute("aria-describedby")).hidden = true;
    openHint.setAttribute("aria-expanded", "false");
  }
  openHint = button;
  if (button) {
    const tip = $(button.getAttribute("aria-describedby"));
    tip.hidden = false;
    tip.classList.remove("below");
    tip.classList.toggle("below", tip.getBoundingClientRect().top < 4);
    button.setAttribute("aria-expanded", "true");
  }
}

for (const name of document.querySelectorAll(".setting-name")) {
  const button = name.querySelector("button");
  name.onpointerenter = e => { if (e.pointerType === "mouse") showHint(button); };
  name.onpointerleave = e => {
    if (e.pointerType === "mouse" && openHint === button && !button.matches(":focus-visible")) showHint(null);
  };
  button.onfocus = () => { if (button.matches(":focus-visible")) showHint(button); };
  button.onblur = () => { if (openHint === button) showHint(null); };
  button.onclick = e => {
    if (e.detail === 0 || e.pointerType === "mouse") showHint(button);
    else showHint(openHint === button ? null : button);
  };
}
document.addEventListener("pointerdown", e => {
  if (openHint && !openHint.contains(e.target)) showHint(null);
});

$("tune").onsubmit = e => {
  e.preventDefault();
  load(source, true);
};
window.ondragover = e => {
  e.preventDefault();
  $("drop").classList.add("active");
};
window.ondragleave = e => { if (!e.relatedTarget) $("drop").classList.remove("active"); };
window.ondrop = e => {
  e.preventDefault();
  $("drop").classList.remove("active");
  if (e.dataTransfer.files.length === 1) load(e.dataTransfer.files[0]);
  else notify("Drop one audio file at a time.");
};

function warnBeforeLeaving(event) {
  event.preventDefault();
}

function updateUnloadGuard() {
  if (dirty || rampStart !== null || review.unsaved) {
    window.addEventListener("beforeunload", warnBeforeLeaving);
  } else {
    window.removeEventListener("beforeunload", warnBeforeLeaving);
  }
}

// The server supplies exact Track.at anchors on both sides of each step.
function energyAt(t, held = lightingView()) {
  const points = held ? result.stages : result.curve;
  let lo = 0, hi = points.length - 1;
  while (hi > lo + 1) {
    const mid = Math.floor((lo + hi) / 2);
    if (points[mid][0] <= t) lo = mid;
    else hi = mid;
  }
  const [a, x] = points[lo], [b, y] = points[hi];
  if (held) return t >= b ? y : x;
  return a === b ? x : x + (y - x) * ((t - a) / (b - a));
}

function seek(t) {
  review.onSeek(t);
  audio.currentTime = clamp(t, 0, duration());
  draw();
}
function play() {
  audio.play().catch(() => notify("Could not start playback. Try again after the audio loads."));
}
function toggle() {
  if (audio.paused) play();
  else audio.pause();
}
function skip(direction) {
  const times = (tab === "manual" || blind() ? marks : tab === "trends" ? trends() : changes()).map(e => e.start_s);
  const t = position();
  seek(direction < 0 ? times.reverse().find(x => x < t - 0.02) ?? 0
    : times.find(x => x > t + 0.02) ?? duration());
}
$("play").onclick = toggle;
$("prev").onclick = () => skip(-1);
$("next").onclick = () => skip(1);
audio.onplay = () => {
  $("playIcon").setAttribute("d", "M5 4h5v16H5zM14 4h5v16h-5z");
  $("play").setAttribute("aria-label", "Pause");
  draw();
};
audio.onpause = () => {
  $("playIcon").setAttribute("d", "M6 3v18l15-9z");
  $("play").setAttribute("aria-label", "Play");
  if (result) draw();
};
function setPlaybackSource(file, format) {
  const types = {MP3: "audio/mpeg", WAV: "audio/wav", AIFF: "audio/aiff", FLAC: "audio/flac", OGG: "audio/ogg"};
  const original = URL.createObjectURL(file.slice(0, file.size, types[format]));
  const failed = () => notify("The browser could not play this recording. Analysis is still available.");
  audio.onerror = async () => {
    // Retry once with PCM. Keep the original file for analysis, exports and marks.
    audio.onerror = failed;
    notify("Preparing a local WAV preview…");
    try {
      const response = await fetch("/preview", {
        method: "POST", headers: {"Content-Type": "application/octet-stream"}, body: file
      });
      if (!response.ok) throw new Error();
      const wav = await response.blob();
      if (audio.src !== original) return;
      audio.src = URL.createObjectURL(wav);
      URL.revokeObjectURL(original);
      notify("");
    } catch {
      if (audio.src === original) failed();
    }
  };
  audio.src = original;
}
audio.onseeked = () => { if (result) draw(); };
$("seek").oninput = e => seek(left + e.target.valueAsNumber * duration() / zoom);
$("seek").onpointerdown = e => {
  e.preventDefault();
  e.target.setPointerCapture(e.pointerId);
  scrubbing = true;
  scrub(e);
};
function scrub(e) {
  if (!scrubbing) return;
  const box = $("seek").getBoundingClientRect();
  seek(left + clamp((e.clientX - box.left) / box.width, 0, 1) * duration() / zoom);
}
$("seek").onpointermove = scrub;
$("seek").onlostpointercapture = () => { scrubbing = false; };
function scale(factor) {
  zoom = clamp(zoom * factor, 1, 64);
  const range = duration() / zoom;
  left = clamp(position() - range / 2, 0, duration() - range);
  draw();
}
$("zoomIn").onclick = () => scale(2);
$("zoomOut").onclick = () => scale(0.5);

function line(x, y, x2, y2, color, width = 1) {
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  ctx.beginPath();
  ctx.moveTo(x, y);
  ctx.lineTo(x2, y2);
  ctx.stroke();
}

function plot(t, span) {
  const w = canvas.clientWidth, h = canvas.clientHeight, ratio = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(w * ratio) || canvas.height !== Math.round(h * ratio)) {
    canvas.width = Math.round(w * ratio);
    canvas.height = Math.round(h * ratio);
  }
  ctx.setTransform(ratio, 0, 0, ratio, 0, 0);
  ctx.clearRect(0, 0, w, h);
  const width = w - 58, x = s => 40 + (s - left) * width / span;
  const top = h * 0.49, bottom = h - 29;
  const y = level => bottom - (level - 1) / 9 * (bottom - top);
  ctx.font = "11px monospace";
  ctx.fillStyle = "#a3adbd";
  ctx.textAlign = "right";
  if (!blind()) {
    for (const level of [1, 4, 7, 10]) {
      line(40, y(level), w - 18, y(level), "#282e39");
      ctx.fillText(level, 29, y(level) + 4);
    }
  }
  const tick = [0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600]
    .find(v => v * width / span >= 76) || Math.ceil(80 * span / width);
  ctx.textAlign = "center";
  for (let i = Math.ceil(left / tick); i <= (left + span) / tick; i++) {
    const at = i * tick;
    line(x(at), 16, x(at), bottom, "#282e39");
    ctx.fillText(tick >= 1 ? clock(at).slice(0, -3) : clock(at), Math.min(w - 29, x(at)), h - 8);
  }

  ctx.save();
  ctx.beginPath();
  ctx.rect(39, 0, width + 2, h);
  ctx.clip();
  const peaks = result.waveform;
  const center = blind() ? (bottom + 18) / 2 : top / 2;
  const index = px => Math.floor((left + span * px / width) / duration() * peaks.length);
  for (let i = 0; i < width; i += 2) {
    const start = index(i), end = Math.min(peaks.length, Math.max(start + 1, index(i + 2)));
    let max = 0;
    for (let j = start; j < end; j++) max = Math.max(max, peaks[j]);
    const amp = Math.max(0.7, (center - 17) * Math.sqrt(Math.min(1, max)));
    line(i + 40, center - amp, i + 40, center + amp, i + 40 <= x(t) ? "#9ab2fb" : "#6476aa", 1.4);
  }
  if (!blind()) {
    ctx.beginPath();
    if (lightingView()) {
      let previous = result.stages[0][1];
      for (const [s, level] of result.stages) {
        ctx.lineTo(x(s), y(previous));
        ctx.lineTo(x(s), y(level));
        previous = level;
      }
    } else {
      for (const [s, level] of result.curve) ctx.lineTo(x(s), y(level));
    }
    ctx.strokeStyle = mint;
    ctx.lineWidth = 2.4;
    ctx.stroke();
    ctx.lineTo(x(duration()), bottom);
    ctx.lineTo(x(0), bottom);
    ctx.closePath();
    const gradient = ctx.createLinearGradient(0, top, 0, bottom);
    gradient.addColorStop(0, "#78ebc54d");
    gradient.addColorStop(1, "#78ebc506");
    ctx.fillStyle = gradient;
    ctx.fill();
    review.drawOverlay(x, y);
  }
  if (!blind() && tab === "trends") {
    // In this view the upper lane shows the measured pulse over the waveform.
    for (const ramp of result.track.bpm.ramps) {
      const rates = ramp.points.map(p => p.bpm);
      const low = Math.min(...rates), high = Math.max(...rates);
      ctx.beginPath();
      for (const p of ramp.points) {
        ctx.lineTo(x(p.time), top - 8 - (top - 28) * (p.bpm - low) / (high - low || 1));
      }
      ctx.strokeStyle = "#e2edff";
      ctx.lineWidth = 2.5;
      ctx.stroke();
    }
    for (const trend of energy().trends) {
      const color = trend.delta > 0 ? mint : coral;
      line(x(trend.start_s), top - 2, x(trend.end_s), top - 2, color, 4);
    }
  }
  function marker(start, end, color, topY) {
    if (end < left || start > left + span) return;
    if (end > start) {
      ctx.fillStyle = color + "15";
      ctx.fillRect(x(start), topY, x(end) - x(start), bottom - topY);
      line(x(end), topY, x(end), bottom, color);
    }
    line(x(start), topY, x(start), bottom, color, 1.4);
    ctx.fillStyle = color;
    ctx.fillRect(x(start), topY, 8, 6);
  }
  if (!blind() && $("visible").checked) {
    for (const e of changes()) marker(e.start_s, e.end_s, e.delta > 0 ? mint : coral, 6);
  }
  for (const m of marks) marker(m.start_s, m.end_s, gold, 22);
  if (rampStart !== null) marker(rampStart, Math.max(rampStart, t), gold, 22);
  line(x(t), 0, x(t), bottom + 4, "#fff", 2);
  ctx.restore();
}

function draw() {
  cancelAnimationFrame(frame);
  if (!result) return;
  review.wrapLoop();
  const t = position(), span = duration() / zoom;
  if (!scrubbing && (t < left || t > left + span)) {
    left = clamp(t - span * 0.25, 0, duration() - span);
  }
  $("time").textContent = clock(t);
  $("zoom").textContent = zoom + "×";
  $("zoomOut").disabled = zoom === 1;
  $("zoomIn").disabled = zoom === 64;
  $("seek").value = clamp((t - left) / span, 0, 1);
  $("seek").setAttribute("aria-valuetext", clock(t));
  plot(t, span);
  if (!blind()) {
    const level = energyAt(t);
    const bpm = tempoAt(t);
    const pulse = bpm != null && (result.track.bpm.ramps.length || result.track.bpm.changes.length)
      ? bpm.toFixed(1) + " BPM · " : "";
    $("live").textContent = pulse + "Energy " + showLevel(level) + " / 10";
    const next = changes().find(e => e.start_s > t);
    $("forecast").textContent = next ? "Next " + next.kind + " in " + (next.start_s - t).toFixed(2)
      + " s   ·   " + showDelta(next.delta) : "No further changes";
    if ($("lights").checked && result.lighting) virtualStage.render(result.lighting.energy, t, $("fixtures"));
  }
  if (!audio.paused) frame = requestAnimationFrame(draw);
}

// Pair steps and ramps separately. Prefer pairs within tolerance, then the
// nearest remaining candidates up to twice the limit. Never reuse a detection.
function compareMarks(events = changes(), references = marks) {
  const candidates = [];
  for (const mark of references) {
    const limit = mark.kind === "step" ? 0.25 : 1;
    for (const event of events) {
      if (event.kind !== mark.kind) continue;
      const start = event.start_s - mark.start_s, end = event.end_s - mark.end_s;
      const error = Math.max(Math.abs(start), Math.abs(end));
      if (error <= 2 * limit + 1e-8) {
        candidates.push({mark, event, start, end, error, ok: error <= limit + 1e-8});
      }
    }
  }
  const pairs = new Map(), used = new Set();
  for (const pair of candidates.sort((a, b) => a.error - b.error)) {
    if (pairs.has(pair.mark) || used.has(pair.event)) continue;
    pairs.set(pair.mark, pair);
    used.add(pair.event);
  }
  return {pairs, extras: events.filter(e => !used.has(e))};
}

function node(parent, tag, text, cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  parent.append(el);
  return el;
}
function button(parent, text, action, cls) {
  const btn = node(parent, "button", text, cls);
  btn.onclick = action;
  return btn;
}
function beginRow(item) {
  const row = node($("rows"), "div", "", "entry");
  button(row, clock(item.start_s), () => seek(item.start_s), "jump");
  return row;
}
function preview(row, item) {
  button(row, "▶ Listen", () => {
    seek(item.start_s - Number($("lead").value));
    play();
  });
}
function eventRow(e, extra = false) {
  const row = beginRow(e);
  const info = node(row, "div", "", "details");
  const kind = e.kind === "step" ? "Step" : "Ramp to " + clock(e.end_s);
  node(info, "strong", (extra ? "Extra · " : "") + kind + "  " + showDelta(e.delta), e.delta > 0 ? "up" : "down");
  node(info, "p", showLevel(e.before) + " → " + showLevel(e.after) + " · " +
    e.effect_s.toFixed(2) + " s · " + (e.persistent ? "Persistent" : "Short"));
  preview(row, e);
}
function trendRow(item) {
  const row = beginRow(item);
  const info = node(row, "div", "", "details");
  const ramp = item.kind === "ramp";
  const label = ramp ? "Tempo ramp" : "Energy trend";
  const values = ramp
    ? item.points[0].bpm.toFixed(1) + " → " + item.points.at(-1).bpm.toFixed(1) + " BPM"
    : showLevel(item.before) + " → " + showLevel(item.after);
  node(info, "strong", label + " · " + values, item.direction === "up" ? "up" : "down");
  node(info, "p", "Until " + clock(item.end_s) + " · " + (item.end_s - item.start_s).toFixed(1) + " s");
  preview(row, item);
}
function editTime(row, mark, field) {
  const input = node(row, "input", "");
  input.type = "number";
  input.disabled = review.locked;
  input.min = 0;
  input.max = duration();
  input.step = "0.01";
  input.value = mark[field];
  input.setAttribute("aria-label", (field === "start_s" ? "Start" : "End") + " in seconds");
  input.onchange = () => {
    const time = input.valueAsNumber;
    if (!Number.isFinite(time) || time < 0 || time > duration() ||
        (mark.kind === "ramp" && (field === "start_s" ? time >= mark.end_s : time <= mark.start_s))) {
      input.value = mark[field];
      notify("Enter a time inside the track. Ramp end must follow the start.");
      return;
    }
    mark[field] = time;
    if (mark.kind === "step") mark.end_s = time;
    changed();
  };
}
function markRow(mark) {
  const row = beginRow(mark);
  node(row, "strong", mark.kind === "step" ? "Step" : "Ramp", "gold");
  editTime(row, mark, "start_s");
  if (mark.kind === "ramp") editTime(row, mark, "end_s");
  node(row, "span", "", "spacer");
  preview(row, mark);
  if (!review.locked) button(row, "Remove", () => {
    marks = marks.filter(m => m !== mark);
    changed();
  });
}
function comparison() {
  const {pairs, extras} = compareMarks();
  const hits = [...pairs.values()].filter(p => p.ok).length;
  $("caption").textContent = hits + " on target · " + (pairs.size - hits) + " off target · "
    + (marks.length - pairs.size) + " missed · " + extras.length + " extra. Positive = late.";
  for (const mark of marks) {
    const row = beginRow(mark), pair = pairs.get(mark);
    const info = node(row, "div", "", "details");
    const verdict = !pair ? "Missed" : pair.ok ? "On target" : "Off target";
    node(info, "strong", verdict + " · " + mark.kind, pair?.ok ? "up" : "down");
    if (pair) {
      const timing = mark.kind === "step" ? signed(pair.start) + " s"
        : "Start " + signed(pair.start) + " s · end " + signed(pair.end) + " s";
      node(info, "p", timing);
      button(row, clock(pair.event.start_s), () => seek(pair.event.start_s));
    }
    preview(row, mark);
  }
  for (const e of extras) eventRow(e, true);
}

function refresh() {
  updateDeviceControls();
  if (!result) return;
  updateUnloadGuard();
  review.observe();
  if (blind()) tab = "manual";
  $("global").textContent = showLevel(energy().global_level) + " / 10";
  const normalized = result.track.energy.normalized_level;
  $("normalizedStat").hidden = review.active || normalized == null;
  if (normalized != null) {
    $("normalized").textContent = showLevel(lightingView() ? Math.round(normalized) : normalized) + " / 10";
  }
  const { peak_level: peak, peak_start_s: start, peak_end_s: end } = result.track.energy;
  $("peakStat").hidden = review.active || blind() || peak == null || start == null || end == null;
  if (!$("peakStat").hidden) {
    $("peakLabel").textContent = duration() < 15 ? "Peak · full track" : "Peak · 15 s";
    $("peakLevel").textContent = showLevel(lightingView() ? Math.round(peak) : peak) + " / 10";
    $("peakJump").textContent = clock(start) + " – " + clock(end);
  }
  for (const id of ["live", "forecast", "stats"]) $(id).hidden = blind();
  for (const id of ["visible", "lights", "detected", "trends", "compare"]) $(id).disabled = blind();
  $("stagePanel").hidden = blind() || !$("lights").checked || !result.lighting;
  $("lightingSettings").hidden = !wantsLighting();
  $("hysteresis").disabled = busy || !wantsLighting();
  $("step").disabled = rampStart !== null || review.locked;
  $("ramp").disabled = $("import").disabled = review.locked;
  $("blind").disabled = review.active;
  $("tune").inert = review.active;
  $("tune").closest("section").hidden = review.active;
  $("export").hidden = $("exportSummary").hidden = blind() || review.active;
  $("exportLights").hidden = blind() || review.active || !wantsLighting() || !result.lighting;
  $("ramp").textContent = rampStart === null ? "Start ramp  (R)" : "End ramp from " + clock(rampStart);
  $("cancel").hidden = rampStart === null;
  $("save").disabled = rampStart !== null || (!marks.length && !dirty);
  $("detected").textContent = blind() ? "Detected" : "Detected · " + changes().length;
  $("trends").textContent = blind() ? "Trends" : "Trends · " + trends().length;
  $("manual").textContent = "My marks · " + marks.length;
  for (const id of ["detected", "trends", "manual", "compare"]) {
    $(id).setAttribute("aria-pressed", String(tab === id));
  }
  $("rows").replaceChildren();
  if (tab === "detected") {
    $("caption").textContent = changes().length
      ? "Select a time to jump, or listen from the pre-roll."
      : "No changes detected. Try lowering the minimum change.";
    for (const e of changes()) eventRow(e);
  } else if (tab === "trends") {
    const items = trends();
    $("caption").textContent = items.length
      ? "White curves show tempo motion on each ramp’s own scale. Green and red bars mark rising and falling energy."
      : "No sustained energy trends or tempo ramps detected.";
    for (const item of items) trendRow(item);
  } else if (tab === "manual") {
    $("caption").textContent = marks.length
      ? (review.locked ? "Listening marks are frozen for this comparison." : "Edit times in seconds. Ramps have a start and an end.")
      : "Press M at a step. Press R at the start and again at the end of a ramp.";
    for (const m of marks) markRow(m);
  } else if (marks.length) comparison();
  else $("caption").textContent = "Add a listening mark or load saved marks to compare timings.";
  draw();
}
function changed(unsaved = true) {
  dirty = unsaved;
  review.changed();
  tab = "manual";
  marks.sort((a, b) => a.start_s - b.start_s);
  notify("");
  refresh();
}
function mark(ramp) {
  const now = Math.min(duration(), Math.round(position() * 1000) / 1000);
  if (ramp && rampStart === null) {
    rampStart = now;
    tab = "manual";
    refresh();
    return;
  }
  if (ramp && now <= rampStart) {
    notify("Move past the ramp start before setting its end.");
    return;
  }
  if (!ramp && marks.some(m => m.kind === "step" && m.start_s === now)) return;
  marks.push({kind: ramp ? "ramp" : "step", start_s: ramp ? rampStart : now, end_s: now});
  rampStart = null;
  changed();
}
function saveJSON(value, suffix) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(value, null, 2)], {type: "application/json"}));
  const link = document.createElement("a");
  link.href = url;
  link.download = source.name.replace(/\.[^.]+$/, "") + suffix;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
$("save").onclick = () => {
  saveJSON({version: 1, sha256: result.digest, marks}, ".marks.json");
  dirty = false;
  updateUnloadGuard();
};
$("exportSummary").onclick = () => saveJSON(result.summary, ".summary.json");
$("export").onclick = () => saveJSON(result.track, ".json");
$("exportLights").onclick = () => saveJSON(result.lighting, ".lighting.json");
$("peakJump").onclick = () => seek(result.track.energy.peak_start_s);
$("display").onchange = changeView;
$("import").onclick = () => $("marksFile").click();
pick("marksFile", async file => {
  if (file.size > 1024 * 1024) return notify("Choose a marks file up to 1 MiB.");
  const current = result;
  try {
    const data = JSON.parse(await file.text());
    if (busy || result !== current || review.locked) return;
    if (data.version !== 1 || data.sha256 !== result.digest) return notify("These marks belong to another recording or format.");
    if (!Array.isArray(data.marks) || !data.marks.every(m =>
      Number.isFinite(m.start_s) && Number.isFinite(m.end_s) && m.start_s >= 0 && m.end_s <= duration()
      && ((m.kind === "step" && m.start_s === m.end_s) || (m.kind === "ramp" && m.end_s > m.start_s))
    )) throw new Error();
    if ((dirty || rampStart !== null) && !confirm("Replace unsaved marks?")) return;
    marks = data.marks.map(({kind, start_s, end_s}) => ({kind, start_s, end_s}));
    rampStart = null;
    changed(false);
  } catch {
    notify("Choose a valid SonicContour marks file.");
  }
});
$("step").onclick = () => mark(false);
$("ramp").onclick = () => mark(true);
$("cancel").onclick = () => { rampStart = null; notify(""); refresh(); };
for (const id of ["detected", "trends", "manual", "compare"]) {
  $(id).onclick = () => { tab = id; refresh(); };
}
$("blind").onchange = () => { tab = blind() ? "manual" : marks.length ? "compare" : "detected"; refresh(); };
$("visible").onchange = draw;
$("lights").onchange = changeView;
$("fixtures").onchange = draw;
window.onresize = draw;
window.onkeydown = e => {
  if (e.key === "Escape" && openHint) {
    showHint(null);
    return;
  }
  if (!result || busy || e.ctrlKey || e.metaKey || e.altKey ||
      e.target.matches("input[type=number], input[type=text], select, textarea")) return;
  if (e.code === "Space" && e.target.matches("button:focus-visible, input:focus-visible")) return;
  if (e.key.startsWith("Arrow") && e.target.matches("input[type=range]")) return;
  const key = e.key.toLowerCase();
  if (e.code === "Space") {
    e.preventDefault();
    if (!e.repeat) toggle();
  } else if (key === "arrowleft" || key === "arrowright") {
    e.preventDefault();
    seek(position() + (key === "arrowleft" ? -1 : 1) * (e.shiftKey ? 0.05 : 1));
  } else if (!e.repeat && review.locked && (key === "a" || key === "b")) {
    $("ab" + key.toUpperCase()).click();
  } else if (!e.repeat && key === "m") $("step").click();
  else if (!e.repeat && key === "r") $("ramp").click();
  else if (key === "escape") $("cancel").click();
};

$("volume").oninput = () => { audio.volume = $("volume").valueAsNumber; };
audio.volume = $("volume").valueAsNumber;
window.addEventListener("DOMContentLoaded", () => {
  checkDevice();
  load(null);
}, {once: true});
