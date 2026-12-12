// Trailing close stop: the level follows the highest settled close, never down.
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
vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/alarms.js"), "utf8"), ctx);
vm.runInContext("ringAlarm = (a) => rung.push(a.symbol); redrawChartForAlarm = () => {};", ctx);
const run = (code) => vm.runInContext(code, ctx);
const data = (closes, basis = "close") => ({ symbol: "AAA", lastBarBasis: basis, trend: { label: "bullish" },
  points: closes.map((c, i) => ({ t: i + 1, c })) });
ctx.data = data;

// A stop must start below the price.
assert.equal(run('addAlarm(data([100]), 101, "", true, true)'), null);
run('addAlarm(data([100]), 90, "", false, true)');
const a = () => run("alarms[0]");
assert.equal(a().onClose, true);
assert.equal(a().side, "below");
assert.ok(Math.abs(a().trail - 0.1) < 1e-12);

run("checkAlarms(data([100, 120]))");
assert.equal(a().high, 120);
assert.ok(Math.abs(a().target - 108) < 1e-9);
run("checkAlarms(data([100, 120, 110]))");          // a dip above the stop
assert.ok(Math.abs(a().target - 108) < 1e-9);
assert.equal(a().fired, null);
run('checkAlarms(data([100, 120, 110, 100], "live"))');   // forming bar: no call
assert.equal(a().fired, null);
run("checkAlarms(data([100, 120, 110, 107]))");
assert.equal(a().fired.price, 107);
assert.equal(ctx.rung.join(), "AAA");

// Arm again at the same level keeps the gap, from today's price.
run("state.data = data([100, 120, 110, 107])");
assert.equal(run("rearmAlarm(alarms[0].id, alarms[0].target)").ok, true);
assert.ok(Math.abs(a().target - 107 * 0.9) < 1e-9);
assert.equal(a().high, 107);
assert.equal(run("rearmAlarm(alarms[0].id, 200)").reason, "above");
// The list's box holds the level rounded: pressing Arm again keeps the gap.
run('alarms = []; state.data = null; addAlarm(data([100]), 90, "", false, true)');
run("checkAlarms(data([100, 105.37])); checkAlarms(data([100, 105.37, 94]))");
assert.ok(a().fired);
run("state.data = data([100, 105.37, 94])");
assert.equal(run("rearmAlarm(alarms[0].id, Number(alarmInputValue(alarms[0])))").ok, true);
assert.ok(Math.abs(a().trail - 0.1) < 1e-12);
assert.ok(Math.abs(a().target - 94 * 0.9) < 1e-9);
console.log("test_trail ok");

// ---- fired-alarm history: kept after the alarm is removed, 12 at most ----
run("logFirings(alarms)");
saved.delete("apd-alarm-history");
run('logFirings([{ id: "h", symbol: "AAA", target: 1, fired: { at: 5, price: 2, dir: "up" } }])');
run('logFirings([{ id: "h", symbol: "AAA", target: 1, fired: { at: 5, price: 2, dir: "up" } }])');
assert.equal(run("loadAlarmHistory().length"), 1);
for (let i = 6; i < 30; i++) run(`logFirings([{ id: "h", symbol: "AAA", target: 1, fired: { at: ${i}, price: 2, dir: "up" } }])`);
assert.equal(run("loadAlarmHistory().length"), 12);
assert.equal(run("loadAlarmHistory()[0].at"), 29);
console.log("alarm history ok");
const repeated = data([100, 106, 106]);
repeated.points[2].t = 2;
assert.equal(ctx.settledBars(repeated), null);
