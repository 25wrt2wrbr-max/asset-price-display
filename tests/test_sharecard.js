"use strict";
// Share card words: name, badge, newest price and day, a safe file name.
const assert = require("node:assert/strict");
const path = require("node:path");
const { shareCardText, SHARE_DROP } = require(path.join(__dirname, "..", "static", "sharecard.js"));
const fmt = (p) => "$" + p.toFixed(2);
const t = shareCardText({ symbol: "BTC-USD", name: "Bitcoin", points: [{ t: 1765411200, c: 1 }, { t: 1765497600, c: 92345.678 }] },
  " Bearish ", fmt);
assert.equal(t.title, "Bitcoin (BTC-USD)");
assert.equal(t.badge, "Bearish");
assert.equal(t.price, "$92345.68  ·  2025-12-12");
assert.equal(t.filename, "BTC-USD-2025-12-12.png");
assert.match(t.foot, /not a forecast/);
// Odd symbols make a plain file name; no name repeats the symbol once.
const p = shareCardText({ symbol: "PSE:ALI", points: [] }, "", fmt);
assert.equal(p.title, "PSE:ALI");
assert.equal(p.filename, "PSE-ALI-chart.png");
assert.equal(p.price, "");
assert.equal(shareCardText(null, "", fmt), null);
// Private marks are dropped; the flip line, a public level, stays.
for (const sel of [".alarm-line", ".price-line", ".crosshair"]) assert.ok(SHARE_DROP.includes(sel));
assert.ok(SHARE_DROP.includes(".mark-tag:not(.mark-flip)"));
assert.ok(!SHARE_DROP.includes(".flip-line"));
// One namespace on the root, never two, never none.
const { shareSvgText } = require(path.join(__dirname, "..", "static", "sharecard.js"));
const NS = 'xmlns="http://www.w3.org/2000/svg"';
const two = shareSvgText('<svg ' + NS + ' viewBox="0 0 9 9" ' + NS + '><g/></svg>');
assert.equal((two.match(/xmlns=/g) || []).length, 1);
assert.match(two, /<g\/><\/svg>$/);
assert.equal(shareSvgText('<svg viewBox="0 0 9 9"><g/></svg>'), '<svg ' + NS + ' viewBox="0 0 9 9"><g/></svg>');
assert.equal(shareSvgText('<svg ' + NS + '><g/></svg>'), '<svg ' + NS + '><g/></svg>');
// The Share button only shows where the browser can hand over a file.
const { canShareFiles } = require(path.join(__dirname, "..", "static", "sharecard.js"));
class FakeFile {}
assert.equal(canShareFiles({}, FakeFile), false);
assert.equal(canShareFiles({ share() {}, canShare: () => false }, FakeFile), false);
assert.equal(canShareFiles({ share() {}, canShare: () => true }, FakeFile), true);
assert.equal(canShareFiles({ share() {}, canShare: () => { throw new Error("no"); } }, FakeFile), false);
assert.equal(canShareFiles(null, FakeFile), false);
console.log("test_sharecard ok");
