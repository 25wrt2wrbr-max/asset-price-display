"use strict";

/* ------------------------------------------------------------------ *
 * Watchlist
 *
 * The list is a set of symbols the user curates. Picking one is just a
 * chart load (same code path as the search box); the rail additionally
 * shows each saved symbol's last close, so the list is worth glancing at
 * without selecting anything. Persisted to localStorage, best-effort.
 * ------------------------------------------------------------------ */
const WATCH_KEY = "apd-watchlist";
const watchQuoteSeq = new WeakMap();
let watchHadLocal = false;

/* The page only ever draws daily closes over three months, so a watchlist
   quote is the same `/api/chart` payload the main chart uses.

   The percentage a row carries is the *window's* move -- the first close the
   chart draws to the latest -- not the day's. A row and the chart a click opens
   are then the same verdict about the same bars, which is the rule the recent
   table already follows, and the chart's own hero delta now measures the same
   pair, so the headline figure and the row cannot disagree about the three
   months. */
function quoteSummary(data) {
  const pts = data.points;
  const last = pts[pts.length - 1];
  const first = pts.length > 1 ? pts[0] : null;
  const diff = first ? last.c - first.c : null;
  // A zero first close has no percentage to report, but still has a direction.
  const pct = first && first.c !== 0 ? (diff / first.c) * 100 : null;
  const from = first ? dayFmt.format(toDate(first.t)) : "";
  return {
    data,
    // Overnight, a US share's price now is Ondo's per-share figure; the
    // window move beside it stays close to close.
    price: typeof ondoOvernightPrice === "function" && ondoOvernightPrice(data) != null
      ? ondoOvernightPrice(data) : last.c,
    diff,
    pct,
    up: diff === null ? null : diff >= 0,
    moveTitle: from
      ? `${SPAN_WORDS[RANGE] || "Window"} change, ${from} to the latest close`
      : "Change over the charted window",
  };
}

/* Shorter moves inside the same bars the chart draws: the newest close
   against the last close at least 7 and 30 calendar days earlier (calendar,
   so a coin's weekend bars and a stock's weekday bars mean the same week),
   and how far the newest close sits from the window's highest and lowest.
   Plain arithmetic on drawn closes -- it describes, it never predicts. A
   period the series does not reach is null, never a guess. */
const PERIODS = [["1W", 7], ["1M", 30]];
function periodChanges(points) {
  const pts = (points || []).filter((p) => p && Number.isFinite(p.c) && Number.isFinite(p.t));
  if (pts.length < 2) return null;
  const last = pts[pts.length - 1];
  const pct = (from) => (from && from.c !== 0 ? (last.c / from.c - 1) * 100 : null);
  const out = { periods: [] };
  for (const [name, days] of PERIODS) {
    const cutoff = last.t - days * 86400;
    let base = null;
    for (let i = pts.length - 2; i >= 0; i--) {
      if (pts[i].t <= cutoff) { base = pts[i]; break; }
    }
    out.periods.push({ name, pct: pct(base) });
  }
  const closes = pts.map((p) => p.c);
  const hi = Math.max(...closes), lo = Math.min(...closes);
  out.fromHigh = hi !== 0 ? (last.c / hi - 1) * 100 : null;
  out.fromLow = lo !== 0 ? (last.c / lo - 1) * 100 : null;
  return out;
}
function signedPct(v) {
  return `${v >= 0 ? "+" : "−"}${Math.abs(v).toFixed(1)}%`;
}

/* A tiny line of the same closes the chart draws, so a row shows the shape of
   its three months at a glance. Decoration only (aria-hidden): the figure
   beside it and the chart a click opens carry the numbers. Coloured with the
   row's own move, so line and percentage always agree.
   Canvas, not SVG: hundreds of table rows each used to build a polyline DOM
   tree; one bitmap per spark keeps scroll and first paint cheaper. */
