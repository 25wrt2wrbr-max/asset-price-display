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
// Even in monochrome, a shared level has two lines and distinct tags.
function svgEl(type, attrs = {}) {
  return { type, attrs, children: [], append(...nodes) { this.children.push(...nodes); },
    getAttribute(k) { return attrs[k]; }, setAttribute(k, v) { attrs[k] = v; } };
}
Object.assign(app, { M: { top: 20, left: 20 }, IW: 400, IH: 300, PLOT_W: 520, svgEl });
const svg = svgEl("svg");
app.drawMarks(svg, [false, true].map(alarm => ({ alarm, level: 100, text: "100" })),
  { lo: 50, hi: 150, yOf: () => 140, endLabel: svgEl("text", { y: 180 }) });
const [line, alarm, lineTag, alarmTag] = svg.children;
assert.notEqual(line.attrs.y1, alarm.attrs.y1);
assert.doesNotMatch(lineTag.attrs.class, /alarm-tag/);
assert.match(alarmTag.attrs.class, /alarm-tag/);
assert.match(alarmTag.children.at(-1).textContent, /🔔/);
const css = fs.readFileSync(path.join(__dirname, "../static/app.css"), "utf8");
const contrast = css.split("@media (forced-colors: active), (prefers-contrast: more) {").at(1);
assert.match(contrast, /\.price-line \{[^}]*stroke-dasharray: none/);
assert.match(contrast, /\.alarm-line \{[^}]*stroke-dasharray: 9 6/);
assert.match(contrast, /\.alarm-tag rect \{ fill: CanvasText/);
assert.match(contrast, /\.alarm-tag text \{ fill: Canvas;/);
console.log("test_pricelines ok");
