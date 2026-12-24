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
const crash = [100.0, 102.3771, 101.4595, 102.7088, 103.3723, 103.8563, 106.325, 105.096, 105.5696, 106.1197, 104.8641, 105.5992, 105.5331, 103.4782, 101.9442, 101.9617, 101.9134, 104.4831, 102.4373, 102.5012, 104.2529, 104.173, 104.8366, 104.3998, 104.1205, 105.1394, 107.2715, 108.7123, 107.713, 108.4466, 106.9268, 104.2569, 104.4715, 105.1655, 103.97, 103.7894, 104.9838, 107.2504, 106.8279, 106.8746, 107.8738, 107.797, 108.2165, 109.762, 111.0804, 114.0561, 114.851, 117.1422, 120.4921, 120.7161, 121.0737, 121.3643, 121.4936, 123.6772, 124.44, 123.0715, 123.3773, 124.0829, 123.5697, 121.6019, 123.0002, 125.1245, 124.722, 121.3383, 122.0421, 124.9313, 125.4533, 126.3541, 125.8578, 127.7156];
const lc = ctx.neutralStopLevel(crash, "bullish");
ctx.addAlarm(data(crash), lc, "", true, false, 1, "bullish");
const dumped = crash.concat([crash[crash.length - 1] * 0.95]);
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
