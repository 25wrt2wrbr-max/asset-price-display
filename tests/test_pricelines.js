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
console.log("test_pricelines ok");
