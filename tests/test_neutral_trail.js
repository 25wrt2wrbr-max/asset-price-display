"use strict";
// Neutral stop: the level is the neutral flip price, moves both ways with it,
// and rings on a settled close at or past it.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");

const saved = new Map();
const ctx = vm.createContext({
  localStorage: { getItem: (k) => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v) },
  document: { getElementById: () => null, title: "t", addEventListener() {} },
  state: { data: null }, rung: [],
});
for (const f of ["../export/trend.js", "../static/alarms.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, f), "utf8"), ctx);
}
vm.runInContext("ringAlarm = (a) => rung.push(a.symbol); redrawChartForAlarm = () => {};", ctx);
const run = (code) => vm.runInContext(code, ctx);

function walk(n, step) {
  const c = [];
  for (let i = 0; i < n; i++) c.push(100.0 * Math.pow(1 + step, i));
  return c;
}
const DAY = 86400;
const data = (closes, basis = "close") => ({ symbol: "AAA", lastBarBasis: basis,
  points: closes.map((c, i) => ({ t: DAY * (i + 1), c })) });

const c = walk(63, 0.004);
const lvl = ctx.neutralStopLevel(c, "bullish");
assert.ok(Number.isFinite(lvl) && lvl < c[c.length - 1]);
const d0 = data(c);
const a = ctx.addAlarm(d0, lvl, "", true, false, 1, "bullish");
assert.equal(a.flipTrail, "bullish");
assert.equal(a.onClose, true);
assert.equal(a.side, "below");
assert.equal(a.afterT, DAY * 63);
assert.equal(a.needLabel, null);

// A higher close lifts the stop, never fires it.
ctx.checkAlarms(data(c.concat([c[c.length - 1] * 1.03])));
const raised = run("alarms[0].target");
assert.ok(raised > lvl);
assert.equal(run("alarms[0].fired"), null);
assert.deepEqual(ctx.rung, []);

// A live bar below the stop does not fire; a settled close past it does.
const lower = c.concat([c[c.length - 1] * 1.03, raised * 0.95]);
ctx.checkAlarms(data(lower, "live"));
assert.equal(run("alarms[0].fired"), null);
ctx.checkAlarms(data(lower));
assert.equal(run("alarms[0].fired.close"), true);
assert.deepEqual(ctx.rung, ["AAA"]);
assert.match(ctx.alarmMessage(run("alarms[0]")), /neutral stop/);

// The armed flip level must be a neutral flip on the badge's side.
assert.equal(ctx.neutralStopSpec({ trend: { label: "bullish" }, flip: { down: { price: 90, to: "neutral" } } }).target, 90);
assert.equal(ctx.neutralStopSpec({ trend: { label: "bullish" }, flip: { down: { price: 90, to: "bearish" } } }), null);
assert.equal(ctx.neutralStopSpec({ trend: { label: "neutral" }, flip: { up: { price: 110, to: "bullish" } } }), null);

// A heavy dump lowers the neutral flip price, and the stop follows it down.
run("alarms = []; rung.length = 0;");
const crash = [100.0, 103.1712, 104.3044, 104.745, 105.6315, 105.9813, 104.985, 105.9747, 107.8659, 110.0723, 115.7781, 115.0225, 116.5529, 117.6612, 118.8496, 122.4269, 120.8525, 123.8682, 125.6901, 131.272, 132.8312, 132.2174, 137.7451, 135.4613, 132.3597, 128.547, 126.4575, 124.3867, 124.1037, 128.0304, 132.251, 135.7516, 135.3901, 131.942, 137.2275, 142.5585, 145.6252, 141.973, 140.0762, 141.7968, 141.7618, 141.0788, 139.3154, 131.2353, 124.9088, 127.9526, 130.9512, 131.6494, 141.2445, 143.2664, 149.8943, 151.9501, 159.966, 163.6155, 161.5403, 156.7619, 160.4293, 160.5346, 161.7901, 158.0011, 156.3967, 155.924, 156.9697, 156.5877, 163.6856, 166.2443, 169.6577, 170.5453, 173.3536, 176.9295];
const lc = ctx.neutralStopLevel(crash, "bullish");
ctx.addAlarm(data(crash), lc, "", true, false, 1, "bullish");
const dumped = crash.concat([crash[crash.length - 1] * 0.9097]);
const lc2 = ctx.neutralStopLevel(dumped, "bullish");
assert.ok(lc2 < lc);
ctx.checkAlarms(data(dumped));
assert.ok(Math.abs(run("alarms[0].target") - lc2) < 1e-9);
assert.equal(run("alarms[0].fired"), null);

// Bearish case: the stop follows the level down as the price falls.
run("alarms = []; rung.length = 0;");
const cb = walk(63, -0.004);
const lb = ctx.neutralStopLevel(cb, "bearish");
assert.ok(Number.isFinite(lb) && lb > cb[cb.length - 1]);
const ab = ctx.addAlarm(data(cb), lb, "", true, false, 1, "bearish");
assert.equal(ab.side, "above");
const lowerB = cb.concat([cb[cb.length - 1] * 0.97]);
ctx.checkAlarms(data(lowerB));
const lowered = run("alarms[0].target");
assert.ok(lowered < lb);
ctx.checkAlarms(data(lowerB.concat([lowered * 1.03])));
assert.equal(run("alarms[0].fired.close"), true);
assert.deepEqual(ctx.rung, ["AAA"]);
console.log("test_neutral_trail ok");
