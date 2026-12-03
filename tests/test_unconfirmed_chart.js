"use strict";
// A saved copy or a failed re-read is never drawn: the chart is hidden.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");

const src = fs.readFileSync(path.join(__dirname, "../static/core.js"), "utf8");
const classes = new Set();
let status = "", drawn = 0, answer;
const box = { classList: { add: (c) => classes.add(c), remove: (c) => classes.delete(c) } };
const sandbox = {
  console, Date, Map,
  state: { chartSeq: 0, data: null, chartSymbol: null },
  el: { plot: box, input: {} },
  document: { getElementById: (id) => (id === "chartTop" ? box : null) },
  location: { hash: "" }, history: { pushState() {} },
  setTimeout: () => 1, clearTimeout() {},
  setStatus: (t) => { status = t; }, setBusy() {},
  retrievedAt: () => "yesterday", memoKey: (s) => String(s).toUpperCase(),
  chartIsLive: () => false, CHART_TTL: 900000, CHART_LIVE_TTL: 60000,
  watchReadSeq: 0, chartMemo: new Map(),
  getChart: () => answer(),
  setWatchQuote() {}, quoteSummary() {}, renderAll: () => { drawn += 1; },
  drawWatchList() {}, scheduleReveal() {},
};
vm.createContext(sandbox);
vm.runInContext(src.slice(src.indexOf("function chartQuietSig")), Object.assign(sandbox, {}), { filename: "core-tail.js" });

(async () => {
  const fresh = { symbol: "PG", points: [{ t: 1, c: 1 }] };
  answer = async () => ({ ...fresh, cached: true, fetchedAt: 1 });
  await sandbox.loadChart("PG");
  assert.equal(drawn, 0);
  assert.ok(classes.has("unconfirmed"));
  assert.equal(sandbox.state.data, null);
  assert.match(status, /not confirmed/);

  answer = async () => fresh;
  await sandbox.loadChart("PG", { quiet: true });
  assert.equal(drawn, 1);
  assert.ok(!classes.has("unconfirmed"));
  assert.equal(status, "");

  answer = async () => { throw new Error("down"); };
  await sandbox.loadChart("PG", { quiet: true });
  assert.ok(classes.has("unconfirmed"));
  assert.equal(sandbox.state.data, null);
  // A background re-read does not cancel a click still being answered.
  const before = sandbox.state.chartSeq;
  sandbox.state.loading = true;
  await sandbox.loadChart("PG", { quiet: true });
  assert.equal(sandbox.state.chartSeq, before);
  // A real click far from the card scrolls to it; a script click does not.
  let scrolls = 0;
  box.getBoundingClientRect = () => ({ top: -900 });
  box.scrollIntoView = () => { scrolls += 1; };
  sandbox.scrollBehavior = () => "auto";
  sandbox.window = { innerHeight: 800, event: { isTrusted: false, type: "click" } };
  sandbox.revealChartCard();
  assert.equal(scrolls, 0);
  sandbox.window.event = { isTrusted: true, type: "click" };
  sandbox.revealChartCard();
  assert.equal(scrolls, 1);
  console.log("unconfirmed chart: ok");
})().catch((e) => { console.error(e); process.exit(1); });
