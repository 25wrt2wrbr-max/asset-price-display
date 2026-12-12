"use strict";
// Price lines: plain chart levels, kept per asset, saved, never alarms.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const saved = new Map();
const localStorage = { getItem: (k) => saved.get(k) ?? null, setItem: (k, v) => saved.set(k, v) };
function open() {
  const ctx = vm.createContext({ localStorage, document: { getElementById: () => null } });
  vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/pricelines.js"), "utf8"), ctx);
  vm.runInContext("loadPriceLines();", ctx);
  return ctx;
}
let app = open();
assert.equal(app.addPriceLine("BTC-USD", "abc"), null);
const a = app.addPriceLine("BTC-USD", 100000);
app.addPriceLine("btc-usd", 90000);
app.addPriceLine("BTC-USD", 100000);            // same price twice: kept once
app.addPriceLine("AAPL", 200);
assert.equal(app.priceLinesFor("BTC-USD").map((l) => l.price).join(), "90000,100000");
assert.equal(app.priceLinesFor("AAPL").length, 1);
assert.equal(saved.has("apd-alarms"), false);   // never written as an alarm

app = open();                                   // reload: lines survive
assert.equal(app.priceLinesFor("BTC-USD").length, 2);
assert.equal(app.removePriceLine(a.id), true);
assert.equal(app.priceLinesFor("BTC-USD").map((l) => l.price).join(), "90000");
assert.equal(open().priceLinesFor("BTC-USD").length, 1);

// Levels near the price widen the scale; a far one does not.
assert.equal(app.markRange(40, 80, [28, 61, 1000]).join(), "28,80");
// Tags never touch, stay inside the plot, and keep the order of their prices.
const ys = app.layoutTags([380, 379, 384, 380, 30], 17, 26, 384);
const sortedYs = [...ys].sort((x, y) => x - y);
for (let i = 1; i < sortedYs.length; i++) assert.ok(sortedYs[i] - sortedYs[i - 1] >= 17 - 1e-9);
assert.ok(sortedYs[0] >= 26 && sortedYs.at(-1) <= 384);
assert.ok(ys[1] < ys[0] && ys[0] < ys[2]);
assert.equal(ys[4], 30);
app.formatPrice = (v, d) => d.currency + " " + v;
const native = { symbol: "SAMPLE", currency: "USD" };
const peso = { ...native, currency: "PHP", peso: { rate: 51 } };
const holding = { symbol: "sample", currency: "USD", shares: 2, avgCost: 10 };
assert.equal(app.holdingCostMark(native, native, [holding]).text, "Cost USD 10");
assert.equal(app.holdingCostMark(native, peso, [holding]).level, 510);
assert.equal(app.holdingCostMark(native, native, [{ ...holding, currency: "EUR" }]), null);
assert.equal(app.holdingCostMark(native, native, [{ ...holding, symbol: "OTHER" }]), null);
console.log("test_pricelines ok");
