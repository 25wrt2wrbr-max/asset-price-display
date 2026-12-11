"use strict";
/* Today's overview pictures: every number the old sentences carried survives. */
const assert = require("node:assert/strict");
const g = require("../static/glance.js");

const digest = {
  pseSession: { state: "open", localTime: "14:50" },
  marketHealth: [{ market: "US", bullish: 2, bearish: 51, neutral: 426, judged: 479 }],
  watchlist: [{ label: "bullish" }, { label: "neutral" }, { label: "bearish" }],
  freshTurns: [{ ticker: "WLCON" }, { ticker: "SNDK" }],
  alarms: { fired: [{ symbol: "AAPL" }] },
  markets: [{ market: "Crypto", state: "offline" }],
};
const pills = g.summaryPills(digest);
const flat = pills.map((p) => p.parts.map((x) => x.text).join(" ")).join(" | ");
assert.match(flat, /PSE open 14:50/);
assert.match(flat, /★ 3 ▲1 ▼1/);
assert.match(flat, /2 fresh turns/);
assert.match(flat, /🔔 1/);
assert.match(flat, /Crypto offline/);
assert.doesNotMatch(flat, /US ▲2/);
assert.match(g.summaryPills(digest, { withMarkets: true }).map((p) => p.title).join(), /US: 2 bullish, 51 bearish/);
assert.deepEqual(g.summaryPills(null), []);

const h = g.healthPieces(digest.marketHealth[0]);
assert.deepEqual(h.parts.map((p) => p.text), ["▲2", "▼51", "●426"]);
assert.equal(h.of, 479);

const chips = g.overnightChips([{ symbol: "CL=F", gapPct: 2 }, { symbol: "INRPHP=X", gapPct: -0.47 }]);
assert.equal(chips[0].name, "WTI oil");
assert.equal(chips[0].text, "+2.00%");
assert.equal(chips[1].name, "INR/PHP");
assert.equal(chips[1].tone, "down");

const r = g.ratesTiles({
  policy: { rate: 5.5, previous: 5.0, since: "2026-10-22" },
  bills: [{ tenor: "1M", yield: 6.09, changeWeek: 0.16, asOf: "2026-11-26" },
          { tenor: "1Y", yield: 6.92, unchangedSince: "2026-11-24" }],
});
assert.equal(r.tiles[0].value, "5.50%");
assert.match(r.tiles[0].sub, /▲ from 5\.00%/);
assert.match(r.tiles[1].sub, /▲ 0\.16 this week/);
assert.equal(r.tiles[2].share, 1);
assert.match(r.note, /not auction results/);
assert.equal(g.ratesTiles({}), null);

assert.deepEqual(g.watchChipParts({ label: "neutral", lean: "bullish" }), { tone: "neutral", lean: "↗", mark: "●" });
assert.equal(g.watchChipParts({ label: "bearish" }).mark, "▼");
assert.equal(g.watchChipParts(null).mark, "○");
const noWeek = g.ratesTiles({ bills: [{ tenor: "3M", yield: 6.5, changeWeek: null }] });
assert.equal(noWeek.tiles[0].sub, "");
assert.equal(g.glanceWhen(0), "");
// The lightning pill's hover: the meaning, then one bullet per turn.
const { turnsPillHover } = require("../static/glance.js");
const tl = turnsPillHover([{ ticker: "SHLPH", market: "Philippines", direction: "bearish" },
  { ticker: "BTCUSDT", market: "Crypto", direction: "bullish" }]).split("\n");
assert.ok(tl[0].startsWith("2 fresh turns: assets whose trend label changed on the newest trading day"), tl[0]);
assert.equal(tl[1], "• SHLPH (Philippines) ▼ turned bearish");
assert.equal(tl[2], "• BTCUSDT (Crypto) ▲ turned bullish");
assert.equal(tl[3], "Click a name in the Fresh turns box to open its chart.");
// The bell pill's hover names each fired alarm, newest first, in Manila time.
const { alarmPillHover } = require("../static/glance.js");
const hov = alarmPillHover([
  { name: "Apple Inc.", target: 342.37, currency: "USD", priceHint: 2, fired: { at: Date.UTC(2026, 11, 10, 13, 25), price: 341.43, dir: "down" } },
  { name: "USD/PHP", target: 63.961, currency: "PHP", priceHint: 4, fired: { at: Date.UTC(2026, 11, 10, 14, 0), price: 64.1535, dir: "up" } },
]);
const hl = hov.split("\n");
assert.equal(hl[0], "2 price alarms went off.");
assert.equal(hl[1], "• USD/PHP rose to 64.1535 PHP, alarm set at 63.9610 PHP (Dec 10, 10:00 PM Manila).");
assert.equal(hl[2], "• Apple Inc. fell to 341.43 USD, alarm set at 342.37 USD (Dec 10, 9:25 PM Manila).");
assert.equal(hl[3], "Open the alarm list under the chart to clear them.");
assert.ok(alarmPillHover([{ symbol: "AAPL" }]).split("\n")[1].startsWith("• AAPL reached ?"));
console.log("glance: ok");
