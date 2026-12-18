// SPDX-License-Identifier: GPL-3.0-only
"use strict";

// The stage is a schematic view, with a fixed height in scene coordinates.
// Keep fixtures circular on narrow displays by moving their mounting points.
const virtualStage = (() => {
  const plans = new WeakMap();
  const palettes = [
    ["Lagoon", "#20cdd4", "#678bff"],
    ["Aurora", "#8373ff", "#24efd0"],
    ["Ember", "#ff487d", "#ffb146"]
  ];
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
  const canvas = document.getElementById("stage");
  const c = canvas.getContext("2d");
  const tau = 2 * Math.PI;

  function rect(x, y, w, h, color) {
    c.fillStyle = color;
    c.fillRect(x, y, w, h);
  }
  function disk(x, y, radius, color) {
    c.fillStyle = color;
    c.beginPath();
    c.arc(x, y, radius, 0, tau);
    c.fill();
  }
  function glow(x, y, width, height, color, alpha) {
    c.save();
    c.translate(x, y);
    c.scale(width, height);
    const g = c.createRadialGradient(0, 0, 0, 0, 0, 1);
    g.addColorStop(0, color);
    g.addColorStop(1, color + "00");
    c.globalAlpha = alpha;
    rect(-1, -1, 2, 2, g);
    c.restore();
  }
  function cone(x, y, end, bottom, radius, color, alpha) {
    c.save();
    c.translate(x, y);
    const dx = end - x, dy = bottom - y, length = Math.hypot(dx, dy);
    c.rotate(-Math.atan2(dx, dy));
    const g = c.createLinearGradient(0, 0, 0, length);
    g.addColorStop(0, "#ffffff");
    g.addColorStop(.15, color);
    g.addColorStop(1, color + "09");
    c.globalAlpha = alpha;
    c.fillStyle = g;
    c.beginPath();
    c.moveTo(-6, 0);
    c.lineTo(6, 0);
    c.lineTo(radius, length);
    c.lineTo(-radius, length);
    c.fill();
    c.restore();
    glow(x, y, 34, 34, color, alpha);
    disk(x, y, 5, "#f5ffff");
  }

  function mirrorBall(mid, light, phase) {
    const y = 87, r = 28;
    rect(mid - 1, 0, 2, y, "#626e88");
    disk(mid, y, r + 1, "#0b111f");
    for (let row = -5; row <= 5; row++) {
      const width = Math.sqrt(r * r - (row * 5) ** 2);
      for (let i = 0; i < 18; i++) {
        const angle = (i * tau / 18 + phase * .12) % tau;
        if (angle >= Math.PI) continue;
        const shine = Math.pow(Math.sin(angle * 2 + row * .5), 6);
        const l = 16 + 12 * Math.sin(angle) + light * (18 + 52 * shine);
        rect(mid + width * Math.cos(angle) - 2, y + row * 5 - 2,
          1 + 3.5 * Math.sin(angle), 4, "hsl(202 60% " + l + "%)");
      }
    }
    if (!light) return;
    glow(mid - 13, y - 10, 26, 26, "#e1fbff", .95 * light);
    glow(mid + 19, y + 7, 19, 19, "#bbfafa", .9 * light);
    for (let i = 1; i <= 76; i++) {
      const x = mid + mid * .95 * Math.sin(i * 20 + phase * .07);
      const h = 146 + Math.sin(i * 7) * 102;
      if (Math.hypot(x - mid, h - y) > r + 4)
        glow(x, h, 3.5, 2, "#c2eeff", light * .78);
    }
  }

  function rig(mid) {
    rect(0, 0, mid * 2, 300, "#060914");
    glow(mid, 198, mid, 240, "#273452", .43);
    for (const y of [10, 22, 234]) rect(0, y, mid * 2, 2, "#303951");
    c.strokeStyle = "#263045";
    c.beginPath();
    for (let x = 0; x < mid * 2; x += 24) {
      c.moveTo(x, 11); c.lineTo(x + 12, 23); c.lineTo(x + 24, 11);
    }
    for (let i = -10; i <= 10; i++) {
      c.moveTo(mid + i * mid / 10, 236); c.lineTo(mid + i * mid / 7, 300);
    }
    c.stroke();
    for (const y of [247, 264, 288]) rect(0, y, mid * 2, 1, "#1c2537");
  }

  function showLevels(levels) {
    for (const [group, value] of Object.entries(levels)) {
      const badge = document.getElementById(group + "Level");
      const percent = Math.round(Math.abs(value) * 100);
      const arrow = group === "strobes" && percent ? (value > 0 ? "↑ " : "↓ ") : "";
      const text = arrow + percent + "%";
      const number = badge.lastElementChild;
      if (number.textContent === text) continue;
      number.textContent = text;
      badge.classList.toggle("idle", percent === 0);
    }
  }

  function render(energy, t, controls) {
    if (!plans.has(energy)) plans.set(energy, planStage(energy));
    const state = plans.get(energy)(t);
    const {spread, motion, activity, accent, fan} = state;
    const rise = Math.max(0, fan), fall = Math.max(0, -fan);
    const [name, wash, beam] = palettes[state.palette];
    const phase = reduced.matches ? 0 : state.travel;
    const {pars, bars, heads, mirror, strobes} = controls.elements;
    const levels = fixtureLevels(state, {
      pars: pars.checked, bars: bars.checked, heads: heads.checked,
      strobes: strobes.checked, mirror: mirror.value
    });
    const spot = levels.mirror;
    showLevels(levels);
    const scale = Math.min(2, window.devicePixelRatio);
    const w = Math.round(canvas.clientWidth * scale), h = Math.round(canvas.clientHeight * scale);
    if (!w || !h) return;
    if (canvas.width !== w || canvas.height !== h) {
      canvas.width = w;
      canvas.height = h;
    }
    c.setTransform(h / 300, 0, 0, h / 300, 0, 0);
    const mid = 150 * w / h;
    rig(mid);
    c.globalCompositeOperation = "lighter";
    for (const side of [-1, 1]) {
      const x = f => mid + side * f * mid;
      if (pars.checked) {
        for (const f of [.18, .5, .82]) {
          const end = x(f * (.78 + .22 * spread));
          const gain = (1 - fall * f) * (.1 + .64 * spread);
          cone(x(f), 32, end, 247, mid * (.035 + .29 * spread), wash, gain);
          glow(end, 242, mid * .27, 24, wash, .66 * gain);
          glow(end, 231, mid * .31, 170, wash, .29 * gain);
        }
      }
      if (bars.checked) {
        for (let i = 0; i < 24; i++) {
          const pos = x(.066 + i * .037);
          const wave = (.5 + .5 * Math.cos(i * .42 - phase * 3)) ** (1.8 - activity);
          const color = i % 12 < 6 ? beam : wash;
          // Open the lit section of each bar outwards from the center.
          const reach = Math.min(1, Math.max(0, 5 + spread * 23 - i));
          const chase = (.15 + spread * .6 + activity * .2) * (.36 + .64 * wave);
          c.globalAlpha = (.09 + .91 * reach) * (chase + rise * (1 - chase) * .55);
          rect(pos - mid * .014, 214, mid * .028, 9, color);
          rect(pos - mid * .014, 217, mid * .028, 2, "#ffffff");
          glow(pos, 218, mid * .045, 30, color, c.globalAlpha * .6);
          glow(pos, 261, mid * .022, 38, color, c.globalAlpha * .3);
          c.globalAlpha = 1;
        }
      }
      if (spot) {
        c.globalAlpha = spot;
        cone(x(.65), 33, mid, 87, 16, "#bcf4ff", .5 * spot);
        c.globalAlpha = 1;
      }
    }
    c.globalCompositeOperation = "source-over";
    mirrorBall(mid, spot, phase);
    for (const side of [-1, 1]) {
      const x = f => mid + side * f * mid;
      for (const f of [.18, .5, .82, .65]) {
        rect(x(f) - 10, 19, 20, 12, "#353d52");
        rect(x(f) - 8, 21, 16, 8, "#111622");
        c.globalAlpha = f === .65 ? spot : Number(pars.checked);
        rect(x(f) - 7, 30, 14, 3, f === .65 ? "#d7faff" : wash);
        c.globalAlpha = 1;
      }
      for (const f of [.32, .91]) {
        const pos = x(f);
        rect(pos - 20, 228, 40, 13, "#242b41");
        rect(pos - 15, 207, 30, 24, "#0a0e1c");
        disk(pos, 209, 14, "#343b50");
        disk(pos, 209, 11, "#0a0d18");
        if (heads.checked) {
          const pan = Math.sin(.94 * phase + 7 * f);
          const sweep = f - .19 + motion * (.55 * pan - .21);
          // Fold into narrow vertical shafts on a break. Cross the inner
          // beams and fan the outer pair across the stage on the return.
          const target = fan > 0 ? (f < .5 ? -.67 : .15) : f;
          const aim = x(sweep + (target - sweep) * Math.abs(fan));
          const gain = (.1 + .45 * motion + .35 * spread) * (1 - .8 * fall);
          c.globalCompositeOperation = "lighter";
          cone(pos, 207, aim, 8, 9 + 35 * spread, beam, gain);
          if (rise > 0) {
            cone(pos, 207, x(f + rise * (.98 - f)), 8, 10 + 12 * rise, "#d5ffff", .64 * rise);
            glow(pos, 206, mid * .24, 152, beam, .45 * rise);
          }
          glow(pos, 210, 47, 74, beam, gain * .35);
          c.globalCompositeOperation = "source-over";
        }
      }
      // Dedicated strobe panels show the cue as a sustained color.
      const panel = x(.42), color = accent > 0 ? "#ffc573" : "#7bcaff";
      rect(panel - 22, 114, 44, 19, "#343e53");
      rect(panel - 20, 116, 40, 15, "#101727");
      if (strobes.checked && accent) {
        glow(panel, 123, 80, 60, color, .44 * Math.abs(accent));
        c.globalAlpha = Math.abs(accent);
        rect(panel - 18, 118, 36, 11, color);
        c.globalAlpha = 1;
      }
    }
    const cue = state.transition ? state.cue + " " + state.transition : state.cue;
    const label = name + " · " + cue + " · Activity " + Math.round(100 * activity) + "%";
    const status = document.getElementById("stageStatus");
    if (status.textContent !== label) status.textContent = label;
  }

  return {render};
})();
