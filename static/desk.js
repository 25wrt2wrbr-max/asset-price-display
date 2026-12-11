"use strict";

/* Morning desk extras (2026-11-24): triage band, freshness chips, watch notes/
   flags/groups, label-flip rings, saved compare sets, journal line, six-pack,
   pullback/volume inbox, watchlist 1W/1M stats. Pure helpers sit at the top so
   tests can call them; UI wiring is at the bottom. Nothing here changes
   trend.classify — every tag still describes the same bars. */

const DESK_META_KEY = "apd-watch-meta";
const DESK_SETS_KEY = "apd-compare-sets";
const DESK_PACK_KEY = "apd-six-pack";
const DESK_FLIP_KEY = "apd-label-flip";
const DESK_INBOX_KEY = "apd-watch-inbox";
const DESK_GROUP_KEY = "apd-watch-group";
const FLAG_COLORS = ["", "red", "amber", "green", "blue"];

/* ---- pure helpers ------------------------------------------------------ */

function quoteFreshness(data) {
  if (!data) return { kind: "unknown", text: "—", title: "No reading yet" };
  if (data.cached) {
    return {
      kind: "disk",
      text: "saved copy",
      title: data.fetchedAt
        ? "Stored copy from " + (typeof retrievedAt === "function" ? retrievedAt(data.fetchedAt) : data.fetchedAt)
        : "Stored copy — source did not answer this read",
    };
  }
  if (Number.isFinite(data.staleDays)) {
    return {
      kind: "stale",
      text: "not updating",
      title: `Newest bar is ${data.staleDays === 1 ? "1 day" : data.staleDays + " days"} old`
        + (data.staleBar ? ` (${data.staleBar})` : ""),
    };
  }
  const basis = data.lastBarBasis;
  if (basis === "live" || basis === "pre" || basis === "after") {
    const word = basis === "live" ? "live" : basis === "pre" ? "pre-market" : "after-hours";
    return {
      kind: "live",
      text: word,
      title: (data.liveProxy && data.liveProxy.source
          ? "via " + data.liveProxy.source + " " + (data.liveProxy.pair || "") + " · "
          : data.source ? "via " + data.source + " · " : "")
        + "Newest bar is still moving (" + word + ")",
    };
  }
  if (basis === "overnight" && typeof ondoOvernightPrice === "function" && ondoOvernightPrice(data)) {
    return {
      kind: "live",
      text: "overnight",
      title: "via Ondo · overnight session (8 pm to 4 am New York) · "
        + ondoOvernightWords(data)
        + " · the chart line and the trend label use the last close",
    };
  }
  if (basis === "overnight") {
    return {
      kind: "overnight",
      text: "overnight",
      title: (data.source ? "via " + data.source + " · " : "")
        + "Overnight session (8 pm to 4 am New York): the stock still trades, "
        + "for example as a token at app.ondo.finance, but the chart source has no price "
        + "for these hours, so the number shown is the last session's close",
    };
  }
  if (basis === "close" || !basis) {
    return {
      kind: "settled",
      text: data.source === "PSE Edge" ? "delayed" : "settled",
      title: (data.source ? "via " + data.source + " · " : "")
        + (data.source === "PSE Edge"
          ? "PSE Edge backup — about a day behind, unadjusted"
          : "Session close on the chart"),
    };
  }
  return {
    kind: "settled",
    text: String(basis),
    title: data.source ? "via " + data.source : "Chart reading",
  };
}

// Parsed once and kept: every rail row asked for it 2-3 times per redraw,
// and each ask re-read and re-parsed the whole blob from storage. A save
// here or in another tab (the storage event) replaces the kept copy.
let watchMetaMemo = null;

function loadWatchMeta() {
  if (watchMetaMemo) return watchMetaMemo;
  try {
    const raw = JSON.parse(localStorage.getItem(DESK_META_KEY) || "{}");
    watchMetaMemo = raw && typeof raw === "object" && !Array.isArray(raw) ? raw : {};
  } catch { watchMetaMemo = {}; }
  return watchMetaMemo;
}

function saveWatchMeta(map) {
  watchMetaMemo = map;
  try { localStorage.setItem(DESK_META_KEY, JSON.stringify(map)); } catch {}
}

