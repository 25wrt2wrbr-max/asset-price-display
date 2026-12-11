"use strict";

/* "Move together" tiles (2026-12-11) for the holdings ledger.

   For each pair of saved holdings: how closely their daily moves matched over
   the days both traded, from the same three-month charts the page draws.
   One tile per pair, coloured by how close (orange = together, grey = loose,
   blue = opposite), the sentence on hover. A picture of past days; it says
   nothing about what comes next and never touches a label. */

const TOGETHER_MIN_DAYS = 20;    // shared daily moves needed for a number
const TOGETHER_MAX = 8;          // holdings read; 28 pairs at most
const TOGETHER_TTL = 15 * 60e3;  // a fetched chart is reused this long
const TOGETHER_RETRY = 5 * 60e3; // a chart with no answer is asked again after this
const togetherCache = new Map(); // symbol -> {at, data} (data null: did not answer)
let togetherRun = 0;

/* Session day -> close, as the comparison panel matches dates: by the
   market's own calendar day, never forward-filled. */
function togetherDays(data) {
  const zone = (data && data.timezone) || (data && data.yieldSeries ? "Asia/Manila" : "UTC");
  let fmt;
  try {
    fmt = new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" });
  } catch {
    fmt = new Intl.DateTimeFormat("en-CA", { timeZone: "UTC", year: "numeric", month: "2-digit", day: "2-digit" });
  }
  const days = new Map();
  for (const p of (data && data.points) || []) {
    if (!p || !Number.isFinite(p.t) || !(p.c > 0)) continue;
    const day = fmt.format(new Date(p.t * 1000));
    if (!days.has(day) || days.get(day).t <= p.t) days.set(day, p);
  }
  return days;
}

/* Correlation of daily log moves over the days both series have, each move
   taken between two consecutive shared days. {r, days} or {r: null, days}. */
function togetherPair(a, b) {
  const ma = togetherDays(a), mb = togetherDays(b);
  const shared = [...ma.keys()].filter((d) => mb.has(d)).sort();
  // A bond yield is read as the bond's price, like its badge: a falling
  // yield is a rising price, so its moves count the other way.
  const sa = a && a.yieldSeries ? -1 : 1, sb = b && b.yieldSeries ? -1 : 1;
  const xs = [], ys = [];
  for (let i = 1; i < shared.length; i++) {
    xs.push(sa * Math.log(ma.get(shared[i]).c / ma.get(shared[i - 1]).c));
    ys.push(sb * Math.log(mb.get(shared[i]).c / mb.get(shared[i - 1]).c));
  }
  const n = xs.length;
  if (n < TOGETHER_MIN_DAYS) return { r: null, days: n };
  const mx = xs.reduce((s, v) => s + v, 0) / n;
  const my = ys.reduce((s, v) => s + v, 0) / n;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) {
    sxy += (xs[i] - mx) * (ys[i] - my);
    sxx += (xs[i] - mx) ** 2;
    syy += (ys[i] - my) ** 2;
  }
  if (!(sxx > 0) || !(syy > 0)) return { r: null, days: n };
  return { r: Math.max(-1, Math.min(1, sxy / Math.sqrt(sxx * syy))), days: n };
}

function togetherTone(r) {
  if (r === null) return "none";
  if (r >= 0.7) return "high";
  if (r >= 0.4) return "mid";
  if (r <= -0.4) return "opposite";
  return "low";
}

const TOGETHER_WORDS = {
  high: "moved together closely. Owning both is close to one bet twice.",
  mid: "often moved together.",
  low: "mostly moved on their own.",
  opposite: "tended to move opposite ways.",
};

/* One tile per pair, closest pairs first; pairs without a number last. */
function togetherTiles(series) {
  const out = [];
  for (let i = 0; i < series.length; i++) {
    for (let j = i + 1; j < series.length; j++) {
      const { r, days } = togetherPair(series[i].data, series[j].data);
      const a = series[i].label, b = series[j].label;
      const tone = togetherTone(r);
      out.push({
        a, b, r, days, tone,
        text: r === null ? "—" : (r < 0 ? "−" : "") + Math.abs(r).toFixed(2),
        hover: r === null
          ? `${a} and ${b}: only ${days} shared days, too few to say (needs ${TOGETHER_MIN_DAYS}).`
          : `${a} and ${b} ${TOGETHER_WORDS[tone]} Correlation ${r.toFixed(2)} on ${days} shared days, last three months. Past days only.`,
      });
    }
  }
  return out.sort((x, y) => (y.r === null ? -2 : y.r) - (x.r === null ? -2 : x.r));
}

