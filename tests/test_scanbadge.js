"use strict";
/* The scan badge says "finished" only when the scan is finished. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const read = (rel) => fs.readFileSync(path.join(__dirname, "..", rel), "utf8");

const nodes = {};
const document = { getElementById: (id) => (nodes[id] = nodes[id] || {}) };
const ctx = { document, console };
vm.createContext(ctx);
vm.runInContext(read("static/scanbadge.js"), ctx);
const tables = read("static/tables.js");
const from = tables.indexOf("function scanCoverageText");
vm.runInContext(tables.slice(from, tables.indexOf("function drawRecentNote")), ctx);

const live = [{ market: "US", state: "live", scanned: 480, missing: 0 }];
const done = { checkedAt: 1000, nextScanAt: 1900, pending: false, markets: live };
const kind = (over, failed) => ctx.scanBadgeState({ ...done, ...over }, failed).kind;
const title = (over, failed) => ctx.scanBadgeState({ ...done, ...over }, failed).title;

assert.equal(kind({}), "done");
assert.match(ctx.scanBadgeState(done).text, /Finished .*Next scan about /);
assert.equal(kind({ pending: true }), "scanning");
assert.equal(kind({ pending: true, cached: true, staleError: "x" }), "scanning");
assert.equal(kind({ pending: true, checkedAt: null }), "scanning");
assert.match(title({ staleError: "x" }), /failed/);
assert.match(title({ phWaiting: true }), /Almost/);
assert.equal(kind({ cached: true }), "warn");
assert.match(title({ markets: [{ market: "US", state: "offline", missing: 0 }] }), /gaps/);
assert.match(title({ markets: [{ market: "US", state: "partial", missing: 2 }] }), /gaps/);
assert.match(title({}, true), /reach/);

ctx.drawScanBadge(done);
assert.equal(nodes.scanBadge.className, "scan-badge is-done");
ctx.drawScanBadge(null, true);
assert.equal(nodes.scanBadge.className, "scan-badge is-warn");

// The count explains the names it left out instead of ending short.
const count = { checkedAt: 1000, rows: [{}, {}], markets: live, health: [{ market: "US", judged: 478 }],
  stats: { US: { stale: [{ ticker: "ATKR" }, { ticker: "IRDM" }] } } };
assert.equal(ctx.scanCoverageText(count),
  "2 bullish listed · all 480 checked · 2 skipped, prices stopped updating (ATKR, IRDM)");
const silent = { ...count, markets: [{ ...live[0], state: "partial", missing: 2 }], health: [{ market: "US", judged: 476 }] };
assert.match(ctx.scanCoverageText(silent), /478 of 480 checked · 2 did not answer · 2 skipped/);
assert.match(ctx.scanCoverageText({ ...count, stats: {} }), /478 of 480 checked/);

console.log("scan badge: ok");