const SPARK_H = 18;
let sparkInk = null;   // cached theme strokes; cleared on theme change
function sparkStroke(up) {
  if (!sparkInk) {
    const css = getComputedStyle(document.documentElement);
    sparkInk = {
      muted: css.getPropertyValue("--text-muted").trim() || "#6b6a65",
      up: css.getPropertyValue("--delta-up").trim() || "#006300",
      down: css.getPropertyValue("--delta-down").trim() || "#c02f2f",
    };
  }
  return up == null ? sparkInk.muted : up ? sparkInk.up : sparkInk.down;
}
function resetSparkInk() { sparkInk = null; }
function watchSparkline(points, up) {
  return sparkline((points || []).map((p) => p.c), up, 60);
}
/* Shared with the recent tables (`tables.js`), which pass the row's own
   window closes. `up` null draws the line uncoloured. */
function sparkline(values, up, SPARK_W) {
  const closes = (values || []).filter(Number.isFinite);
  if (closes.length < 2) return null;
  let lo = closes[0], hi = closes[0];
  for (let i = 1; i < closes.length; i++) {
    const c = closes[i];
    if (c < lo) lo = c;
    if (c > hi) hi = c;
  }
  if (hi === lo) { lo -= 1; hi += 1; }      // a flat series draws mid-height
  const dpr = Math.min(window.devicePixelRatio || 1, 2);
  const canvas = document.createElement("canvas");
  canvas.className = "watch-spark " + (up == null ? "" : up ? "up" : "down");
  canvas.width = Math.round(SPARK_W * dpr);
  canvas.height = Math.round(SPARK_H * dpr);
  canvas.style.width = SPARK_W + "px";
  canvas.style.height = SPARK_H + "px";
  canvas.setAttribute("aria-hidden", "true");
  const ctx = canvas.getContext("2d");
  if (!ctx) return null;
  ctx.scale(dpr, dpr);
  const pad = 1.5, span = SPARK_H - pad * 2, step = SPARK_W / (closes.length - 1);
  ctx.strokeStyle = sparkStroke(up);
  ctx.lineWidth = 1.4;
  ctx.lineJoin = "round";
  ctx.lineCap = "round";
  ctx.beginPath();
  for (let i = 0; i < closes.length; i++) {
    const x = i * step;
    const y = pad + (hi - closes[i]) / (hi - lo) * span;
    if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
  }
  ctx.stroke();
  return canvas;
}

function watchBaseline(item) {
  if (!item || !Number.isFinite(item.addedAt) || item.addedAt <= 0) return {};
  const saved = { addedAt: item.addedAt };
  if (Number.isFinite(item.addedPrice) && item.addedPrice > 0) saved.addedPrice = item.addedPrice;
  if (["bullish", "neutral", "bearish"].includes(item.addedLabel)) saved.addedLabel = item.addedLabel;
  return saved;
}

function saveAddQuote(item, data, now = Date.now()) {
  if (!item.addedAt || item.addedPrice || now - item.addedAt > 60000 ||
      !data || data.cached || data.staleDays != null || data.stale > 0) return false;
  const point = (data.points || []).at(-1);
  if (!(point && Number.isFinite(point.c) && point.c > 0)) return false;
  item.addedPrice = point.c;
  item.addedLabel = data.trend && data.trend.label;
  return true;
}

function watchSinceText(item, data, now = Date.now()) {
  if (!item.addedAt) return "";
  const days = Math.max(0, Math.floor((now - item.addedAt) / 86400000));
  const parts = [days ? "Added " + days + "d ago" : "Added <1d ago"];
  if (item.addedLabel) parts.push(item.addedLabel);
  const last = data && !data.cached && data.staleDays == null && !(data.stale > 0)
    && (data.points || []).at(-1);
  if (last && Number.isFinite(last.c) && item.addedPrice > 0)
    parts.push(signedPct((last.c / item.addedPrice - 1) * 100));
  return parts.join(" · ");
}

