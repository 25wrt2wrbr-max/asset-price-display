"use strict";
const assert = require("node:assert/strict");
const { PESO_PAIRS, stripQuote, loadMarketStrips } = require("../static/marketstrips.js");
const data = { trend: {label: "bearish"}, points: [{c: 55}] };
assert.deepEqual(PESO_PAIRS.map((p) => p.symbol), ["USDPHP=X", "JPYPHP=X", "EURPHP=X", "CNYPHP=X", "SGDPHP=X"]);
assert.deepEqual(stripQuote(data), {label: "bearish", price: 55});
for (const bad of [{cached: true}, {staleDays: 4}, {trend: null}, {points: []}]) {
  assert.equal(stripQuote({...data, ...bad}), null);
}
function container() {
  return {children: [], dataset: {}, append(el) { this.children.push(el); }};
}
const boxes = {pesoPairs: container(), treasuryTenors: container()};
global.document = {
  getElementById: (id) => boxes[id],
  createElement: () => ({setAttribute() {}, addEventListener(name, fn) {this[name] = fn;}}),
};
global.glanceSpan = (_, text) => ({textContent: text});
global.getChart = async (symbol) => {
  if (symbol === "JPYPHP=X") throw Error("offline");
  return data;
};
global.TREND_GLYPH = {bearish: "▼"};
global.badgePhrase = (trend) => trend.label;
global.formatPrice = String;
let opened;
global.loadChart = (symbol) => { opened = symbol; };
(async () => {
  await loadMarketStrips();
  await loadMarketStrips();
  const cells = boxes.pesoPairs.children;
  assert.equal(cells.length, 6);
  assert.equal(cells[1].textContent, "USD/PHP ▼");
  assert.equal(cells[2].textContent, "JPY/PHP —");
  cells[5].click();
  assert.equal(opened, "SGDPHP=X");
  const tenors = boxes.treasuryTenors.children.slice(1);
  assert.equal(tenors.length, 7);
  assert.deepEqual(tenors.map((button) => {
    button.click();
    assert.equal(button.className, "triage-chip bearish");
    return opened;
  }), ["ZT=F", "Z3N=F", "ZF=F", "ZN=F", "TN=F", "ZB=F", "UB=F"]);
  console.log("Market strips passed");
})().catch((e) => { console.error(e); process.exitCode = 1; });
