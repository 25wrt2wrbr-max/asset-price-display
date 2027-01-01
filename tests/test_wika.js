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
const chip = wikaFlipChip([{ name: "bullish", price: 112.5, side: "up", closes: 5, pct: 12.5 },
  { name: "neutral", now: true }, { name: "bearish", price: 90, side: "down", closes: 1, pct: -10 }], {}, fmt);
assert.equal(chip.text, "Pataas: 112.50 o mas mataas nang 5 araw (+12.5%) · Patag ngayon · Pababa: 90.00 o mas mababa (−10.0%)");
assert.match(chip.pills[2].hover, /Magiging Pababa ang label kapag nagsara sa mga 90.00 o mas mababa/);
assert.match(chip.pills[2].hover, /Hindi ito hula/);
assert.equal(wikaFlipChip([], {}, fmt), null);
console.log("test_wika ok");