if (typeof window !== "undefined" && window.addEventListener) {
  window.addEventListener("storage", (e) => { if (!e.key || e.key === DESK_META_KEY) watchMetaMemo = null; });
}

function metaKey(symbol) {
  return String(symbol || "").trim().toUpperCase();
}

function getWatchMeta(symbol) {
  const all = loadWatchMeta();
  const row = all[metaKey(symbol)] || {};
  return {
    note: typeof row.note === "string" ? row.note : "",
    flag: FLAG_COLORS.includes(row.flag) ? row.flag : "",
    group: typeof row.group === "string" ? row.group.slice(0, 24) : "",
  };
}

function setWatchMeta(symbol, patch) {
  const all = loadWatchMeta();
  const key = metaKey(symbol);
  const cur = getWatchMeta(symbol);
  const next = {
    note: patch.note != null ? String(patch.note).slice(0, 280) : cur.note,
    flag: patch.flag != null ? (FLAG_COLORS.includes(patch.flag) ? patch.flag : "") : cur.flag,
    group: patch.group != null ? String(patch.group).slice(0, 24) : cur.group,
  };
  if (!next.note && !next.flag && !next.group) delete all[key];
  else all[key] = next;
  saveWatchMeta(all);
  return next;
}

function periodStats(values) {
  const nums = (values || []).filter((v) => Number.isFinite(v)).sort((a, b) => a - b);
  if (!nums.length) return null;
  const mid = Math.floor(nums.length / 2);
  const median = nums.length % 2 ? nums[mid] : (nums[mid - 1] + nums[mid]) / 2;
  return { min: nums[0], max: nums[nums.length - 1], median, n: nums.length };
}

function watchlistPeriodStats(watch, quotes) {
  const buckets = { "1W": [], "1M": [] };
  for (const item of watch || []) {
    const q = quotes && quotes[item.symbol];
    const pts = q && q.data && q.data.points;
    if (!pts || typeof periodChanges !== "function") continue;
    const periods = periodChanges(pts);
    if (!periods) continue;
    for (const p of periods.periods) {
      if (p.pct != null && buckets[p.name]) buckets[p.name].push(p.pct);
    }
  }
  return {
    "1W": periodStats(buckets["1W"]),
    "1M": periodStats(buckets["1M"]),
  };
}

function journalText(data, nowIso) {
  if (!data) return "";
  const t = data.trend || {};
  const phrase = typeof badgePhrase === "function" ? badgePhrase(t)
    : (t.label ? String(t.label).charAt(0).toUpperCase() + String(t.label).slice(1) : "—");
  const plain = typeof plainReading === "function" ? (plainReading(t) || "") : "";
  const since = t.since || "";
  const run = t.run;
  const last = data.points && data.points.length ? data.points[data.points.length - 1] : null;
  const lastC = last && Number.isFinite(last.c) ? last.c : null;
  const when = nowIso || new Date().toISOString().replace(/\.\d+Z$/, "Z");
  const note = typeof getWatchMeta === "function" ? (getWatchMeta(data.symbol).note || "") : "";
  const conf = t.held ? "holding" : (t.confidence || t.strength || "");
  const lines = [
    data.symbol + (data.name ? " — " + data.name : ""),
    "Trend: " + phrase + (conf ? ` (${conf})` : ""),
    plain ? "Reading: " + plain : "",
    since ? "Since: " + since + (Number.isFinite(run) ? ` (${run} bars)` : "") : "",
    lastC != null
      ? "Last: " + (typeof formatPrice === "function" ? formatPrice(lastC, data) : String(lastC))
      : "",
    note ? "Note: " + note : "",
    "As of: " + when,
    "Chart read only — not investment advice.",
  ];
  return lines.filter(Boolean).join("\n");
}

function labelFlipArmed() {
  try { return localStorage.getItem(DESK_FLIP_KEY) !== "0"; } catch { return true; }
}

function setLabelFlipArmed(on) {
  try { localStorage.setItem(DESK_FLIP_KEY, on ? "1" : "0"); } catch {}
}

function watchInboxMode() {
  try { return localStorage.getItem(DESK_INBOX_KEY) === "1"; } catch { return false; }
}