function loadWatch() {
  try {
    const stored = localStorage.getItem(WATCH_KEY);
    watchHadLocal = stored !== null;
    const raw = JSON.parse(stored || "[]");
    if (!Array.isArray(raw)) return;
    state.watch = raw
      .filter((it) => it && typeof it.symbol === "string" && it.symbol.trim())
      .map((it) => ({ symbol: it.symbol.trim(), name: String(it.name || it.symbol).trim(), ...watchBaseline(it) }));
  } catch { state.watch = []; }
}

function saveWatch() {
  watchHadLocal = true;
  try { localStorage.setItem(WATCH_KEY, JSON.stringify(state.watch)); } catch {}
  declareWatch();
  if (typeof loadWatchDates === "function") loadWatchDates();
}

function parseWatchItems(raw) {
  const list = Array.isArray(raw) ? raw
    : raw && Array.isArray(raw.watchlist) ? raw.watchlist
    : raw && Array.isArray(raw.symbols) ? raw.symbols
    : null;
  if (!list) return null;
  const out = [];
  const seen = new Set();
  for (const it of list) {
    const symbol = typeof it === "string" ? it.trim()
      : it && typeof it.symbol === "string" ? it.symbol.trim() : "";
    if (!symbol || symbol.length > 32) continue;
    const key = symbol.toUpperCase();
    if (seen.has(key)) continue;
    seen.add(key);
    const name = it && typeof it === "object" && typeof it.name === "string" && it.name.trim()
      ? it.name.trim() : symbol;
    out.push({ symbol, name, ...watchBaseline(it) });
  }
  return out;
}

async function restoreWatchFromServer() {
  if (watchHadLocal || state.watch.length) return;
  let payload;
  try {
    payload = await requestJSON("/api/watch");
  } catch { return; }
  const items = parseWatchItems(payload);
  if (!items || !items.length) return;
  state.watch = items;
  saveWatch();
  drawWatchList();
  refreshWatchQuotes();
  setStatus(`Restored ${items.length} watchlist symbol${items.length === 1 ? "" : "s"} from the local server.`);
}

function exportWatch() {
  if (!state.watch.length) {
    setStatus("Watchlist is empty — nothing to export.");
    return;
  }
  downloadBlob("watchlist.json", JSON.stringify(state.watch, null, 2) + "\n", "application/json;charset=utf-8");
  setStatus(`Exported ${state.watch.length} watchlist symbol${state.watch.length === 1 ? "" : "s"}.`);
}

async function importWatchFile(file) {
  if (!file) return;
  let parsed;
  try {
    parsed = JSON.parse(await file.text());
  } catch {
    setStatus("Could not read watchlist file — expected valid JSON.", true);
    return;
  }
  const items = parseWatchItems(parsed);
  if (!items) {
    setStatus("Watchlist file must contain a JSON list of symbols.", true);
    return;
  }
  const existing = new Set(state.watch.map((it) => it.symbol.toUpperCase()));
  const added = [];
  for (const it of items) {
    const key = it.symbol.toUpperCase();
    if (existing.has(key)) continue;
    existing.add(key);
    if (!it.addedAt) it.addedAt = Date.now();
    state.watch.push(it);
    added.push(it);
  }
  if (!added.length) {
    setStatus("All symbols from that file are already on the watchlist.");
    return;
  }
  saveWatch();
  drawWatchList();
  added.forEach((it) => fetchWatchQuote(it.symbol));
  setStatus(`Imported ${added.length} symbol${added.length === 1 ? "" : "s"} to the watchlist.`);
}

/* Hand the server the list it must keep warm. Up to this page existing, the
   warmer only knew about *listed* symbols — what a source published — and the
   reader's own rows were invisible to it, so a reconnect refetched everything
   except the watchlist. The declaration is a *delivery*, not a transaction:
   fire-and-forget, swallow every failure (the next `saveWatch`, the next page
   load, or the next reconnect's health poll re-sends it), and it never touches
   the UI. An offline declaration is not a lost list — localStorage is still the
   durable one, and the union on the server is only there to warm rows. */
