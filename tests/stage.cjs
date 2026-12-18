// SPDX-License-Identifier: GPL-3.0-only
// Run with node tests/stage.cjs. All positions are synthetic source seconds.
"use strict";
const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const {join} = require("node:path");
const {runInNewContext} = require("node:vm");
const script = readFileSync(join(__dirname, "../examples/listening/choreography.js"), "utf8");
const {planStage, fixtureLevels} = runInNewContext(script + "\n({planStage, fixtureLevels})");

const point = (time, level, activity = 50) => ({time, level, activity});
const step = (time, before, after, persistent = true) => ({
  kind: "step", start_s: time, end_s: time, before, after, delta: after - before, persistent
});

// At 120 BPM the two-second break is four beats long. It keeps the scene.
const passage = {
  flow: [point(0, 7), point(2, 8), point(2.5, 7), point(4, 3), point(6, 9), point(12, 9)],
  changes: [step(4, 7, 3, false), step(6, 3, 9)], trends: []
};
// Even within a single palette band the entire rig should change shape.
// A neighboring excursion at the same activity must leave the fan alone.
const sameBand = planStage({
  flow: [point(0, 7), point(2, 8), point(2.5, 7), point(5, 5), point(7, 7)],
  changes: [step(5, 7, 5, false), step(7, 5, 7, false)], trends: []
});
assert.equal(sameBand(2.25).spread, sameBand(0).spread);
assert.equal(sameBand(2.25).fan, 0);
assert.equal(sameBand(5).palette, sameBand(7).palette);
assert.equal(sameBand(5).transition, "7 → 5");
assert.ok(sameBand(5).spread < .2 && sameBand(5).fan < -.75);
assert.ok(sameBand(7).spread > .9 && sameBand(7).fan > .75);
assert.equal(sameBand(9).fan, 0);
assert.equal(sameBand(9).spread, sameBand(0).spread);

const saved = JSON.stringify(passage);
const at = planStage(passage);
assert.equal(at(2.4).power, at(0).power);
assert.equal(at(2.4).accent, 0);
assert.equal(at(4).palette, at(0).palette);
assert.equal(at(4).cue, "Fall");
assert.equal(at(4).accent, at(4.9).accent);
assert.equal(at(5.9).accent, 0);
assert.equal(at(6).cue, "Rise");
assert.ok(at(4).power < at(3.9).power && at(6).power > at(5.9).power);
assert.notEqual(at(6).palette, at(0).palette);
const frame = at(6.1);
for (const t of [11, 0, 5, 4, 6, 7, 4]) at(t);
assert.deepEqual(at(6.1), frame);
assert.equal(JSON.stringify(passage), saved);

// A build has one continuous path and no extra cue at the intermediate stage.
const ramp = {...step(0, 3, 9), kind: "ramp", end_s: 8};
const build = planStage({flow: [point(0, 3), point(4, 6), point(8, 9),
    point(12, 5), point(16, 3), point(20, 5)],
  changes: [ramp, step(12, 9, 5), step(16, 5, 3), step(20, 3, 5)], trends: []});
for (const t of [1, 2, 3.99, 4, 6, 7.99]) {
  assert.equal(build(t).cue, "Build");
  assert.equal(build(t).accent, 0);
  assert.ok(build(t).power > build(t - .01).power);
  assert.ok(build(t).motion > build(t - .01).motion);
}
assert.ok(Math.abs(build(8).motion - build(7.999).motion) < .001);
assert.equal(build(0).fan, 0);
assert.ok(build(4).fan > 0 && build(4).fan < build(8).fan);
assert.ok(Math.abs(build(8).fan - build(7.999).fan) < .001);
assert.equal(build(10).fan, 0);
assert.equal(build(0).spot, 1);
assert.equal(build(10).spot, 0);
assert.equal(build(14).spot, 0);
assert.equal(build(18).spot, 1);
assert.equal(build(22).spot, 1);

const rhythm = planStage({flow: [point(0, 7, 0), point(4, 7, 100)], changes: [], trends: []});
assert.equal(rhythm(0).power, rhythm(4).power);
assert.equal(rhythm(2).travel, .5);
assert.equal(rhythm(4).travel, 2);
assert.ok(rhythm(0).motion < rhythm(4).motion);
const trend = planStage({...passage, trends: [{...ramp, kind: "trend"}]});
assert.equal(trend(2).cue, "Build");
assert.equal(trend(4).cue, "Fall");
assert.equal(trend(6).cue, "Rise");

// The five readouts follow their individual controls, including when paused.
const enabled = {pars: true, bars: true, heads: true, strobes: true, mirror: "auto"};
const quiet = build(0);
const levels = fixtureLevels(quiet, enabled);
assert.equal(levels.pars, quiet.spread);
assert.equal(levels.bars, quiet.activity);
assert.equal(levels.heads, quiet.motion);
assert.equal(levels.mirror, 1);
assert.equal(fixtureLevels(build(10), enabled).mirror, 0);
assert.equal(fixtureLevels(build(10), {...enabled, mirror: "1"}).mirror, 1);
assert.equal(fixtureLevels(quiet, {...enabled, mirror: "0"}).mirror, 0);
assert.ok(fixtureLevels(at(4), enabled).strobes < 0);
assert.ok(fixtureLevels(at(6), enabled).strobes > 0);
assert.equal(fixtureLevels(at(8), enabled).strobes, 0);
for (const name of ["pars", "bars", "heads", "strobes"]) {
  const muted = fixtureLevels(frame, {...enabled, [name]: false});
  assert.equal(muted[name], 0);
  assert.equal(muted.mirror, frame.spot);
}
