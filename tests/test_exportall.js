"use strict";
// "Save all (CSV)": watchlist, correlations and alarms in one file.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
// The page's own cell escaper, lifted from core.js.
const core = fs.readFileSync(path.join(__dirname, "../static/core.js"), "utf8");
global.csvCell = new Function(core.match(/function csvCell\(v\) \{[\s\S]*?\n\}/)[0] + "; return csvCell;")();
const E = require("../static/exportall.js");

const csv = E.buildExportCsv({
  watchRows: [["AAPL", "Apple, Inc.", 200, "USD", "bullish", 0.3, -1.5, "", "", "", ""],
    ["X", "=HYPERLINK(1)", "", "", "", "", "", "", "", "", ""]],
  from: "watchlist",
  pairs: [{ a: "AAPL", b: "MSFT", r: -0.512345, days: 60, tone: "opposite" },
    { a: "AAPL", b: "X", r: null, days: 3, tone: "none" }],
  missing: ["ZZZ"],
  alarms: [
    { symbol: "AAPL", name: "Apple", target: 210, last: 200, currency: "USD", fired: null, created: 0 },
    { symbol: "MSFT", target: 90, last: 88, trail: 0.05, high: 100, side: "below", onClose: true,
      fired: { at: 0, price: 88, dir: "down" }, armedAt: 0 },
  ],
});
assert.ok(csv.startsWith("\uFEFFsection,symbol,"));
const blocks = csv.slice(1).trimEnd().split("\r\n\r\n").map((b) => b.split("\r\n"));
assert.equal(blocks.length, 3);
assert.deepEqual(blocks.map((b) => b.length), [3, 4, 3]);
assert.match(blocks[0][1], /^watchlist,AAPL,"Apple, Inc\.",200,USD,bullish,0\.3,-1\.5,/);
assert.match(blocks[0][2], /,'=HYPERLINK\(1\),/);
assert.equal(blocks[1][1], "correlation,watchlist,AAPL,MSFT,-0.5123,60,tended to move opposite ways");
assert.equal(blocks[1][2], "correlation,watchlist,AAPL,X,,3,too few shared days");
assert.match(blocks[1][3], /ZZZ,,,,"?no chart answered, left out/);
assert.match(blocks[2][1], /^alarm,AAPL,Apple,price cross,above,210,,,200,USD,,armed,,,/);
assert.match(blocks[2][2], /^alarm,MSFT,,trailing stop,below,90,5,100,88,,,went off,/);
// Every row is as wide as its header.
for (const [head, ...rows] of blocks) {
  const width = (line) => line.replace(/"[^"]*"/g, "q").split(",").length;
  for (const r of rows) assert.equal(width(r), width(head), r);
}
// Nothing saved yet: headers only.
const empty = E.buildExportCsv({ watchRows: [], from: "watchlist", pairs: [], missing: [], alarms: [] });
assert.equal(empty.trimEnd().split("\r\n\r\n").length, 3);
assert.match(E.exportTime(Date.UTC(2026, 11, 13)), /^2026-12-1[23] \d\d:\d\d [+-]\d\d:\d\d$/);
console.log("test_exportall.js: ok");