function setWatchInboxMode(on) {
  try { localStorage.setItem(DESK_INBOX_KEY, on ? "1" : "0"); } catch {}
}

function watchGroupFilter() {
  try { return localStorage.getItem(DESK_GROUP_KEY) || ""; } catch { return ""; }
}

function setWatchGroupFilter(g) {
  try { localStorage.setItem(DESK_GROUP_KEY, g || ""); } catch {}
}

function rowInInbox(data) {
  if (!data || !data.trend) return false;
  const t = data.trend;
  if (t.pullback && (t.label === "bullish" || t.label === "bearish")) return true;
  if (typeof volumeSpike === "function" && volumeSpike(typeof chartVolumes === "function"
    ? chartVolumes(data) : (data.volumes || data.barVolumes || []))) return true;
  if (typeof windowExtreme === "function"
      && windowExtreme((data.points || []).map((p) => p.c))) return true;
  return false;
}

function loadCompareSets() {
  try {
    const raw = JSON.parse(localStorage.getItem(DESK_SETS_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((s) => s && typeof s.name === "string"
      && Array.isArray(s.symbols) && s.symbols.length) : [];
  } catch { return []; }
}

function saveCompareSets(list) {
  try { localStorage.setItem(DESK_SETS_KEY, JSON.stringify(list.slice(0, 20))); } catch {}
}

const SIX_PACK_CAP = 24;
const SIX_PACK_PAGE = 6;

function loadSixPack() {
  try {
    const raw = JSON.parse(localStorage.getItem(DESK_PACK_KEY) || "[]");
    return Array.isArray(raw)
      ? raw.map((s) => String(s || "").trim()).filter(Boolean).slice(0, SIX_PACK_CAP)
      : [];
  } catch { return []; }
}

function saveSixPack(syms) {
  const clean = [...new Set((syms || []).map((s) => String(s || "").trim()).filter(Boolean))]
    .slice(0, SIX_PACK_CAP);
  try { localStorage.setItem(DESK_PACK_KEY, JSON.stringify(clean)); } catch {}
  return clean;
}

/* ---- morning triage ---------------------------------------------------- */

let deskDigest = null;

let deskPacket = null;
let deskSectors = null;

let deskInView = true;   // section sits at the top; IO may clear this after scroll

async function loadMorningDesk() {
  try {
    deskDigest = await requestJSON("/api/digest");
  } catch {
    deskDigest = null;
  }
  if (typeof loadOfflinePacket === "function") {
    try { deskPacket = await loadOfflinePacket(); } catch { deskPacket = null; }
  }
  // Reuse the sectors table's last payload when the main poll already has it —
  // avoids a second /api/sectors round-trip on the same 15-minute clock.
  if (typeof loadSectors === "function" && loadSectors.last) {
    deskSectors = loadSectors.last;
  } else {
    try {
      deskSectors = await requestJSON("/api/sectors");
    } catch { /* sectors optional for the ribbon */ }
  }
  drawMorningDesk();
}

function drawMorningDesk(recentPayload) {
  const root = document.getElementById("morningDesk");
  if (!root) return;
  const healthBox = document.getElementById("triageHealth");
  const turnsBox = document.getElementById("triageTurns");
  const watchBox = document.getElementById("triageWatch");
  const summary = document.getElementById("triageSummary");
  if (!healthBox || !turnsBox || !watchBox || !summary) return;

  const health = (recentPayload && recentPayload.health)
    || (deskDigest && deskDigest.marketHealth) || [];
  healthBox.textContent = "";
  if (health.length) {
    const title = document.createElement("h3");
    title.className = "health-title";
    title.textContent = "Market health";
    const legend = document.createElement("span");
    legend.className = "health-legend";
    legend.append(glanceSpan("t-up", "▲ bullish"), glanceSpan("t-down", "▼ bearish"), glanceSpan("t-muted", "● neutral"));
    title.append(legend);
    healthBox.append(title);
    for (const m of health) {
      const row = document.createElement("div");
      row.className = "health-row";
      const name = document.createElement("span");
      name.className = "health-market";
      name.textContent = m.market;
      const bar = document.createElement("span");
      bar.className = "health-bar";
      bar.setAttribute("role", "img");
      bar.setAttribute("aria-label", typeof healthText === "function" ? healthText(m) : "");
      for (const [key] of (typeof HEALTH_PARTS !== "undefined" ? HEALTH_PARTS : [["bullish"], ["bearish"], ["neutral"]])) {
        const n = m[key] || 0;
        if (!n || !m.judged) continue;
        const seg = document.createElement("span");
        seg.className = "health-seg seg-" + key;
        seg.style.flexGrow = String(n);
        bar.append(seg);
      }
      const nums = document.createElement("span");
      nums.className = "health-nums";
      if (typeof healthPieces === "function") {
        const pieces = healthPieces(m);
        for (const p of pieces.parts) nums.append(glanceSpan("t-" + p.tone, p.text));
        nums.append(glanceSpan("health-of", "/" + pieces.of));
        nums.title = pieces.title;
        row.title = pieces.title;
      } else {
        nums.textContent = typeof healthText === "function" ? healthText(m) : `${m.bullish}▲ ${m.bearish}▼`;
      }
      row.append(name, bar, nums);
      healthBox.append(row);
    }
  } else {
    const p = document.createElement("p");
    p.className = "watch-hint";
    p.textContent = "Market health loads with the recent scan.";
    healthBox.append(p);
  }

  const turns = (deskDigest && deskDigest.freshTurns) || [];
  turnsBox.textContent = "";
  const turnsTitle = document.createElement("h3");
  turnsTitle.className = "triage-sub";
  turnsTitle.textContent = turns.length ? `Fresh turns (${turns.length})` : "Fresh turns";
  turnsBox.append(turnsTitle);
  if (!turns.length) {
    const p = document.createElement("p");
    p.className = "watch-hint";
    p.textContent = "None in the last scan.";
    p.title = "No name turned on its newest bar in the last scan.";
    turnsBox.append(p);
  } else {
    const ul = document.createElement("ul");
    ul.className = "triage-list";
    for (const t of turns.slice(0, 10)) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "triage-chip " + (t.direction || "");
      btn.textContent = `${t.ticker || t.symbol} ${t.direction === "bearish" ? "▼" : "▲"}`;
      btn.title = `${t.market || ""} · ${t.direction}`;
      const sym = t.symbol;
      btn.addEventListener("click", () => { if (sym && typeof loadChart === "function") loadChart(sym); });
      li.append(btn);
      ul.append(li);
    }
    turnsBox.append(ul);
  }

  drawTriageWatch(watchBox);
  const fullSummary = (deskDigest && deskDigest.summary)
    || (recentPayload && recentPayload.note)
    || "Waiting for the first scan…";
  const pills = typeof summaryPills === "function" ? summaryPills(deskDigest) : [];
  if (pills.length) {
    drawGlancePills(summary, pills);
    summary.classList.add("glance-pills");
    summary.setAttribute("role", "group");
  } else {
    summary.classList.remove("glance-pills");
    summary.removeAttribute("role");
    summary.textContent = fullSummary;
  }
  summary.title = fullSummary;
  summary.setAttribute("aria-label", fullSummary);
  const markets = (recentPayload && recentPayload.markets)
    || (deskDigest && deskDigest.markets) || [];
  if (typeof drawStalenessStrip === "function") drawStalenessStrip(markets);
  if (typeof drawYieldCurveChip === "function") {
    drawYieldCurveChip((recentPayload && recentPayload.rows)
      || (deskPacket && deskPacket.recentSample) || []);
  }
  if (typeof drawSweepPresets === "function") drawSweepPresets();
  if (typeof drawCompareHealthBoard === "function") drawCompareHealthBoard();
  if (typeof drawAgainstMarketStrip === "function") drawAgainstMarketStrip();
  if (typeof drawMorningRibbon === "function") {
    drawMorningRibbon(deskSectors, recentPayload || { rows: (deskPacket && deskPacket.recentSample) || [] });
  }
  if (typeof drawPacketStamp === "function") {
    drawPacketStamp(deskPacket || (deskDigest && { generatedAt: deskDigest.generatedAt, fromDisk: !deskDigest.online }));
  }
  if (typeof desksuggestOnDesk === "function") {
    const rows = (recentPayload && recentPayload.rows)
      || (deskPacket && deskPacket.recentSample) || [];
    desksuggestOnDesk(deskDigest, deskPacket, rows);
  }
  root.hidden = false;
}

/* Only the "Watched" column: used when the rail redraws so health and
   fresh-turns are not rebuilt from scratch every quote tick. */
function drawTriageWatch(watchBox) {
  const box = watchBox || document.getElementById("triageWatch");
  if (!box) return;
  box.textContent = "";
  const wTitle = document.createElement("h3");
  wTitle.className = "triage-sub";
  box.append(wTitle);
  const changeList = document.getElementById("watchChangeList");
  const flips = changeList ? changeList.querySelectorAll("li").length : 0;
  const n = (typeof state !== "undefined" && state.watch) ? state.watch.length : 0;
  wTitle.textContent = n ? `Watched (${n})` : "Watched";
  if (flips) {
    const badge = glanceSpan("glance-badge", `${flips} changed`);
    badge.title = `${flips} badge change${flips === 1 ? "" : "s"} since last visit`;
    wTitle.append(" ", badge);
  }
  if (!n) {
    const p = document.createElement("p");
    p.className = "watch-hint";
    p.textContent = "Add symbols from a chart to fill this strip.";
    box.append(p);
  }
  if (typeof state !== "undefined" && state.watch && state.watch.length) {
    const ul = document.createElement("ul");
    ul.className = "triage-list";
    for (const item of state.watch.slice(0, 8)) {
      const q = state.watchQuotes[item.symbol];
      const t = q && q.data && q.data.trend;
      const phrase = t && typeof badgePhrase === "function" ? badgePhrase(t) : (t && t.label) || "…";
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      const look = typeof watchChipParts === "function" ? watchChipParts(t) : { tone: "none", lean: "" };
      btn.className = "triage-chip watch-chip tone-" + look.tone;
      const pct = q && Number.isFinite(q.pct) ? q.pct : null;
      // Shape as well as colour, so the label reads without colour vision.
      btn.append(glanceSpan("watch-chip-mark", look.mark), glanceSpan("watch-chip-sym", item.symbol.split(":").pop()));
      if (look.lean) btn.append(glanceSpan("watch-chip-lean", look.lean));
      if (pct != null) btn.append(glanceSpan("watch-chip-pct " + (pct >= 0 ? "t-up" : "t-down"), glanceSigned(pct, 1)));
      btn.title = `${item.symbol} · ${phrase}` + (pct != null ? ` · ${glanceSigned(pct, 1)}` : "");
      btn.setAttribute("aria-label", btn.title);
      btn.addEventListener("click", () => loadChart(item.symbol));
      li.append(btn);
      ul.append(li);
    }
    box.append(ul);
  }
}

/* ---- label-flip ring (browser) ----------------------------------------- */

function ringLabelFlip(symbol, prior, current) {
  if (!labelFlipArmed()) return;
  const text = `${symbol}: ${prior} → ${current}`;
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "granted") {
      const n = new Notification("Trend change: " + symbol, { body: text, tag: "apd-flip-" + symbol });
      n.onclick = () => { window.focus(); loadChart(symbol); n.close(); };
    }
  } catch {}
  const banner = document.getElementById("alarmBanner");
  if (banner) {
    const p = document.createElement("p");
    p.className = "alarm-ring";
    p.textContent = "↻ " + text + " ";
    const ok = document.createElement("button");
    ok.type = "button"; ok.className = "ghost-btn"; ok.textContent = "Dismiss";
    ok.addEventListener("click", () => { p.remove(); banner.hidden = !banner.children.length; });
    p.append(ok);
    banner.append(p);
    banner.hidden = false;
  }
  try {
    if (typeof alarmAudio !== "undefined" && alarmAudio) {
      if (alarmAudio.state === "suspended") alarmAudio.resume();
      const osc = alarmAudio.createOscillator(), gain = alarmAudio.createGain();
      osc.frequency.value = 660;
      gain.gain.value = 0.1;
      osc.connect(gain).connect(alarmAudio.destination);
      osc.start(); osc.stop(alarmAudio.currentTime + 0.15);
    }
  } catch {}
}

function noteWatchLabelFlip(symbol, prior, current) {
  if (!prior || !current || prior === current) return;
  ringLabelFlip(symbol, prior, current);
}
