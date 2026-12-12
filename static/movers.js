"use strict";

/* ---- moved most today ----
   The watchlist's five biggest one-day moves, largest first, as bars: right
   and green for up, left and red for down, the longest bar the biggest move.
   The figure and arrow sit on every row, so colour is never the only cue.
   Same quotes and the same 1D move as the tiles (heatMove), so both agree.
   A click opens the chart. */
const MOVERS_TOP = 5;

/* Pure: [{symbol, name, pct, label}] sorted by size of move, largest first. */
function moverRows(watch, quotes, moveOf, n) {
  const rows = [];
  for (const item of watch || []) {
    const q = quotes && quotes[item.symbol];
    // A disk copy or a series the source stopped printing holds an old move.
    const qd = q && q.data;
    if (qd && (qd.staleDays != null || qd.stale || qd.cached)) continue;
    const pct = moveOf(q);
    if (!Number.isFinite(pct)) continue;
    const t = q && q.data && q.data.trend;
    rows.push({ symbol: item.symbol, name: item.name || (q && q.data && q.data.name) || item.symbol,
      pct, label: t && t.label ? t.label : null });
  }
  rows.sort((a, b) => Math.abs(b.pct) - Math.abs(a.pct) || a.symbol.localeCompare(b.symbol));
  return rows.slice(0, n || MOVERS_TOP);
}

function moverHover(r) {
  const word = r.label && typeof TREND_WORD !== "undefined" && TREND_WORD[r.label] ? TREND_WORD[r.label] : "no label yet";
  return r.name + ": " + (r.pct >= 0 ? "up " : "down ") + Math.abs(r.pct).toFixed(2) +
    "% on the newest bar against the one before. Trend " + word + ". Click to chart it.";
}

function drawMovers() {
  const box = document.getElementById("moversBox");
  if (!box || typeof state === "undefined" || typeof heatMove !== "function") return;
  const rows = moverRows(state.watch, state.watchQuotes, (q) => heatMove(q, "1D"), MOVERS_TOP);
  box.hidden = rows.length < 2;
  const list = document.getElementById("moversList");
  list.textContent = "";
  if (box.hidden) return;
  const scale = Math.max(...rows.map((r) => Math.abs(r.pct)), 0.01);
  for (const r of rows) {
    const up = r.pct >= 0;
    const b = document.createElement("button");
    b.type = "button";
    b.className = "mover-row " + (up ? "up" : "down");
    b.title = moverHover(r);
    b.setAttribute("aria-label", moverHover(r));
    const sym = document.createElement("span");
    sym.className = "mover-sym";
    sym.textContent = r.symbol;
    const track = document.createElement("span");
    track.className = "mover-track";
    track.setAttribute("aria-hidden", "true");
    const bar = document.createElement("span");
    bar.className = "mover-bar";
    bar.style.width = Math.max(3, Math.round((Math.abs(r.pct) / scale) * 50)) + "%";
    track.append(bar);
    const val = document.createElement("span");
    val.className = "mover-val";
    val.textContent = (up ? "▲ +" : "▼ −") + Math.abs(r.pct).toFixed(2) + "%";
    b.append(sym, track, val);
    if (typeof appendBoardLotPill === "function") appendBoardLotPill(sym, state.watchQuotes[r.symbol]?.data, state.watchQuotes[r.symbol]?.price);
    b.addEventListener("click", () => loadChart(r.symbol));
    list.append(b);
  }
}

if (typeof module !== "undefined") {
  module.exports = { moverRows, moverHover, MOVERS_TOP };
}