function declareWatch() {
  postJSON("/api/watch", state.watch).catch(() => {});
}

/* The single writer of `state.watchQuotes`, and the only place a saved symbol
   may change. Entry and quote key therefore cannot drift apart: when the server
   canonicalises a spelling (asked for `jup`, returned `JUP-USD`) the quote moves
   with the symbol and the change is persisted.

   `payload` is the chart response, or `{ error }` / `{ loading: true }` while
   there is nothing to learn from yet. Its `symbol` and `name` are what let a row
   saved under a raw ticker — by the older add box, which stored no metadata —
   settle into the same identity the chart draws.

   A quote is only stored for a symbol already on the list, so charting a random
   asset does not leak an entry into the map. */
function setWatchQuote(symbol, entry, payload, seq) {
  // Both spellings are tried: a legacy entry filed under a raw ticker (`jup`)
  // has to be found by the canonical symbol the server returned (`JUP-USD`),
  // and an entry already canonical has to be found by the raw one it was
  // requested with. One lookup cannot do both, and both paths occur.
  const item = watchEntry(symbol) || watchEntry(payload && payload.symbol);
  if (!item) return;
  if (seq < (watchQuoteSeq.get(item) || 0)) return;
  if (seq != null) watchQuoteSeq.set(item, seq);

  // Capture the old spelling *before* overwriting it — drag state is keyed on
  // the symbol as it was. (The active-row highlight needs no fix-up: it is
  // derived from the chart on screen, not stored against a spelling.)
  const was = item.symbol;
  const canonical = payload && payload.symbol ? String(payload.symbol).trim() : was;
  const realName = payload && payload.name ? String(payload.name).trim() : "";
  let changed = saveAddQuote(item, payload);

  if (canonical && canonical.toUpperCase() !== was.toUpperCase()) {
    item.symbol = canonical;
    if (dragSymbol === was) dragSymbol = canonical;
    delete state.watchQuotes[was];
    changed = true;
  } else if (canonical && canonical !== was) {
    item.symbol = canonical;   // same ticker, server's casing
    changed = true;
  }

  // A stored name that is just the ticker was never metadata — adopt the real
  // one so a canonicalised row does not read "JUP-USD / jup".
  if (realName && (item.name === was || item.name.toUpperCase() === item.symbol.toUpperCase())) {
    item.name = realName;
    changed = true;
  }

  if (changed) saveWatch();
  state.watchQuotes[item.symbol] = entry;
  if (payload) recordWatchVisit(was, item.symbol, payload);
}

function isWatched(symbol) {
  return watchEntry(symbol) !== null;
}

/* ---- which row is the chart on screen ----

   The rail lights the row whose asset is being drawn, and *which* row that is
   is derived from the chart on screen every time the list is painted. It used
   to be a snapshot taken in `loadChart`, which was wrong the moment the reader
   did anything else: chart MSFT, press Add, and the row now holding the asset
   in front of them stayed dark — as it did for a row restored from disk, one
   renamed to the server's spelling, or one that arrived after the chart. Two
   functions, no state to keep in sync: one decides, `drawWatchList` paints. */
function activeWatchKey() {
  return state.chartSymbol ? String(state.chartSymbol).trim().toUpperCase() : null;
}

function isWatchActive(item) {
  const key = activeWatchKey();
  if (!key) return false;
  if (item.symbol.toUpperCase() === key) return true;
  // A row can be saved under a spelling the server answers separately from the
  // one on screen: `USDPHP=X` and `PHP=X` are one price line (`coinsph.SYMBOLS`
  // names both), the page opens on the first and the search box offers the
  // second. Comparing the saved letters alone would leave the row dark with its
  // own series drawn beside it, so the instrument itself is compared too.
  const quote = state.watchQuotes[item.symbol];
  const drawn = quote && quote.data;
  if (!drawn) return false;
  if (String(drawn.symbol || "").trim().toUpperCase() === key) return true;
  return sameInstrument(drawn, state.data);
}

