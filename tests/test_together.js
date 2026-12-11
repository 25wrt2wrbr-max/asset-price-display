"use strict";
// Move-together tiles: correlation of shared daily moves between holdings.
const assert = require("node:assert/strict");
const T = require("../static/together.js");
const DAY = 86400;
const start = Date.UTC(2026, 8, 1) / 1000 + 20 * 3600;   // 20:00 UTC
function series(moves, { skip = new Set(), zone = "UTC" } = {}) {
  let c = 100;
  const points = [{ t: start, c }];
  moves.forEach((m, i) => { c *= 1 + m; if (!skip.has(i + 1)) points.push({ t: start + (i + 1) * DAY, c }); });
  return { timezone: zone, points };
}
let s = 7;
const rnd = () => { s = (s * 16807) % 2147483647; return s / 2147483647 - 0.5; };
const base = Array.from({ length: 60 }, () => rnd() * 0.04);
const noise = Array.from({ length: 60 }, () => rnd() * 0.04);
const A = series(base);
const B = series(base.map((m) => m * 2));                 // same moves, bigger
const C = series(base.map((m) => -m));                    // mirror
const D = series(noise);                                  // its own path
assert.ok(T.togetherPair(A, B).r > 0.99);
assert.ok(T.togetherPair(A, C).r < -0.99);
assert.ok(Math.abs(T.togetherPair(A, D).r) < 0.4);
assert.equal(T.togetherPair(A, B).days, 60);
// Days one side lacks are dropped, never filled.
const gap = series(base, { skip: new Set([5, 6, 7]) });
assert.equal(T.togetherPair(A, gap).days, 57);
// Too few shared days: no number.
const short = series(base.slice(0, 10));
assert.equal(T.togetherPair(A, short).r, null);
assert.equal(T.togetherTone(null), "none");
assert.equal(T.togetherTone(0.8), "high");
assert.equal(T.togetherTone(0.5), "mid");
assert.equal(T.togetherTone(0.1), "low");
assert.equal(T.togetherTone(-0.6), "opposite");
// Tiles: one per pair, closest first, words on hover.
const tiles = T.togetherTiles([{ label: "A", data: A }, { label: "B", data: B },
  { label: "C", data: C }, { label: "S", data: short }]);
assert.equal(tiles.length, 6);
assert.equal(tiles[0].a + tiles[0].b, "AB");
assert.equal(tiles[0].tone, "high");
assert.match(tiles[0].hover, /one bet twice/);
assert.equal(tiles.at(-1).r, null);
assert.match(tiles.at(-1).hover, /too few/);
const opp = tiles.find((t) => t.a === "A" && t.b === "C");
assert.equal(opp.text.startsWith("−"), true);
// A bond yield counts as its price: rising yields with a falling stock read together.
const Y = { ...C, yieldSeries: true };
assert.ok(T.togetherPair(A, Y).r > 0.99);
// Flat series: no number rather than NaN.
const flat = series(Array(40).fill(0));
assert.equal(T.togetherPair(A, flat).r, null);
// Holdings first; the watchlist when fewer than two holdings.
assert.equal(T.togetherSource([{ symbol: "A" }, { symbol: "B" }], [{ symbol: "C" }, { symbol: "D" }]).from, "holdings");
const w = T.togetherSource([{ symbol: "A" }], [{ symbol: "C" }, { symbol: "D" }, { symbol: "C" }]);
assert.equal(w.from, "watchlist");
assert.equal(w.syms.join(), "C,D");
assert.equal(T.togetherSource([], []).syms.length, 0);
console.log("test_together ok");