async function togetherData(symbol) {
  // Copies the page already holds only when they are the same three months.
  const threeMonths = typeof RANGE === "undefined" || RANGE === "3mo";
  const q = threeMonths && typeof state !== "undefined" && state.watchQuotes && state.watchQuotes[symbol];
  if (q && q.data && Array.isArray(q.data.points) && q.data.points.length > 1) return q.data;
  if (threeMonths && typeof state !== "undefined" && state.data && state.data.symbol === symbol) return state.data;
  const hit = togetherCache.get(symbol);
  if (hit && Date.now() - hit.at < (hit.data ? TOGETHER_TTL : TOGETHER_RETRY)) return hit.data;
  let data = null;
  try {
    data = await requestJSON(`/api/chart?symbol=${encodeURIComponent(symbol)}&range=3mo&interval=1d`);
  } catch { data = null; }
  if (!(data && Array.isArray(data.points))) data = null;
  togetherCache.set(symbol, { at: Date.now(), data });
  return data;
}

function drawTogetherTiles(box, tiles, missing, from = "holdings") {
  box.textContent = "";
  const head = document.createElement("p");
  head.className = "together-head";
  head.tabIndex = 0;
  head.textContent = "Move together · your " + from;
  head.title = "How closely each pair in your " + from + " moved day to day over the last three months. " +
    "Orange: together. Grey: on their own. Blue: opposite ways. Hover a tile for the sentence. " +
    "Markets in far time zones close hours apart, so an Asian and a US holding can read looser than they are. " +
    "A bond yield is read as the bond's price.";
  box.append(head);
  const grid = document.createElement("div");
  grid.className = "together-grid";
  grid.setAttribute("role", "list");
  for (const t of tiles) {
    const tile = document.createElement("span");
    tile.className = "together-tile tone-" + t.tone;
    tile.setAttribute("role", "listitem");
    tile.tabIndex = 0;
    tile.title = t.hover;
    tile.setAttribute("aria-label", t.hover);
    const names = document.createElement("span");
    names.className = "together-names";
    names.textContent = t.a + " · " + t.b;
    const val = document.createElement("b");
    val.textContent = t.text;
    tile.append(names, val);
    grid.append(tile);
  }
  box.append(grid);
  if (missing.length) {
    const p = document.createElement("p");
    p.className = "watch-hint";
    p.textContent = "No chart for " + missing.join(", ") + " just now; left out.";
    box.append(p);
  }
}

/* Which list the tiles read: the holdings when there are two or more, else
   the watchlist. */
function togetherSource(holdings, watch) {
  const pick = (list) => [...new Set((list || []).map((h) => h && h.symbol).filter(Boolean))].slice(0, TOGETHER_MAX);
  const held = pick(holdings);
  if (held.length >= 2) return { from: "holdings", syms: held };
  return { from: "watchlist", syms: pick(watch) };
}

/* Called after the ledger or the watchlist is drawn. Needs two assets. */
async function drawTogether(holdings) {
  const box = document.getElementById("togetherBox");
  if (!box) return;
  const src = togetherSource(holdings, typeof state !== "undefined" ? state.watch : []);
  const syms = src.syms;
  const key = src.from + ":" + syms.join("|");
  if (syms.length < 2) {
    togetherRun++;                 // a read still running must not draw
    box.hidden = true; box.textContent = ""; box.dataset.key = "";
    return;
  }
  // The ledger redraws often; read again only when the list changed or the copy aged.
  if (box.dataset.key === key && Date.now() - Number(box.dataset.at || 0) < TOGETHER_TTL) return;
  box.dataset.key = key;
  box.dataset.at = String(Date.now());
  const run = ++togetherRun;
  box.hidden = false;
  if (!box.querySelector(".together-grid")) box.textContent = "Reading charts for the move-together tiles…";
  const got = await Promise.all(syms.map((s) => togetherData(s)));
  if (run !== togetherRun) return;
  const series = [], missing = [];
  syms.forEach((s, i) => {
    const d = got[i];
    const label = s.split(":").pop();
    if (d && Array.isArray(d.points) && d.points.length > 1) series.push({ label, data: d });
    else missing.push(label);
  });
  // A chart with no answer is asked again after TOGETHER_RETRY, not on
  // every redraw of the ledger.
  if (missing.length) box.dataset.at = String(Date.now() - TOGETHER_TTL + TOGETHER_RETRY);
  if (series.length < 2) {
    box.textContent = "Not enough charts answered to compare holdings.";
    return;
  }
  drawTogetherTiles(box, togetherTiles(series), missing, src.from);
}

if (typeof module !== "undefined") {
  module.exports = { togetherDays, togetherPair, togetherTone, togetherTiles, togetherSource, TOGETHER_MIN_DAYS };
}