/* Name, venue, instrument type and currency together name a listing; two
   different instruments do not share all four, and two spellings of one pair
   share them exactly (measured 2026-11-04: `USDPHP=X` and `PHP=X` both read
   "USD/PHP" / CCY / CURRENCY / PHP while their last closes differed in the
   sixth decimal, which is a fetch a minute apart, not a different asset). A
   payload missing any of the four proves nothing and matches nothing. */
function sameInstrument(a, b) {
  if (!a || !b) return false;
  const bits = (d) =>
    [d.name, d.exchange, d.type, d.currency].map((v) => String(v || "").trim().toUpperCase());
  const x = bits(a);
  const y = bits(b);
  if (x.some((v) => !v)) return false;
  return x.every((v, i) => v === y[i]);
}

/* The saved entry for the chart on screen, or null. */
function activeWatchItem() {
  return state.watch.find((item) => isWatchActive(item)) || null;
}

/* The rail scrolls its own box (`max-height: 60vh`), so a lit row below the
   fold is brought into view by moving the *list's* scrollTop — never the
   page's. A page-level reveal would push the chart off screen in the stacked
   layout, which is the opposite of helping. A live drag owns the scroll
   position, so the reveal stands down while one is running.

   It runs in a frame, never in the fetch callback: a chart answer lands before
   the rows have been laid out, and `scrollHeight`/`getBoundingClientRect` read
   0/0 there (measured 2026-11-04 — with twenty rows in the DOM and a 540 px
   rail, every cold load read 0/0). So it asks again frame by frame, for a few
   seconds at most, and gives up quietly: a rail that never gets a layout (a
   hidden tab, a collapsed box) has nothing to scroll. */
const REVEAL_PATIENCE = 4000;   // ms of frame-by-frame asking

function scheduleReveal() {
  requestAnimationFrame(() => revealActiveRow(Date.now() + REVEAL_PATIENCE));
}

function revealActiveRow(deadline = 0) {
  if (dragSymbol !== null) return;      // a live drag owns the scroll position
  const list = el.watchList;
  // Nothing measured yet: the rows are in the DOM but the frame has not been
  // laid out. Ask again next frame rather than compare zeroes and decide the row
  // is on screen; a rail that never gets a layout runs the asking out quietly.
  const again = () => {
    if (Date.now() < deadline) requestAnimationFrame(() => revealActiveRow(deadline));
  };
  if (!list.clientHeight) return again();
  if (list.scrollHeight <= list.clientHeight + 1) return;   // nothing hidden
  const row = [...list.children].find((r) => r.classList.contains("is-active"));
  if (!row) return;
  const box = list.getBoundingClientRect();
  const r = row.getBoundingClientRect();
  if (!box.height || !r.height) return again();
  if (r.top < box.top) list.scrollTop -= box.top - r.top;
  else if (r.bottom > box.bottom) list.scrollTop += r.bottom - box.bottom;
}

/* The saved entry for a symbol, under any casing, or null. */
function watchEntry(symbol) {
  const key = String(symbol || "").trim().toUpperCase();
  if (!key) return null;
  return state.watch.find((it) => it.symbol.toUpperCase() === key) || null;
}

function addToWatch(symbol, name) {
  const sym = symbol.trim();
  if (!sym) return;
  const key = sym.toUpperCase();
  const existing = state.watch.find((it) => it.symbol.toUpperCase() === key);
  if (existing) { setStatus(`${existing.symbol} is already on the watchlist.`); return; }
  // No length cap: the list is the reader's own and grows as far as they want.
  // The only bound left is the one that was never a product decision -- the
  // server's request-body ceiling, which is about not buffering junk.
  const item = { symbol: sym, name: (name || sym).trim(), addedAt: Date.now() };
  if (state.data && String(state.data.symbol).toUpperCase() === key) saveAddQuote(item, state.data);
  state.watch.push(item);
  saveWatch();
  drawWatchList();
  fetchWatchQuote(sym);
  // The asset the reader is looking at is now on the list, so its row lights up
  // at once (the highlight is derived, not remembered) and is scrolled into view
  // when the rail hides it behind its own overflow.
  scheduleReveal();
  setStatus(`Added ${sym} to the watchlist.`);
}

