"use strict";
const assert = require("assert");
const path = require("path");
const fees = require(path.join(__dirname, "..", "static", "psefees.js"));
const pack = require(path.join(__dirname, "..", "static", "deskpack.js"));

const holding = { shares: 2 };
const fresh = { currency: "USD", trend: { label: "bullish" }, points: [{ c: 10 }] };
assert.equal(pack.holdingAllocation([{ holding, data: fresh }], new Map([["USD", 1]])).covered, 1);
for (const stale of [{ cached: true }, { staleDays: 0 }, { stale: 1 }]) {
  assert.equal(pack.holdingAllocation([{ holding, data: { ...fresh, ...stale } }], new Map([["USD", 1]])).covered, 0);
}

assert.strictEqual(fees.pseBoardLot(49.95), 100);
assert.strictEqual(fees.pseBoardLot(5000), 5);

assert.strictEqual(pack.pseSettleDate("2026-11-20"), "2026-11-24"); // Fri → Tue
assert.strictEqual(pack.pseSettleDate("2026-11-24"), "2026-11-26"); // Mon → Wed
const hol = new Set(["2026-11-26"]);
assert.strictEqual(pack.pseSettleDate("2026-11-24", hol), "2026-11-27");

// Stop pills read the planner's lots and the fee-aware stop loss.
global.pseStopLoss = fees.pseStopLoss;
{
  const peso = (x) => "P" + x.toFixed(2);
  const plan = fees.pseCashPlan(100_295, 5);
  assert.strictEqual(plan.shares, 20000);
  const parts = pack.stopPillParts(plan, "4.80", 5, peso);
  assert.deepStrictEqual(parts.pills.map((p) => p.text), ["20,000 sh", "−P4674.20", "−4.66%"]);
  assert.match(parts.hover, /P95620\.80 after fees/);
  assert.strictEqual(pack.stopPillParts(plan, "", 5, peso), null);
  assert.match(pack.stopPillParts(plan, "5.10", 5, peso).note, /not below/);
  assert.match(pack.stopPillParts(plan, "abc", 5, peso).note, /above zero/);
  assert.match(pack.stopPillParts(plan, "4.805", 5, peso).hover, /snapped down/);
}

const quiet = pack.morningPulseLines({ freshTurns: [], alarms: { fired: [] }, markets: [] });
assert.ok(quiet[0].toLowerCase().includes("quiet"));

const busy = pack.morningPulseLines({
  freshTurns: [{ ticker: "ALI" }],
  alarms: { fired: [{ symbol: "PSE:GLO" }] },
  markets: [{ market: "crypto", state: "offline" }],
});
assert.equal(busy.length, 3);

const gap = pack.overnightGapText([
  { symbol: "ES", gapPct: 0.42 },
  { label: "NQ", pct: -0.31 },
]);
assert.match(gap, /ES/);
assert.match(gap, /NQ/);

const words = pack.chartInWords({
  name: "Apple",
  symbol: "AAPL",
  trend: { label: "bullish", score: 0.41 },
  points: [{ c: 100 }, { c: 110 }],
});
assert.match(words, /bullish/i);
assert.match(words, /10\.00%/);

assert.ok(pack.ASEAN_PRESETS.length >= 4);
assert.ok(pack.COMMO_SYMBOLS.some((row) => row[0] === "GC=F"));

// Desk mode: the full view is the default, a load never saves a choice,
// and only a click on Scan records one.
{
  const store = new Map();
  global.localStorage = {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
  };
  const classes = new Set();
  const btn = { dataset: {}, attrs: {}, listeners: [], textContent: "", title: "",
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(_t, fn) { this.listeners.push(fn); } };
  global.document = {
    body: { classList: { add: (c) => classes.add(c), remove: (...cs) => cs.forEach((c) => classes.delete(c)),
                         contains: (c) => classes.has(c) } },
    getElementById: (id) => (id === "modeToggle" ? btn : null),
  };
  store.set("apd-desk-mode", "scan");               // the old key, written by every load
  pack.wireModeToggle();
  assert.ok(classes.has("desk-focus") && !classes.has("desk-scan"), "full view by default");
  assert.strictEqual(store.get(pack.MODE_KEY), undefined, "loading saves nothing");
  assert.strictEqual(btn.attrs["aria-pressed"], "false");
  btn.listeners[0]();                                // click: scan on
  assert.ok(classes.has("desk-scan"));
  assert.strictEqual(store.get(pack.MODE_KEY), "scan");
  assert.strictEqual(btn.attrs["aria-pressed"], "true");
  assert.strictEqual(btn.textContent, "Scan");
  btn.listeners[0]();                                // click again: full view
  assert.ok(classes.has("desk-focus"));
  assert.strictEqual(store.get(pack.MODE_KEY), "focus");
  delete global.document;
  delete global.localStorage;
}

// The buy planner is rebuilt after a non-PSE chart hid it:
// PSE chart, then US chart, then PSE chart again shows the form again.
{
  const vm = require("vm");
  const fs = require("fs");
  const mk = () => ({ dataset: {}, hidden: false, children: [], textContent: "",
    append(c) { this.children.push(c); this.textContent = "x"; },
    addEventListener() {} });
  const root = mk(), body = mk();
  Object.defineProperty(body, "textContent", {
    get() { return this.children.length ? "x" : ""; },
    set(v) { if (v === "") this.children = []; }, configurable: true });
  const els = { buyPlanner: root, buyPlannerBody: body };
  const ctx = vm.createContext({
    localStorage: { getItem: () => null, setItem() {} },
    document: { getElementById: (id) => els[id] || null,
      createElement: () => ({ className: "", innerHTML: "", addEventListener() {} }) },
    state: { data: null }, setTimeout() {}, setInterval() {},
  });
  for (const f of ["psefees.js", "deskpack.js"]) {
    vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "static", f), "utf8"), ctx);
  }
  const pseChart = { symbol: "PSE:ALI", currency: "PHP", marketPrice: 30, points: [{ c: 30 }] };
  ctx.drawBuyPlanner(pseChart);
  assert.strictEqual(body.children.length, 1, "planner form drawn");
  ctx.drawBuyPlanner({ symbol: "AAPL", currency: "USD", marketPrice: 200, points: [{ c: 200 }] });
  assert.strictEqual(root.hidden, true);
  ctx.drawBuyPlanner(pseChart);
  assert.strictEqual(root.hidden, false);
  assert.strictEqual(body.children.length, 1, "planner form drawn again after a US chart");
}

console.log("deskpack: ok");
