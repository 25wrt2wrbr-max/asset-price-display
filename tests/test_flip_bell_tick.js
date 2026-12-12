"use strict";
// Flip bells on a PSE name snap to a tick on the far side of the flip, so the
// bell rings only at a close able to turn the label.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const ctx = vm.createContext({ localStorage: { getItem: () => null, setItem() {} },
  document: { getElementById: () => null, title: "t", addEventListener() {} },
  state: { data: null }, setInterval() {} });
for (const f of ["psefees.js", "alarms.js", "pricelines.js"]) {
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../static", f), "utf8"), ctx);
}
const fmt = (p) => p.toFixed(2);
// Ticks are 0.02 between 10 and 20 pesos.
const pse = { symbol: "PSE:ALI", currency: "PHP", trend: { label: "neutral" }, points: [{ c: 10.01 }],
  flip: { down: { price: 10.013, to: "bearish" }, up: { price: 10.007, to: "bullish" } } };
const bells = ctx.flipBellSpecs(pse, fmt, []);
const down = bells.find((b) => b.side === "down"), up = bells.find((b) => b.side === "up");
assert.equal(down.target, 10.0, "down flip rounds down, at or below the flip");
assert.equal(up.target, 10.02, "up flip rounds up, at or above the flip");
assert.ok(down.target <= 10.013 && up.target >= 10.007);
// A plain alarm still snaps to the nearest tick, and a non-PSE flip is untouched.
assert.equal(ctx.snapAlarmTarget(pse, 10.013), 10.02);
const us = ctx.flipBellSpecs({ ...pse, symbol: "AAPL", currency: "USD" }, fmt, []);
assert.equal(us.find((b) => b.side === "down").target, 10.013);
// The alarm a bell click stores keeps the snapped tick.
const stored = ctx.addAlarm(pse, down.target, "", true);
assert.equal(stored.target, 10.0);
console.log("test_flip_bell_tick ok");