function removeFromWatch(symbol) {
  forgetWatchVisit(symbol);
  const key = symbol.toUpperCase();
  state.watch = state.watch.filter((it) => it.symbol.toUpperCase() !== key);
  // Delete every spelling: a quote may have been stored before the symbol was
  // canonicalised, and an exact-key delete would leave it behind.
  Object.keys(state.watchQuotes).forEach((stored) => {
    if (stored.toUpperCase() === key) delete state.watchQuotes[stored];
  });
  saveWatch();
  drawWatchList();
}

/* Many rows load at once; draw the list at most once per frame. */
// Quotes land one by one; each used to rebuild the whole rail (rows,
// sparklines, tiles, six-pack). Now quotes that land within 250 ms of each
// other share one rebuild, and a steady stream still redraws once a second.
let watchDrawTimer = 0, watchDrawFirst = 0;
function queueWatchDraw() {
  const now = Date.now();
  if (!watchDrawTimer) watchDrawFirst = now;
  clearTimeout(watchDrawTimer);
  const wait = Math.max(0, Math.min(250, 1000 - (now - watchDrawFirst)));
  watchDrawTimer = setTimeout(() => {
    watchDrawTimer = 0;
    requestAnimationFrame(drawWatchList);
  }, wait);
}

/* Quote fetches are independent of the main chart request, so one bad symbol
   never blocks the list — each row resolves on its own. */
async function fetchWatchQuote(symbol, { fresh = false } = {}) {
  if (!isWatched(symbol)) return;
  // The saved entry, held across the await: `setWatchQuote` may rename it to the
  // server's spelling, and the live object answers the question below either way.
  const item = watchEntry(symbol);
  const readSeq = ++watchReadSeq;
  // A row that already shows a price keeps it until the new one lands, so a
  // refresh costs one redraw, not two (and the row does not flash "loading").
  const prev = state.watchQuotes[item.symbol];
  if (!prev || prev.loading || prev.error) {
    setWatchQuote(symbol, { loading: true }, null, readSeq);
    queueWatchDraw();
  }
  try {
    // Prefer the short chart memo when warm (45 s): a row just charted should
    // not start a second browser run. A reconnect pass passes `fresh: true`.
    const data = await getChart(symbol, { fresh });
    if (!state.watch.includes(item)) return;      // removed while in flight
    setWatchQuote(item.symbol, quoteSummary(data), data, readSeq);
    if (typeof checkAlarms === "function") checkAlarms(data);
  } catch (err) {
    if (!state.watch.includes(item)) return;
    setWatchQuote(item.symbol, { error: err.message }, null, readSeq);
  }
  queueWatchDraw();
  // A row that has just gained its price line and its odds line is taller than
  // the row the chart revealed a second earlier, so the lit row can slide under
  // the rail's edge. Re-reveal for *that row only*: another row's quote landing
  // must never move the rail under the reader.
  if (item && isWatchActive(item)) scheduleReveal();
}

function refreshWatchQuotes({ fresh = false } = {}) {
  state.watch.forEach((it) => fetchWatchQuote(it.symbol, { fresh }));
}

