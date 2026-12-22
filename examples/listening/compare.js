// SPDX-License-Identifier: GPL-3.0-only
"use strict";

// Keep the control, the second result and the anonymous assignment in this tab.
// Both previews share the player's single audio element and timeline.
const review = (() => {
  const panel = $("abPanel");
  const active = () => !panel.hidden;
  const exposed = new Set();
  const votes = ["A", "B", "tie", "unsure"];
  let control, challenger, plan = null, planSettings, assignment, passages = [], loop;
  let previousBlind, revised, revealed, unsaved = false;

  function message(text = "", informational = false) {
    $("abMessage").classList.toggle("notice", informational);
    $("abMessage").textContent = text;
  }

  function changed() {
    if (!active()) return;
    unsaved = true;
    updateUnloadGuard();
    message();
  }

  function selectLoop(passage) {
    loop = passage;
    $("abPassages").querySelectorAll(".loop").forEach((btn, i) => {
      btn.setAttribute("aria-pressed", String(passages[i] === loop));
    });
  }

  function wrapLoop() {
    if (loop && !audio.paused && !audio.seeking && position() >= loop.end_s) {
      audio.currentTime = loop.start_s;
    }
  }
  audio.addEventListener("timeupdate", wrapLoop);
  audio.addEventListener("ended", () => {
    if (loop) {
      audio.currentTime = loop.start_s;
      play();
    }
  });

  function renderPassages() {
    const row = $("abPassages");
    row.replaceChildren();
    for (const p of passages) {
      const group = node(row, "span", "");
      const title = clock(p.start_s) + " – " + clock(p.end_s) + " · " + p.rating + "/10";
      const btn = button(group, "↻ " + title, () => {
        if (loop === p) return selectLoop(null);
        selectLoop(p);
        seek(p.start_s);
        play();
      }, "loop");
      btn.title = "Toggle passage loop";
      btn.setAttribute("aria-pressed", String(p === loop));
      if (!challenger) {
        button(group, "×", () => {
          if (loop === p) loop = null;
          passages = passages.filter(other => other !== p);
          changed();
          renderPassages();
        }).setAttribute("aria-label", "Remove " + title);
      }
    }
  }

  const isRating = n => Number.isInteger(n) && n >= 1 && n <= 10;
  const validTime = t => Number.isFinite(t) && t >= 0 && t <= duration();
  const validRange = p => validTime(p.start_s) && validTime(p.end_s) && p.start_s < p.end_s;
  const validPassage = p => validRange(p) && isRating(p.rating);
  const rangeId = p => p.start_s + "/" + p.end_s;
  const validMark = m => m.kind === "step" ? validTime(m.start_s) && m.start_s === m.end_s
    : m.kind === "ramp" && validRange(m);

  // Merge overlapping annotated ranges so a detection can only be counted once.
  function regionsOf(items) {
    const merged = [];
    for (const {start_s, end_s} of [...items].sort((a, b) => a.start_s - b.start_s)) {
      const last = merged.at(-1);
      if (last && last.end_s >= start_s) last.end_s = Math.max(last.end_s, end_s);
      else merged.push({start_s, end_s});
    }
    return merged;
  }

  $("abIn").onclick = () => { $("abStart").value = position(); };
  $("abOut").onclick = () => { $("abEnd").value = position(); };
  $("abAdd").onclick = () => {
    const item = {start_s: $("abStart").valueAsNumber, end_s: $("abEnd").valueAsNumber,
      rating: $("abRating").valueAsNumber};
    if (!validPassage(item)) return message("Choose a start and a later end inside the track, then rate 1–10.");
    if (passages.some(p => rangeId(p) === rangeId(item))) return message("That passage is already rated.");
    passages.push(item);
    $("abStart").value = item.end_s;
    $("abEnd").value = $("abRating").value = "";
    changed();
    renderPassages();
  };

  function variant() {
    return {
      target_lufs: $("abTarget").valueAsNumber, fraction: Number($("abFraction").value),
      onset: $("abOnset").checked, kick: $("abKick").checked, bass: $("abBass").checked
    };
  }
  function validVariant(v) {
    return Number.isFinite(v.target_lufs) && v.target_lufs >= -100 && v.target_lufs <= 10
      && [0, 0.25, 0.3, 0.35].includes(v.fraction)
      && [v.onset, v.kick, v.bass].every(x => typeof x === "boolean");
  }
  function configure(v, planId) {
    plan = planId;
    planSettings = plan ? bind() : null;
    $("abTarget").value = v.target_lufs;
    $("abFraction").value = String(v.fraction);
    $("abOnset").checked = v.onset;
    $("abKick").checked = v.kick;
    $("abBass").checked = v.bass;
    $("abConfig").hidden = Boolean(plan);
    $("abPlanStatus").hidden = !plan;
    $("abPlanStatus").textContent = plan ? "Frozen plan · " + plan.slice(0, 8) : "";
    $("abPlan").textContent = plan ? "Clear plan" : "Load plan";
  }

  function bind() {
    return {digest: control.digest, settings: control.track.settings,
      hysteresis: control.lighting.hysteresis, variant: variant()};
  }
  function canCompare() {
    if (rampStart !== null) message("Finish or cancel the current ramp first.");
    else if (!isRating($("abGlobal").valueAsNumber)) message("Rate the track from 1 to 10.");
    else if (!passages.length) message("Add at least one rated passage.");
    else if ($("abEnd").value || $("abRating").value) message("Add the pending passage or clear its end and rating.");
    else if (!validVariant(variant())) message("Choose a target between −100 and +10 LUFS.");
    else return true;
    return false;
  }

  function updatePanel() {
    $("abPhase").textContent = revealed ? "3 · Results" : challenger ? "2 · Compare" : "1 · Blind ratings";
    $("abStatus").textContent = revised ? "Practice only · start A/B before opening a fresh recording for blind ratings"
      : plan ? "Frozen comparison" : "Calibration";
    $("abStatus").classList.toggle("gold", revised);
    $("abBlind").hidden = Boolean(challenger);
    $("abPreview").hidden = !challenger;
    $("abGuide").hidden = $("abReveal").hidden = revealed;
    $("abTiming").disabled = $("abIntensity").disabled = revealed;
    $("abResults").hidden = !revealed;
    $("abSave").disabled = !revealed && Boolean(challenger || plan);
    $("abSave").title = $("abSave").disabled ? "Reveal both judgments before saving an evaluation." : "";
    renderPassages();
  }

  function reset() {
    control = result;
    challenger = loop = null;
    revealed = unsaved = false;
    revised = exposed.has(control.digest);
    assignment = crypto.getRandomValues(new Uint8Array(1))[0] < 128 ? "A" : "B";
    passages = [];
    for (const id of ["abGlobal", "abNote", "abRating", "abEnd", "abIntensity", "abTiming"]) $(id).value = "";
    $("abStart").value = "0";
    $("abComplete").checked = false;
    $("blind").checked = true;
    if (plan && !sameSettings(planSettings)) configure(variant(), null);
    message();
    updatePanel();
  }

  $("abToggle").onclick = async () => {
    if (active()) {
      if (unsaved && !confirm("Close this review and discard unsaved ratings?")) return;
      result = control;
      panel.hidden = true;
      $("blind").checked = previousBlind;
      control = challenger = loop = null;
      revealed = unsaved = false;
    } else {
      if (!result.lighting && !await ensureLighting()) return;
      previousBlind = blind();
      panel.hidden = false;
      reset();
      panel.scrollIntoView({block: "nearest"});
    }
    $("abToggle").setAttribute("aria-expanded", String(active()));
    $("abToggle").textContent = active() ? "Close A/B" : "A/B review";
    tab = blind() ? "manual" : "detected";
    refresh();
  };
  panel.addEventListener("input", event => {
    if (event.target.type !== "file") changed();
  });
  for (const id of ["abIntensity", "abTiming"]) {
    $(id).add(new Option("Choose…", ""));
    votes.forEach((v, i) => $(id).add(new Option(["A", "B", "Equivalent", "Unsure"][i], v)));
  }

  async function fetchCandidate(payload) {
    const response = await fetch("/compare", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({...payload, device: control.device})
    });
    if (response.status === 409) throw new Error("Session changed. Check for other tabs and reopen the recording.");
    if (!response.ok) throw new Error("Comparison failed. Check the analysis settings and server.");
    const data = await response.json();
    return {...control, ...data, stages: data.lighting.energy.flow.map(p => [p.time, p.level])};
  }

  function show(letter) {
    $("blind").checked = false;
    result = assignment === letter ? challenger : control;
    for (const id of ["A", "B"]) $("ab" + id).setAttribute("aria-pressed", String(id === letter));
    if (revealed) {
      for (const id of ["A", "B"]) $("abLevel" + id).classList.toggle("active", id === letter);
    }
    refresh();
  }
  $("abA").onclick = () => show("A");
  $("abB").onclick = () => show("B");
  $("abLock").onclick = async () => {
    if (!canCompare()) return;
    try {
      setBusy(true);
      message("Preparing previews…", true);
      challenger = await fetchCandidate(bind());
      changed();
      updatePanel();
      tab = "detected";
      show("A");
    } catch (error) {
      message(error.message);
    } finally {
      setBusy(false);
      refresh();
    }
  };

  $("abRevise").onclick = () => {
    if (!confirm("Revising after preview makes this a practice review. Continue?")) return;
    revised = true;
    revealed = false;
    challenger = null;
    result = control;
    $("abIntensity").value = $("abTiming").value = "";
    $("blind").checked = true;
    changed();
    updatePanel();
    refresh();
  };

  function drawOverlay(x, y) {
    if (!revealed) return;
    const other = result === control ? challenger : control;
    ctx.save();
    ctx.strokeStyle = "#b7a4ff";
    ctx.lineWidth = 2;
    ctx.setLineDash([6, 4]);
    ctx.beginPath();
    if (lightingView()) {
      let previous = other.stages[0][1];
      for (const [s, level] of other.stages) {
        ctx.lineTo(x(s), y(previous));
        ctx.lineTo(x(s), y(level));
        previous = level;
      }
    } else {
      for (const [s, level] of other.curve) ctx.lineTo(x(s), y(level));
    }
    ctx.stroke();
    ctx.restore();
  }

  function results() {
    const metrics = challenger.metrics, v = variant();
    const boosts = [v.onset && "rhythm", v.kick && "kick", v.bass && "bass"].filter(Boolean);
    const description = v.fraction * 100 + "% at " + v.target_lufs + " LUFS"
      + (boosts.length ? " · +10% " + boosts.join(", ") : "");
    const levels = $("abLevels"), details = $("abDetails");
    levels.replaceChildren();
    details.replaceChildren();
    const ranges = $("abComplete").checked ? regionsOf(passages) : [];

    for (const letter of ["A", "B"]) {
      const isCandidate = assignment === letter;
      const data = isCandidate ? challenger : control;
      const score = isCandidate ? metrics.candidate : metrics.control;
      const globalLevel = (lightingView() ? data.lighting : data.track).energy.global_level;
      node(levels, "strong", letter + " · " + (isCandidate ? description : "v0.2.0")
        + " · " + showLevel(globalLevel) + "/10").id = "abLevel" + letter;
      node(details, "p", letter + " · Level 9 for " + score.level_9_s.toFixed(2)
        + " s · Level 10 for " + score.level_10_s.toFixed(2) + " s · " + score.switches
        + " switches · " + score.rapid_reversals_s.length + " rapid reversals");
      if (!ranges.length) continue;
      for (const range of ranges) {
        // Never pair marks across an unannotated gap.
        const eligible = e => range.start_s <= e.start_s && e.end_s <= range.end_s;
        const references = marks.filter(eligible);
        const {pairs, extras} = compareMarks(data.lighting.energy.changes.filter(eligible), references);
        const offTarget = [...pairs.values()].filter(p => !p.ok).length;
        node(details, "p", letter + " · " + clock(range.start_s) + " – " + clock(range.end_s)
          + " · " + offTarget + " off target · " + (references.length - pairs.size)
          + " missed · " + extras.length + " extra lighting events");
        for (const mark of references) {
          const pair = pairs.get(mark);
          const timing = pair ? signed(pair.start) + " s"
            + (mark.kind === "ramp" ? " / " + signed(pair.end) + " s" : "") : "missed";
          button(details, letter + " · " + clock(mark.start_s) + " · " + mark.kind + " · "
            + timing, () => seek(mark.start_s));
        }
        for (const e of extras) {
          button(details, letter + " · " + clock(e.start_s) + " · extra " + e.kind, () => seek(e.start_s));
        }
      }
    }
    if (!ranges.length) node(details, "p", "Timing against marks requires fully annotated passages.");
    $("abSummary").textContent = "Solid = active · Dashed = alternate · "
      + (metrics.lighting_identical ? "Identical held lighting levels." : "Lighting vs v0.2.0 · "
        + metrics.added.length + " added · " + metrics.lost.length + " lost · " + metrics.shifted.length + " shifted crossings.");
    const d = challenger.diagnostics;
    node(details, "p", "Trial score offset " + signed(d.gain_db) + " dB · "
      + (metrics.detector_identical ? "Detector timing preserved" : "Detector timing changed")
      + (metrics.trends_changed ? " · Trends changed" : " · Trends unchanged"));
    for (const width of ["short", "long"]) {
      const percent = key => (100 * d[width + "_" + key]).toFixed(1) + "%";
      node(details, "p", "Activity ceiling (" + width + ") · " + percent("activity_ceiling")
        + " before · " + percent("new_activity_ceiling") + " newly saturated · "
        + percent("score_ceiling") + " of windows at energy 10");
    }
    for (const [label, times] of [
      ["Lost lighting event", metrics.lost_visible_s],
      ["New lighting event", metrics.added_visible_s],
      ["Reversed lighting event", metrics.reversed_visible_s],
      ["Collapsed energy change", metrics.collapsed_events],
      ["Reversed energy change", metrics.reversed_events]
    ]) {
      for (const t of times) button(details, clock(t) + " · " + label, () => seek(t));
    }
    for (const type of ["added", "lost", "shifted"]) {
      for (const event of metrics[type]) {
        const shift = type === "shifted" ? " · " + signed(event.shift_s) + " s" : "";
        button(details, clock(event.time_s) + " · " + type + " · " + event.direction + " through "
          + event.threshold + shift, () => seek(event.time_s));
      }
    }
  }

  $("display").addEventListener("change", () => {
    if (revealed) {
      results();
      const current = result === challenger ? assignment : assignment === "A" ? "B" : "A";
      $("abLevel" + current).classList.add("active");
    }
  });

  $("abReveal").onclick = () => {
    if (!$("abIntensity").value || !$("abTiming").value) return message("Choose both preferences before revealing.");
    revealed = true;
    changed();
    results();
    updatePanel();
    show(result === challenger ? assignment : assignment === "A" ? "B" : "A");
  };

  // A local review is separate from all three of the regular listening room exports.
  $("abSave").onclick = () => {
    if (!canCompare()) return;
    saveJSON({
      format: "soniccontour-review-1", ...bind(), plan_id: plan, candidate: assignment,
      global_rating: $("abGlobal").valueAsNumber, passages, marks,
      regions: $("abComplete").checked ? regionsOf(passages) : [],
      volume_note: $("abNote").value, edited: revised,
      intensity_vote: $("abIntensity").value || null, timing_vote: $("abTiming").value || null
    }, ".review.json");
    unsaved = dirty = false;
    updateUnloadGuard();
    message("Review saved.", true);
  };

  function sameSettings(data) {
    const expected = control.track.settings;
    return data.hysteresis === control.lighting.hysteresis
      && Object.keys(expected).length === Object.keys(data.settings).length
      && Object.keys(expected).every(key => JSON.stringify(data.settings[key]) === JSON.stringify(expected[key]));
  }
  const planId = value => typeof value === "string" && /^[0-9a-f]{64}$/.test(value);
  function validate(data, isPlan) {
    if (data.format !== (isPlan ? "soniccontour-plan-1" : "soniccontour-review-1")
        || !validVariant(data.variant) || !((!isPlan && data.plan_id === null) || planId(data.plan_id))) {
      throw new Error("Invalid format, variant or plan ID.");
    }
    if (!sameSettings(data)) throw new Error("Detection settings differ. Match them and reanalyze before loading.");
    if (isPlan) return;
    if (data.digest !== control.digest) throw new Error("This review belongs to a different recording.");
    if (plan && (plan !== data.plan_id || Object.entries(variant()).some(([k, v]) => data.variant[k] !== v))) {
      throw new Error("This review does not match the loaded plan.");
    }
    const items = data.passages;
    if (!isRating(data.global_rating) || !Array.isArray(items) || !items.length || !items.every(validPassage)
        || new Set(items.map(rangeId)).size !== items.length || !Array.isArray(data.marks) || !data.marks.every(validMark)
        || !Array.isArray(data.regions) || !data.regions.every(validRange)
        || (data.regions.length && JSON.stringify(regionsOf(data.regions)) !== JSON.stringify(regionsOf(items)))
        || typeof data.volume_note !== "string" || data.volume_note.length > 500 || typeof data.edited !== "boolean"
        || !["A", "B"].includes(data.candidate)
        || !((data.timing_vote === null && data.intensity_vote === null)
          || (votes.includes(data.timing_vote) && votes.includes(data.intensity_vote)))) {
      throw new Error("Check ratings, passages, marks and votes in this review.");
    }
  }

  async function restore(file, isPlan) {
    if (file.size > 1024 * 1024) return message("Choose a JSON file up to 1 MiB.");
    setBusy(true);
    try {
      const data = JSON.parse(await file.text());
      validate(data, isPlan);
      if (isPlan) {
        configure(data.variant, data.plan_id);
        if (passages.length || $("abGlobal").value) changed();
        message();
        updatePanel();
        return;
      }
      if ((dirty || unsaved || rampStart !== null) && !confirm("Replace unsaved ratings and marks?")) return;
      const complete = data.intensity_vote !== null;
      const next = complete ? await fetchCandidate({
        digest: data.digest, settings: data.settings, hysteresis: data.hysteresis, variant: data.variant
      }) : null;
      // Restore from the original analysis even if the second preview is selected.
      result = control;
      reset();
      configure(data.variant, data.plan_id);
      challenger = next;
      revealed = complete;
      assignment = data.candidate;
      revised = data.edited || (!complete && revised);
      passages = data.passages.map(({start_s, end_s, rating}) => ({start_s, end_s, rating}));
      marks = data.marks.map(({start_s, end_s, kind}) => ({start_s, end_s, kind}));
      rampStart = null;
      dirty = false;
      $("abGlobal").value = data.global_rating;
      $("abComplete").checked = Boolean(data.regions.length);
      $("abNote").value = data.volume_note;
      $("abIntensity").value = data.intensity_vote || "";
      $("abTiming").value = data.timing_vote || "";
      updatePanel();
      if (complete) {
        results();
        show("A");
      }
    } catch (error) {
      message(error instanceof TypeError || error instanceof SyntaxError ? "Invalid comparison file." : error.message);
    } finally {
      setBusy(false);
      refresh();
    }
  }
  $("abLoad").onclick = () => $("abFile").click();
  $("abPlan").onclick = () => {
    if (!plan) return $("abPlanFile").click();
    configure(variant(), null);
    if (passages.length || $("abGlobal").value) changed();
    updatePanel();
  };
  pick("abFile", file => restore(file, false));
  pick("abPlanFile", file => restore(file, true));

  return {
    get active() { return active(); },
    get unsaved() { return unsaved; },
    get locked() { return Boolean(challenger); },
    changed, wrapLoop, drawOverlay,
    loaded() {
      if (active()) reset();
    },
    observe() {
      if (!blind()) exposed.add(result.digest);
    },
    onSeek(t) {
      if (loop && (t < loop.start_s || t >= loop.end_s)) selectLoop(null);
    }
  };
})();
