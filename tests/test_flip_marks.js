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
assert.equal(chip.text, "Bullish: 112.50 or higher (+12.5%) · Neutral now · Bearish: 90.00 or lower (−10.0%)");
assert.match(chip.pills[2].hover, /at a daily close of about 90.00 or lower/);
// All three points, from the server's levels: a hold for the far one.
const bear = { trend: { label: "bearish" }, points: [{ c: 100 }],
  flip: { down: null, up: { price: 110, to: "neutral" } },
  levels: { bullish: { price: 125, side: "up", closes: 5 }, neutral: { price: 110, side: "up", closes: 1 }, bearish: { now: true } } };
assert.equal(ctx.flipChipParts(bear, fmt).text,
  "Bullish: 125.00 or higher for 5 days (+25.0%) · Neutral: 110.00 or higher (+10.0%) · Bearish now");
const far = ctx.flipMarks(bear, fmt);
assert.equal(far.map((m) => m.text + (m.far ? " far" : "")).join("|"), "↑ Neutral 110.00|↑ Bullish 125.00 far");
// The live Philippine price withdraws the flip; the points still show.
assert.equal(ctx.flipMarks({ ...bear, flip: null }, fmt).length, 2);
const none = ctx.flipChipParts({ trend: { label: "bullish" }, points: [{ c: 100 }], flip: { down: null, up: null } }, fmt);
assert.equal(none.text, "Bullish now · Neutral: no set price · Bearish: no set price");
assert.equal(ctx.flipChipParts({ trend: { label: "bullish" }, points: [{ c: 100 }] }, fmt), null);
// No single close turns it: a price from a steady move, never a blank.
assert.equal(ctx.flipChipParts({ trend: { label: "neutral" }, points: [{ c: 100 }], flip: null,
  levels: { bullish: { price: 103, side: "up", closes: 1, days: 26 }, neutral: { now: true }, bearish: null } }, fmt).pills[0].text,
  "Bullish: about 103.00 or higher, over ~26 days (+3.0%)");
// Flip bells: one per level, marked when an open alarm already sits there.
const bd = { symbol: "AAPL", trend: { label: "neutral" }, points: [{ c: 100 }],
  flip: { down: { price: 90, to: "bearish" }, up: { price: 112.5, to: "bullish" } } };
const bells = ctx.flipBellSpecs(bd, fmt, []);
assert.equal(bells.map((b) => b.text).join("|"), "🔔 ↓|🔔 ↑");
assert.equal(bells[0].target, 90);
assert.match(bells[0].title, /closes at or below 90.00, about where the label would turn Bearish/);
assert.match(bells[1].title, /flip level moves each day; this alarm stays at 112.50/);
const set = ctx.flipBellSpecs(bd, fmt, [{ symbol: "AAPL", target: 90, fired: null }, { symbol: "MSFT", target: 112.5 }]);
assert.equal(set[0].already, true);
assert.equal(set[1].already, false);
assert.equal(ctx.flipBellSpecs(bd, fmt, [{ symbol: "AAPL", target: 90, fired: { at: 1 } }])[0].already, false);
assert.equal(ctx.flipBellSpecs({ ...bd, symbol: "" }, fmt, []).length, 0);
assert.equal(ctx.flipBellSpecs({ ...bd, trend: null }, fmt, []).length, 0);
console.log("test_flip_marks ok");
