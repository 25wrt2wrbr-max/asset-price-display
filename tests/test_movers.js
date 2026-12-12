"use strict";
// Moved most today: largest one-day moves first, either way, top five.
const assert = require("node:assert/strict");
const path = require("node:path");
const { moverRows, moverHover } = require(path.join(__dirname, "..", "static", "movers.js"));
const watch = ["A", "B", "C", "D", "E", "F", "G"].map((s) => ({ symbol: s }));
const pct = { A: 0.5, B: -3.2, C: 1.1, D: null, E: 2.0, F: -0.2, G: 7.4 };
const quotes = Object.fromEntries(Object.entries(pct).map(([s, p]) => [s, { p, data: { trend: { label: p > 0 ? "bullish" : "bearish" } } }]));
const rows = moverRows(watch, quotes, (q) => (q ? q.p : null), 5);
assert.deepEqual(rows.map((r) => r.symbol), ["G", "B", "E", "C", "A"]);
assert.equal(rows[1].pct, -3.2);
assert.equal(rows[0].label, "bullish");
assert.equal(moverRows(watch, quotes, () => null, 5).length, 0);
assert.equal(moverRows([], quotes, (q) => q.p, 5).length, 0);
// A tie keeps a steady order.
const tie = moverRows([{ symbol: "Z" }, { symbol: "Y" }], { Z: { p: 1 }, Y: { p: -1 } }, (q) => q.p, 5);
assert.deepEqual(tie.map((r) => r.symbol), ["Y", "Z"]);
assert.match(moverHover({ name: "Bravo", pct: -3.2, label: null }), /^Bravo: down 3.20% .*no label yet/);
// Old moves never count as today's: a disk copy or a stopped series is left out.
const old = { A: { p: 9, data: { cached: true } }, B: { p: -8, data: { staleDays: 4 } },
  C: { p: 7, data: { stale: true } }, D: { p: 1, data: {} } };
assert.deepEqual(moverRows(["A", "B", "C", "D"].map((s) => ({ symbol: s })), old, (q) => q.p, 5)
  .map((r) => r.symbol), ["D"]);
console.log("test_movers ok");
