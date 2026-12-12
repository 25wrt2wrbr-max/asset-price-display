"use strict";
// Filipino words: whole phrases only, numbers untouched, English by default.
const assert = require("node:assert/strict");
const path = require("node:path");
const { wika, wikaFlipChip } = require(path.join(__dirname, "..", "static", "wika.js"));
assert.equal(wika("Bullish, pulling back"), "Pataas, umaatras");
assert.equal(wika("Neutral · leaning bearish"), "Patag · nakahilig pababa");
assert.equal(wika("Bearish, bouncing · at 3-month low · volume 2.4× usual"),
  "Pababa, bumabawi · pinakamababa sa 3 buwan · volume 2.4× ng karaniwan");
assert.equal(wika("Bullish (yield falling)"), "Pataas (bumababa ang yield)");
assert.equal(wika("strength: strong"), "lakas: malakas");
assert.equal(wika("▲ Bullish"), "▲ Pataas");
// Words inside other words stay.
assert.equal(wika("Bullishness"), "Bullishness");
assert.equal(wika(""), "");
const fmt = (p) => p.toFixed(2);
const chip = wikaFlipChip({ trend: { label: "neutral" }, points: [{ c: 100 }],
  flip: { down: { price: 90, to: "bearish" }, up: { price: 112.5, to: "bullish" } } }, fmt);
assert.equal(chip.text, "Pihitan: ↓ Pababa sa 90.00 (−10.0%) · ↑ Pataas sa 112.50 (+12.5%)");
assert.match(chip.hover, /90.00 o mas mababa, magiging Pababa ang label \(ngayon Patag\)/);
assert.match(chip.hover, /Hindi ito hula/);
assert.equal(wikaFlipChip({ trend: { label: "bullish" }, points: [{ c: 1 }] }, fmt), null);
console.log("test_wika ok");
