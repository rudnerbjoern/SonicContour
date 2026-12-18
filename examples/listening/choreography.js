// SPDX-License-Identifier: GPL-3.0-only
"use strict";

// All transitions run on the recording clock, including the phase of the chase.
// Compile once per analysis. Looking backwards never needs to undo a cue.
function planStage({flow, changes, trends}) {
  const mix = (a, b, x) => a + (b - a) * x;
  const unit = x => Math.max(0, Math.min(1, x));
  const intensity = level => (level - 1) / 9;
  const band = level => level <= 4 ? 0 : level <= 7 ? 1 : 2;
  const ramps = changes.filter(e => e.kind === "ramp");
  const steps = changes.filter(e => e.kind === "step" && Math.abs(e.delta) >= 2);

  function indexAt(points, t) {
    let lo = -1, hi = points.length;
    while (hi > lo + 1) {
      const i = (hi + lo) >>> 1;
      if (points[i].time <= t) lo = i;
      else hi = i;
    }
    return lo;
  }
  const timed = events => events.map(e => ({...e, time: e.start_s}));
  const accents = timed(steps), builds = timed(ramps), long = timed(trends);

  // Integrate linearly interpolated activity. A change of rate cannot reset
  // the pattern, even several minutes into a recording.
  const rhythm = [];
  let phase = 0;
  for (const {time, activity} of flow) {
    const prev = rhythm.at(-1), rate = activity / 100;
    if (prev) phase += (time - prev.time) * (prev.rate + rate) / 2;
    rhythm.push({time, rate, phase});
  }

  const first = flow[0].level;
  const scenes = [{time: 0, palette: band(first), mirror: +(first <= 4), path: intensity(first)}];
  function sceneAt(t) {
    const scene = scenes[indexAt(scenes, t)];
    if (!scene.from) return scene;
    const fade = unit((t - scene.time) / 1.5);
    return {
      palette: scene.palette,
      mirror: mix(scene.from.mirror, scene.mirror, fade),
      path: mix(scene.from.path, scene.path, fade)
    };
  }
  for (const e of changes) {
    if (!e.persistent || Math.abs(e.delta) < 2) continue;
    const prev = scenes.at(-1);
    const from = sceneAt(e.end_s);
    // A ramp has already moved the heads into position by its end.
    const path = intensity(e.after);
    scenes.push({time: e.end_s, palette: band(e.after), path,
      from: e.kind === "ramp" ? {...from, path} : from,
      mirror: e.after === 5 ? prev.mirror : +(e.after <= 4)});
  }

  // Keep the source flow intact for exports and the chart. Skip brief adjacent
  // returns in the wash only. A step or ramp inside the excursion takes priority.
  const distinct = flow.filter((p, i) => !i || p.level !== flow[i - 1].level);
  const levels = [{time: 0, level: first, from: first, fade: 0}];
  function washAt(t) {
    const p = levels[indexAt(levels, t)];
    return p.fade ? mix(p.from, p.level, unit((t - p.time) / p.fade)) : p.level;
  }
  for (let i = 1; i < distinct.length; i++) {
    const {time, level} = distinct[i], next = distinct[i + 1];
    const prev = levels.at(-1);
    if (level === prev.level) continue;
    const s = indexAt(accents, time), r = indexAt(builds, time);
    const protectedCue = accents[s]?.time === time || builds[r]?.end_s >= time;
    const adjacent = Math.abs(level - prev.level) === 1;
    if (adjacent && next?.level === prev.level && next.time - time <= 1 &&
        !protectedCue && indexAt(accents, next.time) === s && indexAt(builds, next.time) === r) continue;
    levels.push({time, level, from: washAt(time), fade: protectedCue ? 0 : adjacent ? .8 : .3});
  }

  return function at(t) {
    const i = indexAt(rhythm, t), a = rhythm[i], b = rhythm[i + 1];
    const dt = t - a.time;
    const activity = b ? mix(a.rate, b.rate, dt / (b.time - a.time)) : a.rate;
    const travel = a.phase + dt * (a.rate + activity) / 2;
    const scene = sceneAt(t);
    const step = accents[indexAt(accents, t)];
    // One held marker per edge, followed by a short release.
    const remaining = step ? step.time + 1.6 - t : 0;
    const accent = remaining > 0
      ? Math.sign(step.delta) * Math.min(1, Math.abs(step.delta) / 4) * unit(remaining / .6)
      : 0;
    const ramp = builds[indexAt(builds, t)], trend = long[indexAt(long, t)];
    const sweep = ramp?.end_s > t ? ramp : trend?.end_s > t ? trend : null;
    let level = washAt(t), path = scene.path;
    if (sweep) {
      const progress = (t - sweep.time) / (sweep.end_s - sweep.time);
      const target = mix(sweep.before, sweep.after, progress);
      // Local steps stay distinct inside a longer trend. Ease the trend
      // contribution to zero at either end and on a step.
      const weight = sweep === ramp ? 1 : .45 * Math.sin(Math.PI * progress) * (1 - Math.abs(accent));
      level = mix(level, target, weight);
      if (sweep === ramp && ramp.persistent && Math.abs(ramp.delta) >= 2)
        path = mix(path, intensity(ramp.after), progress);
    }
    // Give steps a distinct formation even in the middle of a palette band.
    // Ramps open the same fan gradually. Settle back over 1.5 source seconds.
    const power = intensity(level);
    const movement = sweep ?? (ramp?.end_s > (trend?.end_s ?? -1) ? ramp : trend);
    let fan = 0;
    if (movement && Math.abs(movement.delta) >= 2) {
      const progress = unit((t - movement.time) / (movement.end_s - movement.time));
      const release = unit(1 - (t - movement.end_s) / 1.5);
      fan = Math.sign(movement.delta) * .8 * progress * release;
    }
    if (accent) {
      const impact = unit(remaining / .6);
      fan = mix(fan, Math.sign(accent) * Math.min(1, .7 + Math.abs(step.delta) * .08), impact);
    }
    const event = accent ? step : sweep;
    return {
      palette: scene.palette, spot: scene.mirror, accent, travel, activity, power, fan,
      transition: event ? event.before + " → " + event.after : "",
      spread: mix(power, fan > 0 ? 1 : 0, Math.abs(fan)),
      motion: (.55 * path + .45 * power) * (.55 + .45 * activity),
      cue: accent ? (accent > 0 ? "Rise" : "Fall") :
        sweep ? (sweep.delta > 0 ? "Build" : "Ease") : "Hold"
    };
  };
}

// Primary preview controls after group switches and the mirror override.
// Keep the sign of a falling accent until it has faded to zero.
function fixtureLevels(state, {pars, bars, heads, strobes, mirror}) {
  return {
    pars: pars ? state.spread : 0,
    bars: bars ? state.activity : 0,
    heads: heads ? state.motion : 0,
    strobes: strobes ? state.accent : 0,
    mirror: mirror === "auto" ? state.spot : Number(mirror)
  };
}
