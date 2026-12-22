"use strict";

/* "Save all (CSV)": the watchlist, the move-together correlations and the
   price alarms in one file. Three blocks with a blank line between them, each
   with its own header row. The first column names the block, so a spreadsheet
   can filter on it. */

const EXPORT_WATCH_HEAD = ["section", "symbol", "name", "price", "currency", "label", "score",
  "windowChangePct", "turnover5dPhp", "boardLot", "breakEven", "sellNet"];
const EXPORT_PAIR_HEAD = ["section", "from", "assetA", "assetB", "correlation", "sharedDays", "reading"];
const EXPORT_ALARM_HEAD = ["section", "symbol", "name", "type", "side", "level", "trailPct", "high",
  "latestPrice", "currency", "unit", "status", "firedAt", "firedPrice", "onlyWhileLabel",
  "closesMet", "closesNeeded", "armedAt"];

const EXPORT_READINGS = {
  high: "moved together closely", mid: "often moved together", low: "mostly moved on their own",
  opposite: "tended to move opposite ways", none: "too few shared days",
};

/* Milliseconds to "2026-12-13 14:05 +08:00" in this computer's time. */
function exportTime(ms) {
  if (!Number.isFinite(ms)) return "";
  const d = new Date(ms), two = (n) => String(n).padStart(2, "0");
  const off = -d.getTimezoneOffset();
  return `${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())} ${two(d.getHours())}:${two(d.getMinutes())}` +
    ` ${off < 0 ? "-" : "+"}${two(Math.floor(Math.abs(off) / 60))}:${two(Math.abs(off) % 60)}`;
}

function exportAlarmRow(a) {
  const f = a.fired;
  const type = a.flipTrail ? "neutral stop" : a.trail ? "trailing stop" : a.closeCount ? "consecutive closes" : a.onClose ? "day's close" : "price cross";
  const side = a.side || (Number.isFinite(a.last) && !f ? (a.target >= a.last ? "above" : "below")
    : f ? (f.dir === "down" ? "below" : "above") : "");
  return ["alarm", a.symbol, a.name || "", type, side, a.target,
    a.trail ? Number((a.trail * 100).toFixed(4)) : "", a.trail ? a.high : "",
    a.last, a.currency || "", a.unit || "", f ? "went off" : "armed",
    f ? exportTime(f.at) : "", f ? f.price : "", a.needLabel || "",
    a.closeCount ? a.streak || 0 : "", a.closeCount || "", exportTime(a.armedAt || a.created)];
}

/* watchRows: from watchCsvRows. pairs: from togetherTiles. */
function buildExportCsv({ watchRows, from, pairs, missing, alarms }) {
  const blocks = [
    [EXPORT_WATCH_HEAD, ...watchRows.map((r) => ["watchlist", ...r])],
    [EXPORT_PAIR_HEAD,
      ...pairs.map((t) => ["correlation", from, t.a, t.b,
        t.r === null ? "" : Number(t.r.toFixed(4)), t.days, EXPORT_READINGS[t.tone]]),
      ...missing.map((s) => ["correlation", from, s, "", "", "", "no chart answered, left out"])],
    [EXPORT_ALARM_HEAD, ...alarms.map(exportAlarmRow)],
  ];
  return "\uFEFF" + blocks.map((b) => b.map((r) => r.map(csvCell).join(",")).join("\r\n")).join("\r\n\r\n") + "\r\n";
}

/* The same assets as the tiles on screen: holdings if two or more, else the
   watchlist. */
async function exportCorrelation() {
  const holdings = typeof loadHoldings === "function" ? loadHoldings() : [];
  const src = togetherSource(holdings, state.watch);
  if (src.syms.length < 2) return { from: src.from, pairs: [], missing: [] };
  const got = await Promise.all(src.syms.map((s) => togetherData(s)));
  const series = [], missing = [];
  src.syms.forEach((s, i) => {
    const d = got[i];
    if (d && Array.isArray(d.points) && d.points.length > 1) series.push({ label: s, data: d });
    else missing.push(s);
  });
  return { from: src.from, pairs: togetherTiles(series), missing };
}

async function exportAll(button) {
  const note = document.getElementById("exportAllStatus");
  const say = (msg, bad) => { note.textContent = msg; setStatus(msg, bad); };
  button.disabled = true;
  say("Preparing the CSV file…");
  try {
    // A firing seen only by the server is pulled in first.
    await pullServerFirings();
    const corr = await exportCorrelation();
    if (!state.watch.length && !alarms.length && !corr.pairs.length && !corr.missing.length) {
      say("Nothing to export yet: no watchlist, holdings or alarms.");
      return;
    }
    const csv = buildExportCsv({
      watchRows: watchCsvRows(state.watch, state.watchQuotes),
      from: corr.from, pairs: corr.pairs, missing: corr.missing, alarms,
    });
    const d = new Date(), two = (n) => String(n).padStart(2, "0");
    downloadBlob(`asset-trends-${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}.csv`,
      csv, "text/csv;charset=utf-8");
    const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
    say(`Saved ${count(state.watch.length, "watchlist row")}, ${count(corr.pairs.length, "pair")}, ` +
      `${count(alarms.length, "alarm")}.`);
  } catch (err) {
    console.warn("export failed:", err);
    say("Could not save the CSV file. Try again.", true);
  } finally {
    button.disabled = false;
  }
}

if (typeof document !== "undefined") {
  const button = document.getElementById("exportAll");
  if (button) button.addEventListener("click", () => exportAll(button));
}

if (typeof module !== "undefined") module.exports = { buildExportCsv, exportAlarmRow, exportTime };