/* ---- staying current without being asked ----
   The server now keeps the declared list warm on its own: on a reconnect edge
   it refetches every union symbol, whether or not a page is open. This poll is
   how an *open* page learns that happened — `/api/health`'s `reconnections`
   counter is the server's own edge count, and when it moves, the fresh copies
   are already on the server (or arriving within seconds), so the page's job is
   only to re-read them: refresh the rows, and redraw the chart if one of them
   is what the chart is showing.

   The poll also re-declares the list, which is what makes a symbol added
   *during* an outage known to the server again once the wire returns: the
   save-time declaration failed while offline, and nothing else re-sends it.
   Every 30s while visible costs one memo read server-side — `/api/health` is
   a static answer and `/api/watch` a list swap plus a small disk write. */
const HEALTH_POLL = 30 * 1000;
const WATCH_TTL = 300 * 1000;   // rows re-sync on the leaderboards' cadence

let healthEdges = null;   // last `reconnections` value seen; null until first poll

/* Server-down banner (2026-11-24). A failed poll used to be silent, so a
   stopped local server left the page showing old prices as if live. Two
   unreachable polls in a row (about a minute) raise a banner; the first poll
   that answers lowers it and re-reads the rows and the chart. Only a refused
   connection counts: an HTTP error means the server is up. */
const SERVER_DOWN_AFTER = 2;
let healthMisses = 0;
let serverDownSince = null;

function serverBannerText(since) {
  const at = since.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  return `The local server stopped answering at ${at}. Prices on this page may be old. ` +
    "Start it again with python3 server.py.";
}

function noteHealthResult(reachable, now = new Date()) {
  const banner = document.getElementById("serverBanner");
  if (!reachable) {
    healthMisses += 1;
    if (healthMisses === 1) serverDownSince = now;
    if (healthMisses >= SERVER_DOWN_AFTER && banner) {
      banner.textContent = serverBannerText(serverDownSince);
      banner.hidden = false;
    }
    return false;
  }
  const wasDown = healthMisses >= SERVER_DOWN_AFTER;
  healthMisses = 0;
  serverDownSince = null;
  if (banner) banner.hidden = true;
  return wasDown;
}

async function pollHealth() {
  let payload;
  try {
    payload = await requestJSON("/api/health");
  } catch (err) {
    // `fetch` rejects with a TypeError when nothing answers; `requestJSON`
    // throws a plain Error for an HTTP status, which means the server is up.
    noteHealthResult(!(err instanceof TypeError));
    return;
  }
  if (noteHealthResult(true)) {
    // Back after an outage: whatever the counter says, the rows are old.
    // File the counter as seen so the check below does not re-read them twice.
    if (typeof payload.reconnections === "number") healthEdges = payload.reconnections;
    declareWatch();
    refreshWatchQuotes({ fresh: true });
    if (state.chartSymbol) loadChart(state.chartSymbol, { quiet: true, pushHistory: false });
    return;
  }
  const edges = payload.reconnections;
  if (typeof edges !== "number") return;   // older server: no counter to watch
  // First poll only files the baseline; the page has already fetched at load.
  // *Any* move refreshes: upward is a reconnect edge, to a smaller number is a
  // server restart, and both mean the copy behind each row just changed.
  // Declaring the watchlist every 30 s was waste: saveWatch already posts it,
  // and a reconnect (above) posts it once more.
  if (healthEdges === null) { healthEdges = edges; return; }
  if (edges === healthEdges) return;
  healthEdges = edges;
  declareWatch();
  refreshWatchQuotes({ fresh: true });
  // Re-read the chart on screen only if it is one of the rows just refreshed.
  if (state.chartSymbol && activeWatchItem()) {
    // Quiet: never wipe what the reader is typing or flash "Loading…".
    loadChart(state.chartSymbol, { quiet: true, pushHistory: false });
  }
}

/* Kept current like the tables above: visible-only, so a background tab costs
   the upstream nothing. Rows re-read every five minutes, and the reconnect
   counter is polled far faster — the latency budget on the user's own list. */
setInterval(() => { if (!document.hidden) refreshWatchQuotes(); }, WATCH_TTL);
setInterval(() => { if (!document.hidden) pollHealth(); }, HEALTH_POLL);
