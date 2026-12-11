"use strict";
// Flip marks: drawn from the server's flip field, with their own words.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const fs = require("node:fs");
const path = require("node:path");
const ctx = vm.createContext({ localStorage: { getItem: () => null, setItem() {} },
  document: { getElementById: () => null } });
vm.runInContext(fs.readFileSync(path.join(__dirname, "../static/pricelines.js"), "utf8"), ctx);
const fmt = (p) => p.toFixed(2);
assert.equal(ctx.flipMarks(null, fmt).length, 0);
assert.equal(ctx.flipMarks({ flip: { down: { price: 9, to: "neutral" } } }, fmt).length, 0);  // no badge
const bull = ctx.flipMarks({ trend: { label: "bullish" },
  flip: { label: "bullish", down: { price: 95.123, to: "neutral" }, up: null } }, fmt);
assert.equal(bull.length, 1);
assert.equal(bull[0].flip, true);
assert.equal(bull[0].alarm, false);
assert.equal(bull[0].text, "↓ Neutral 95.12");
assert.match(bull[0].hover, /at or below 95.12, the label turns Neutral \(now Bullish\)/);
const bond = ctx.flipMarks({ yieldSeries: true, trend: { label: "bullish" },
  flip: { up: { price: 6.1, to: "neutral" } } }, fmt);
assert.match(bond[0].hover, /^Flip yield: if the newest yield is at or above 6.10/);
const both = ctx.flipMarks({ trend: { label: "neutral" },
  flip: { down: { price: 90, to: "bearish" }, up: { price: 110, to: "bullish" } } }, fmt);
assert.equal(both.map((m) => m.text).join("|"), "↓ Bearish 90.00|↑ Bullish 110.00");
assert.equal(ctx.flipMarks({ trend: { label: "neutral" },
  flip: { up: { price: NaN, to: "bullish" } } }, fmt).length, 0);
// The chip beside the badge: both sides, signed percent from the newest close.
const chip = ctx.flipChipParts({ trend: { label: "neutral" }, points: [{ c: 100 }],
  flip: { down: { price: 90, to: "bearish" }, up: { price: 112.5, to: "bullish" } } }, fmt);
assert.equal(chip.text, "Flip: ↓ Bearish at 90.00 (−10.0%) · ↑ Bullish at 112.50 (+12.5%)");
assert.match(chip.hover, /at or below 90.00/);
const none = ctx.flipChipParts({ trend: { label: "bullish" }, points: [{ c: 100 }], flip: { down: null, up: null } }, fmt);
assert.equal(none.text, "Flip: none within half to double the price");
assert.equal(ctx.flipChipParts({ trend: { label: "bullish" }, points: [{ c: 100 }] }, fmt), null);
console.log("test_flip_marks ok");
