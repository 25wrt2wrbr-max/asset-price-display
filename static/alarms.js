"use strict";

/* ---- price alarms ----
   An alarm is a level on one asset's plotted price. It fires once, when a
   fresh reading lands on the other side of the level from the reading before
   it (or on it). Alarms are saved in this browser and outlive the chart:
   opening another asset does not disarm them. Every armed symbol is re-read
   on its own clock, whichever asset the chart is showing, and also whenever
   the chart or a watchlist row happens to load that symbol.

   A disk copy (`cached`) or a series the source stopped printing is not a
   live price, so it is never used to fire or to move the reference. */
const ALARM_KEY = "apd-alarms";
const ALARM_POLL = 60 * 1000;

let alarms = [];
let alarmAudio = null;

/* The beep must never stop the user's music. "ambient" asks Safari to mix
   the page's sound with other apps instead of taking the audio over, and the
   context sleeps between beeps so the page holds no sound session at rest. */
try { if (navigator.audioSession) navigator.audioSession.type = "ambient"; } catch {}

/* Called inside a click: make the beep allowed later, then go quiet again. */
let alarmAudioUnlocked = false;
function unlockAlarmAudio() {
  // Once per page: later clicks leave the sound system alone, so they cannot
  // touch music playing in other apps.
  if (alarmAudioUnlocked) return;
  alarmAudioUnlocked = true;
  try {
    if (!alarmAudio) alarmAudio = new (window.AudioContext || window.webkitAudioContext)();
    const ctx = alarmAudio;
    // A held beep plays right after this click; putting the context to sleep
    // here would land after its resume and silence it.
    const keepAwake = () => alarmBeepWaiting || alarmSleepTimer;
    const hold = !!alarmBeepWaiting;
    if (ctx.state === "suspended") {
      ctx.resume().then(() => { if (!hold && !keepAwake()) ctx.suspend(); }).catch(() => {});
    } else if (ctx.state === "running" && !hold && !keepAwake()) ctx.suspend().catch(() => {});
  } catch {}
}

/* Play `count` beeps, then put the context back to sleep. */
/* A beep asked for before the page was clicked once: the browser keeps it
   silent, so it plays on the first click or key instead of being lost. */
let alarmBeepWaiting = null;
/* One sleep timer for every beep, set to the end of the longest one still
   playing, so a short beep never cuts a longer alarm started after it. */
let alarmSleepTimer = null;
let alarmSleepAt = 0;

function alarmBeep(freq, count, vol, len, gap) {
  const blocked = navigator.userActivation && !navigator.userActivation.hasBeenActive;
  if (blocked) {
    // A price alarm's run of beeps outranks a lone blip: the quieter one
    // never replaces a held alarm.
    if (!alarmBeepWaiting || count >= alarmBeepWaiting[1]) alarmBeepWaiting = [freq, count, vol, len, gap];
    return;
  }
  try {
    if (!alarmAudio) alarmAudio = new (window.AudioContext || window.webkitAudioContext)();
  } catch { return; }
  const ctx = alarmAudio;
  const play = () => {
    const t0 = ctx.currentTime;
    for (let i = 0; i < count; i++) {
      const osc = ctx.createOscillator(), gain = ctx.createGain();
      osc.frequency.value = freq;
      gain.gain.value = vol;
      osc.connect(gain).connect(ctx.destination);
      osc.start(t0 + i * gap); osc.stop(t0 + i * gap + len);
    }
    const wait = Math.ceil(((count - 1) * gap + len) * 1000) + 300;
    const end = Date.now() + wait;
    if (alarmSleepTimer && end <= alarmSleepAt) return;
    if (alarmSleepTimer) clearTimeout(alarmSleepTimer);
    alarmSleepAt = end;
    alarmSleepTimer = setTimeout(() => {
      alarmSleepTimer = null;
      ctx.suspend().catch(() => {});
    }, wait);
  };
  try {
    if (ctx.state === "suspended") ctx.resume().then(play).catch(() => {});
    else play();
  } catch {}
}
/* Ids the user just armed again. The next save tells the server to drop the
   fired flag. A plain save must not, or a tab that has not heard about a
   firing yet would wipe it. */
let pendingRearm = new Set();

function loadAlarms() {
  try {
    const raw = JSON.parse(localStorage.getItem(ALARM_KEY) || "[]");
    alarms = Array.isArray(raw) ? raw.filter((a) =>
      a && typeof a.symbol === "string" && Number.isFinite(a.target)) : [];
  } catch { alarms = []; }
}

function saveAlarms() {
  try { localStorage.setItem(ALARM_KEY, JSON.stringify(alarms)); } catch {}
  syncAlarmsToServer();
}

function syncAlarmBadge() {
  const fired = alarms.filter((a) => a.fired).length;
  try {
    if (typeof navigator === "undefined") return;
    if (fired > 0 && typeof navigator.setAppBadge === "function") {
      Promise.resolve(navigator.setAppBadge(fired)).catch(() => {});
    } else if (fired === 0 && typeof navigator.clearAppBadge === "function") {
      Promise.resolve(navigator.clearAppBadge()).catch(() => {});
    }
  } catch {}
}

function mergeAlarmHistory(res) {
  if (Array.isArray(res?.history) && logFirings(res.history)) drawAlarms();
}

function syncAlarmsToServer() {
  if (typeof postJSON !== "function") {
    pendingRearm.clear();
    return;
  }
  const ids = [...pendingRearm];
  const body = alarms.map((a) => ids.includes(a.id) ? { ...a, rearm: true } : a);
  postJSON("/api/alarms", body).then((res) => {
    ids.forEach((id) => pendingRearm.delete(id));
    mergeAlarmHistory(res);
  }).catch(() => {});
}

/* The server holds a newer arming of this alarm (a desk restore or a stale
   tab posted an older one): the server's copy is the one it watches, so the
   page takes it over and both show the same level. */
function adoptNewerServerAlarm(local, srv) {
  if (!srv || pendingRearm.has(local.id) || !((srv.armedAt || 0) > (local.armedAt || 0))) return false;
  Object.keys(local).forEach((k) => delete local[k]);
  Object.assign(local, srv);
  return true;
}

function sameMove(local, srv) {
  return local.trail ? srv.trail === local.trail
    : local.flipTrail ? srv.flipTrail === local.flipTrail
    : srv.target === local.target;
}

function mergeCloseProgress(local, srv) {
  if (!srv || !local.onClose || !srv.onClose || pendingRearm.has(local.id) ||
      (srv.armedAt || 0) !== (local.armedAt || 0) || srv.afterT == null ||
      (local.afterT != null && local.afterT >= srv.afterT) ||
      !sameMove(local, srv) ||
      local.closeCount !== srv.closeCount) return false;
  local.afterT = srv.afterT;
  if (local.closeCount) local.streak = srv.streak || 0;
  if (local.trail) { local.target = srv.target; local.high = srv.high; }
  if (local.flipTrail) local.target = srv.target;
  return true;
}

async function restoreAlarmsFromServer() {
  if (typeof requestJSON !== "function") return;
  try {
    const res = await requestJSON("/api/alarms");
    mergeAlarmHistory(res);
    const remote = Array.isArray(res && res.alarms) ? res.alarms : [];
    if (!remote.length) {
      if (alarms.length) syncAlarmsToServer();
      return;
    }
    if (!alarms.length) {
      alarms = remote;
      try { localStorage.setItem(ALARM_KEY, JSON.stringify(alarms)); } catch {}
      drawAlarms();
      redrawChartForAlarm();
      return;
    }
    // Merge any alarm fired on the server while Safari was closed.
    const byId = new Map(remote.map((a) => [a.id, a]));
    let changed = false;
    for (const local of alarms) {
      const srv = byId.get(local.id);
      const oldFiredAt = local.fired && Number.isFinite(local.fired.at) ? local.fired.at : 0;
      const wasFired = Boolean(local.fired);
      const adopted = adoptNewerServerAlarm(local, srv);
      if (adopted) changed = true;
      if (mergeCloseProgress(local, srv)) changed = true;
      const firedIsNew = Boolean(local.fired) && (!wasFired ||
        (Number.isFinite(local.fired.at) ? local.fired.at : 0) > oldFiredAt);
      if (firedIsNew && !pendingRearm.has(local.id)) {
        // Adopting a newer server arming already fired is news too,
        // including a second firing after another device re-armed it.
        changed = true;
        ringAlarm(local);
        continue;
      }
      if (srv && (srv.armedAt || 0) === (local.armedAt || 0) && srv.fired &&
          !local.fired && !pendingRearm.has(local.id) && sameMove(local, srv) &&
          srv.fired.at > (local.armedAt || 0)) {
        local.fired = srv.fired;
        local.last = srv.last;
        if (local.trail) { local.target = srv.target; local.high = srv.high; }
        if (local.flipTrail) local.target = srv.target;
        changed = true;
        ringAlarm(local);
      }
    }
    if (changed) {
      try { localStorage.setItem(ALARM_KEY, JSON.stringify(alarms)); } catch {}
      drawAlarms();
    } else {
      syncAlarmsToServer();
    }
  } catch {}
}

/* The server reads armed symbols too, and often sees a crossing before this
   tab does (a hidden tab's timers are slowed or paused). Asked on a short
   clock and when the tab comes back, so a firing never waits for a reload.
   Read only: nothing is posted back. */
const ALARM_SYNC = 15 * 1000;

async function pullServerFirings() {
  if (typeof requestJSON !== "function" || !alarms.some((a) => !a.fired)) return;
  let remote;
  try { remote = (await requestJSON("/api/alarms")).alarms; } catch { return; }
  if (!Array.isArray(remote)) return;
  const byId = new Map(remote.map((a) => [a.id, a]));
  const rang = [];
  let progressed = false;
  for (const local of alarms) {
    const srv = byId.get(local.id);
    const oldFiredAt = local.fired && Number.isFinite(local.fired.at) ? local.fired.at : 0;
    const wasFired = Boolean(local.fired);
    const adopted = adoptNewerServerAlarm(local, srv);
    if (adopted) progressed = true;
    if (mergeCloseProgress(local, srv)) progressed = true;
    if (!srv || !srv.fired || pendingRearm.has(local.id)) continue;
    if (adopted) {
      // adoptNewerServerAlarm copied srv.fired into local already.
      if (local.fired && (!wasFired ||
          (Number.isFinite(local.fired.at) ? local.fired.at : 0) > oldFiredAt)) {
        rang.push(local);
      }
      continue;
    }
    if (local.fired) continue;
    // An answer from before the user changed or armed it again is not news.
    const same = sameMove(local, srv);
    if (!same || srv.fired.at <= (local.armedAt || 0)) continue;
    if (local.trail) { local.target = srv.target; local.high = srv.high; }
    if (local.flipTrail) local.target = srv.target;
    local.fired = srv.fired;
    local.last = srv.last;
    rang.push(local);
  }
  if (!rang.length && !progressed) return;
  try { localStorage.setItem(ALARM_KEY, JSON.stringify(alarms)); } catch {}
  rang.forEach(ringAlarm);
  drawAlarms();
  if (progressed) redrawChartForAlarm();
  else rang.forEach((a) => redrawChartForAlarm(a.symbol));
}

/* A reloaded page may not make sound until it is clicked once, so the first
   click or key readies the beep for alarms set before the reload. */
function readyAlarmSound() {
  // Always: trend-change beeps need sound too, not only armed price alarms.
  unlockAlarmAudio();
  if (alarmBeepWaiting) {
    const args = alarmBeepWaiting;
    alarmBeepWaiting = null;
    alarmBeep(...args);
  }
}

function redrawChartForAlarm(symbol) {
  if (typeof state === "undefined" || !state.data || typeof drawChart !== "function") return;
  if (!symbol || alarmSym(state.data.symbol) === alarmSym(symbol)) {
    drawChart({ keep: true });
  }
}

const alarmSym = (s) => String(s || "").trim().toUpperCase();

/* The price an alarm reads: the newest bar's close, the same figure the hero
   number shows. Null when the payload is not a live reading. */
function alarmPrice(data) {
  if (!data || data.cached || data.staleDays != null) return null;
  const pts = data.points || [];
  const last = pts[pts.length - 1];
  return last && Number.isFinite(last.c) ? last.c : null;
}

/* Did the move from `prev` to `now` cross `target`? Touching counts. A
   reading that sits exactly on the level is not a side, so it never arms a
   cross by itself. Pure, so the test can call it. */
function alarmCrossed(prev, now, target) {
  if (!Number.isFinite(prev) || !Number.isFinite(now)) return null;
  if (prev < target && now >= target) return "up";
  if (prev > target && now <= target) return "down";
  return null;
}

/* ---- close-only alarms ----
   A close alarm ignores the price during the day. It fires once when a
   settled daily close is at or past its level: at or above when the level was
   set above the price, at or below when set below. A bar counts as settled
   when the server calls the newest bar a close (`lastBarBasis` "close" or
   "overnight"); a live, pre-market, after-hours or weekend newest bar is still
   moving, so only the bars before it count. A disk copy never counts. Only
   closes after the one that was newest when the alarm was armed (`afterT`)
   are judged, so a close from before arming never sets it off. */
function settledBars(data) {
  if (!data || data.cached || data.staleDays != null) return null;
  const pts = (data.points || []).filter((p) => p && Number.isFinite(p.c) && p.t != null);
  if (!pts.length || pts.some((p, i) => !Number.isFinite(p.t) || (i && p.t <= pts[i - 1].t))) return null;
  const basis = data.lastBarBasis;
  if (basis === "close" || basis === "overnight") return pts;
  if (basis === "live" || basis === "pre" || basis === "after" || basis === "weekend") {
    return pts.slice(0, -1);
  }
  return null;                       // no word on the newest bar: no call
}

function newestSettledT(data) {
  const pts = settledBars(data);
  return pts && pts.length ? pts[pts.length - 1].t : null;
}

/* Does this close meet the alarm? Pure, so the test can call it. */
function closeMeets(side, close, target) {
  if (!Number.isFinite(close) || !Number.isFinite(target)) return false;
  return side === "below" ? close <= target : close >= target;
}

function snapAlarmTarget(data, target, mode) {
  let t = Number(target);
  if (!Number.isFinite(t)) return null;
  // PSE names: snap to a valid tick so the alert matches what can be traded.
  const sym = String(data && data.symbol || "").toUpperCase();
  const pse = data && data.currency === "PHP"
    && (sym.startsWith("PSE:") || sym.startsWith("EDGE:") || sym.endsWith(".PS")
      || Number.isFinite(data.boardLot));
  if (pse && typeof pseRoundToTick === "function") {
    const snapped = pseRoundToTick(t, mode === "up" || mode === "down" ? mode : "nearest");
    if (Number.isFinite(snapped)) t = snapped;
  }
  return t;
}

/* ---- neutral stop ----
   A close alarm whose level is the neutral flip price (flip.py) on the side
   of the armed label: it moves both ways as the flip level moves. Twin of
   flip.stop_level and the flipTrail branch in notify.py. */
const NEUTRAL_REACH = 2;
const NEUTRAL_STEPS = 48;
const NEUTRAL_GRID = 96;

/* The label the server gave this chart, read again on other closes: the replay
   whose points follow the price where the payload carries its rule, else the
   shared classifier. `closes` line up with the first drawn bars. */
function chartLabel(closes, data) {
  const rule = data && data.trend && data.trend.reversal && data.trend.reversal.rule;
  if (!rule) return Trend.classify(closes).label;
  const clean = (rows) => (rows || []).filter((p) => p && p.t != null && Number.isFinite(p.c));
  const tail = clean(data.historyTail), drawn = clean(data.points).slice(0, closes.length);
  const call = Reversal.replay(tail.concat(drawn).map((p) => p.t),
    tail.map((p) => p.c).concat(closes.slice(0, drawn.length)), rule);
  return call ? call.label : "neutral";
}

function neutralStopLevel(closes, base, data) {
  if (typeof Trend === "undefined" || !Trend.classify || !closes || closes.length < 4) return null;
  if (base !== "bullish" && base !== "bearish") return null;
  const head = closes.slice(0, -1), last = closes[closes.length - 1];
  if (!(last > 0) || closes.some((c) => !(c > 0))) return null;
  const labelAt = (x) => chartLabel(head.concat([x]), data);
  let near, far;
  if (labelAt(last) === base) {
    // The newest close still carries the label: the edge is the one nearest
    // it on the side leaving the label.
    near = last;
    far = base === "bullish" ? last / NEUTRAL_REACH : last * NEUTRAL_REACH;
    if (labelAt(far) === base) return null;
  } else {
    // Already outside `base`: find the nearest transition inside the reach on
    // a geometric grid, then bisect. The classifier is not guaranteed to be
    // monotonic in one changed close.
    const lo = last / NEUTRAL_REACH, hi = last * NEUTRAL_REACH;
    const grid = [];
    for (let k = 0; k <= NEUTRAL_GRID; k++) grid.push(lo * Math.pow(hi / lo, k / NEUTRAL_GRID));
    grid.push(last);
    grid.sort((a, b) => a - b);
    const points = [];
    for (const x of grid) {
      if (!points.length || x !== points[points.length - 1][0]) points.push([x, labelAt(x)]);
    }
    let best = null;
    for (let i = 0; i + 1 < points.length; i++) {
      const [x0, l0] = points[i], [x1, l1] = points[i + 1];
      if ((l0 === base) === (l1 === base)) continue;
      const tie = Math.abs((x0 + x1) / 2 - last);
      if (best === null || tie < best[0]) {
        near = l0 === base ? x0 : x1;
        far = l0 === base ? x1 : x0;
        best = [tie, near, far];
      }
    }
    if (best === null) return null;
    near = best[1]; far = best[2];
  }
  for (let i = 0; i < NEUTRAL_STEPS; i++) {
    const mid = Math.sqrt(near * far);
    if (labelAt(mid) === base) near = mid;
    else far = mid;
    if (Math.abs(far - near) <= Math.abs(last) * 2e-5) break;
  }
  return far;
}

function neutralStopSpec(data) {
  const label = data && data.trend && data.trend.label;
  const f = data && data.flip;
  if (!f || (label !== "bullish" && label !== "bearish")) return null;
  // On a yield chart the trend label is the bond-price direction, while the
  // flip levels and plotted closes stay in yield direction. Use the raw series
  // label for the trail and the edge key for the side.
  const raw = data && data.yieldSeries
    ? (data.yieldTrend && data.yieldTrend.label) ||
      (data.trend && data.trend.yieldLabel) || label
    : label;
  if (raw !== "bullish" && raw !== "bearish") return null;
  let side = null;
  let e = null;
  for (const key of ["down", "up"]) {
    const edge = f[key];
    if (edge && edge.to === "neutral" && Number.isFinite(edge.price)) {
      side = key === "down" ? "below" : "above";
      e = edge;
      break;
    }
  }
  if (!e) return null;
  return { label: raw, side, target: e.price };
}

/* ---- trailing close stop ----
   A close alarm whose level follows the highest settled close since it was
   set. `trail` is the gap as a fraction, fixed when armed; the level only
   ever moves up. Twin of the trail branch in notify.py. */
function trailGap(ref, target) {
  return Number.isFinite(ref) && target > 0 && target < ref ? 1 - target / ref : null;
}

function trailRef(data, price) {
  const pts = (data && data.points) || [];
  return Number.isFinite(price) ? price : pts.length ? pts[pts.length - 1].c : null;
}

/* Judge one settled close: true when it fires, else the level may rise. */
function trailStep(a, close, gateOk) {
  if (gateOk && close < a.target) return true;
  if (close > a.high) {
    a.high = close;
    a.target = Math.max(a.target, close * (1 - a.trail));
  }
  return false;
}

function addAlarm(data, target, needLabel, onClose, trailing, closeCount = 1, flipTrail = null) {
  const price = alarmPrice(data);
  const ft = flipTrail === "bullish" || flipTrail === "bearish" ? flipTrail : null;
  const want = !ft && (needLabel === "bullish" || needLabel === "bearish") ? needLabel : null;
  const snapped = snapAlarmTarget(data, target);
  if (!Number.isFinite(snapped)) return null;
  const ref = trailRef(data, price);
  const trail = trailing && !ft ? trailGap(ref, snapped) : null;
  if (trailing && !ft && trail === null) return null;   // a stop must start below the price
  const a = {
    id: Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
    symbol: data.symbol,
    name: data.name || data.symbol,
    target: snapped,
    last: price,                 // the reading the next one is compared with
    unit: data.unit || null,
    currency: data.currency || null,
    priceHint: Number.isFinite(Number(data.priceHint)) ? Number(data.priceHint) : null,
    // Optional filter: fire only while the chart's current label matches.
    // Descriptive gate on today's badge — not a forecast that it will stay.
    needLabel: want,
    created: Date.now(),
    onClose: !!onClose || !!trailing || !!ft,
    fired: null,                 // {at, price, dir} once it has gone off
  };
  if (ft) {
    a.flipTrail = ft;
    a.side = ft === "bullish" ? "below" : "above";
  } else if (a.onClose && !trailing && Number.isInteger(closeCount) && closeCount >= 2 && closeCount <= 30) {
    a.closeCount = closeCount;
    a.streak = 0;
  }
  if (trailing && !ft) { a.trail = trail; a.high = ref; }
  if (a.onClose) armCloseAlarm(a, data, price);
  alarms.push(a);
  saveAlarms();
  redrawChartForAlarm(a.symbol);
  return a;
}

/* Fix a close alarm's side and the close it waits past. The side comes from
   the price now (or the newest drawn close), never from a later reading. */
function armCloseAlarm(a, data, price) {
  const pts = (data && data.points) || [];
  const ref = Number.isFinite(price) ? price
    : (pts.length && Number.isFinite(pts[pts.length - 1].c) ? pts[pts.length - 1].c : a.last);
  if (a.closeCount) a.streak = 0;
  a.side = a.trail || a.flipTrail === "bullish" ? "below"
    : a.flipTrail === "bearish" ? "above"
    : Number.isFinite(ref) && a.target < ref ? "below" : "above";
  a.afterT = newestSettledT(data);   // null: the first live read sets it
}

function alarmSnapData(a) {
  if (typeof state !== "undefined" && state.data && alarmSym(state.data.symbol) === alarmSym(a.symbol)) {
    return state.data;
  }
  return { symbol: a.symbol, currency: a.currency, unit: a.unit };
}

/* The newest live price for this symbol, when the open chart is that asset.
   A disk copy is not used, same rule as firing. */
function liveAlarmPrice(symbol) {
  if (typeof state === "undefined" || !state.data) return null;
  if (alarmSym(state.data.symbol) !== alarmSym(symbol)) return null;
  return alarmPrice(state.data);
}

/* Arm a triggered alarm again, at `target` (the old level, or a new one).
   The last live price becomes the new reference, so it waits for a fresh
   cross instead of ringing for the cross that already happened. */
function rearmAlarm(id, target) {
  const a = alarms.find((x) => x.id === id);
  if (!a) return { ok: false, reason: "missing" };
  const snapped = snapAlarmTarget(alarmSnapData(a), target);
  if (!Number.isFinite(snapped) || (snapped <= 0 && a.unit !== "%")) {
    return { ok: false, reason: "bad" };
  }
  const live = liveAlarmPrice(a.symbol);
  if (!a.onClose && live !== null && live === snapped) {
    return { ok: false, reason: "now" };
  }
  let level = snapped;
  if (a.trail) {
    const ref = live !== null ? live : a.last;
    // The list's box shows the level rounded, so that counts as unchanged too.
    const same = [a.target, Number(alarmInputValue(a))]
      .some((v) => snapped === snapAlarmTarget(alarmSnapData(a), v));
    if (same && Number.isFinite(ref)) {
      level = ref * (1 - a.trail);           // same level asked: same gap, from today
    } else {
      const gap = trailGap(ref, snapped);
      if (gap === null) return { ok: false, reason: "above" };
      a.trail = gap;
    }
    a.high = ref;
  }
  a.target = level;
  a.fired = null;
  a.armedAt = Date.now();
  if (live !== null) a.last = live;
  if (a.onClose) {
    const data = live !== null ? state.data : null;
    armCloseAlarm(a, data, live);
  }
  pendingRearm.add(a.id);
  saveAlarms();
  redrawChartForAlarm(a.symbol);
  return { ok: true, alarm: a };
}

function alarmEditNote(text) {
  const note = document.getElementById("alarmEditNote");
  if (note) note.textContent = text || "";
}

function removeAlarm(id) {
  const gone = alarms.find((a) => a.id === id);
  alarms = alarms.filter((a) => a.id !== id);
  saveAlarms();
  drawAlarms();
  redrawChartForAlarm(gone && gone.symbol);
}

/* Every fresh payload for a symbol goes through here: the chart's own loads,
   the watchlist's row reads, and the alarm clock below. */
function checkAlarms(data) {
  const price = alarmPrice(data);
  if (price === null) return;
  const key = alarmSym(data.symbol);
  const labelNow = data.trend && data.trend.label;
  let changed = false;
  let rang = false;
  for (const a of alarms) {
    if (a.fired || alarmSym(a.symbol) !== key) continue;
    if (a.onClose) {
      const level = a.target;
      const r = checkCloseAlarm(a, data, labelNow);
      if (a.target !== level) redrawChartForAlarm(a.symbol);
      if (a.last !== price) { a.last = price; changed = true; }
      if (r) changed = true;
      if (r === "rang") rang = true;
      continue;
    }
    const dir = alarmCrossed(a.last, price, a.target);
    if (dir) {
      // Label gate: a filter on the chart's current label, not a forecast.
      // When the label does not match, leave `last` alone so a later reading
      // with the right label can still count as a cross.
      if (a.needLabel && labelNow !== a.needLabel) continue;
      changed = true;
      rang = true;
      a.last = price;
      a.fired = { at: Date.now(), price, dir };
      ringAlarm(a);
      continue;
    }
    // Stored and redrawn only when the price moved: the minute poll runs in
    // hidden tabs too, and most minutes nothing moves.
    if (a.last !== price) { a.last = price; changed = true; }
  }
  if (changed) { saveAlarms(); drawAlarms(); }
  return rang;
}

/* One close alarm against one fresh payload: "rang", "moved" (only the
   judged-close mark moved) or null. Every settled close after `afterT` is
   judged in order, so a day the page did not read is not skipped. */
function checkCloseAlarm(a, data, labelNow) {
  const pts = settledBars(data);
  if (!pts || !pts.length) return null;
  const newest = pts[pts.length - 1].t;
  if (a.afterT == null) { a.afterT = newest; return "moved"; }
  const fresh = pts.filter((p) => p.t > a.afterT);
  if (!fresh.length) return null;
  // Label gate: the chart's label now, the same filter as a crossing alarm.
  const gateOk = !a.needLabel || labelNow === a.needLabel;
  for (const p of fresh) {
    let met;
    if (a.flipTrail) {
      const closes = [];
      for (const q of pts) { closes.push(q.c); if (q.t === p.t) break; }
      let lvl = null;
      try {
        lvl = neutralStopLevel(closes, a.flipTrail, data);
      } catch {}
      if (lvl !== null) a.target = lvl;
      met = gateOk && closeMeets(a.side, p.c, a.target);
    } else {
      met = a.trail ? trailStep(a, p.c, gateOk) : gateOk && closeMeets(a.side, p.c, a.target);
    }
    if (a.closeCount) {
      a.streak = met ? (a.streak || 0) + 1 : 0;
      met = a.streak >= a.closeCount;
    }
    if (met) {
      a.afterT = p.t;
      a.fired = { at: Date.now(), price: p.c, dir: a.side === "below" ? "down" : "up", t: p.t, close: true };
      ringAlarm(a);
      return "rang";
    }
  }
  a.afterT = newest;
  return "moved";
}

function alarmInputValue(a) {
  const sample = { unit: a.unit, currency: a.currency, symbol: a.symbol, priceHint: a.priceHint };
  if (typeof digitsFor === "function") return Number(a.target).toFixed(digitsFor(sample));
  return String(a.target);
}

function alarmFmt(value, a) {
  return typeof formatPrice === "function"
    ? formatPrice(value, { unit: a.unit, currency: a.currency, symbol: a.symbol, priceHint: a.priceHint })
    : String(value);
}

function alarmMessage(a) {
  const f = a.fired;
  if (a.flipTrail) {
    return `${a.symbol} closed the day at ${alarmFmt(f.price, a)}, ` +
      `${a.side === "below" ? "at or below" : "at or above"} your neutral stop at ${alarmFmt(a.target, a)}.`;
  }
  if (a.trail) {
    return `${a.symbol} closed the day at ${alarmFmt(f.price, a)}, ` +
      `below your trailing stop at ${alarmFmt(a.target, a)}.`;
  }
  if (a.onClose) {
    return `${a.symbol} closed the day at ${alarmFmt(f.price, a)}, ` +
      `${a.side === "below" ? "at or below" : "at or above"} your close alarm at ${alarmFmt(a.target, a)}.`;
  }
  return `${a.symbol} ${f.dir === "up" ? "rose to" : "fell to"} ${alarmFmt(f.price, a)}, ` +
    `crossing your alarm at ${alarmFmt(a.target, a)}.`;
}

function openNotifiedChart(symbol) {
  if (typeof symbol !== "string" || !symbol) return;
  if (typeof el !== "undefined" && el.input) el.input.value = symbol;
  if (typeof loadChart === "function") loadChart(symbol);
}

function showAppNotification(title, body, tag, symbol) {
  if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
  const options = { body, tag, requireInteraction: true, data: { symbol } };
  const fallback = () => {
    try {
      const n = new Notification(title, options);
      n.onclick = () => { window.focus(); openNotifiedChart(symbol); n.close(); };
    } catch {}
  };
  try {
    const sw = navigator.serviceWorker;
    if (sw && typeof sw.getRegistration === "function") {
      sw.getRegistration().then((reg) => {
        if (reg && typeof reg.showNotification === "function") {
          return Promise.resolve(reg.showNotification(title, options)).catch(fallback);
        }
        fallback();
      }).catch(fallback);
      return;
    }
  } catch {}
  fallback();
}

/* ---- fired-alarm history ----
   The last 12 firings, kept after the alarm is armed again or removed. */
const ALARM_HISTORY_KEY = "apd-alarm-history";
const ALARM_HISTORY_MAX = 12;

function loadAlarmHistory() {
  try {
    const raw = JSON.parse(localStorage.getItem(ALARM_HISTORY_KEY) || "[]");
    return Array.isArray(raw) ? raw.filter((h) => h && typeof h.symbol === "string" &&
      Number.isFinite(h.at) && Number.isFinite(h.price) && Number.isFinite(h.target)) : [];
  } catch { return []; }
}

/* Adds the firing of each fired alarm, once, newest first. */
function logFirings(list) {
  const history = loadAlarmHistory();
  const before = history.length;
  // Once the history is full, a firing older than its oldest entry was already
  // trimmed away: adding it again would only be trimmed again.
  const floor = before >= ALARM_HISTORY_MAX ? Math.min(...history.map((h) => h.at)) : -Infinity;
  for (const a of list) {
    const f = a && a.fired;
    if (!f || !Number.isFinite(f.at) || !Number.isFinite(f.price) || f.at < floor) continue;
    if (history.some((h) => h.id === a.id && h.at === f.at)) continue;
    history.push({ id: a.id, at: f.at, symbol: a.symbol, price: f.price, target: a.target, dir: f.dir,
      close: !!f.close, trail: !!a.trail, flipTrail: a.flipTrail || null,
      unit: a.unit, currency: a.currency, priceHint: a.priceHint });
  }
  if (history.length === before) return;
  history.sort((x, y) => y.at - x.at);
  try { localStorage.setItem(ALARM_HISTORY_KEY, JSON.stringify(history.slice(0, ALARM_HISTORY_MAX))); return true; } catch {}
}

function drawAlarmHistory() {
  const box = document.getElementById("alarmHistory");
  if (!box) return 0;
  const history = loadAlarmHistory();
  box.textContent = "";
  box.hidden = !history.length;
  if (!history.length) return 0;
  const head = document.createElement("h4");
  head.textContent = "Fired before";
  box.append(head);
  for (const h of history) {
    const tile = document.createElement("button");
    tile.type = "button";
    tile.className = "alarm-tile " + (h.dir === "down" ? "down" : "up");
    const when = new Date(h.at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
    const name = document.createElement("b");
    name.textContent = (h.dir === "down" ? "▼ " : "▲ ") + h.symbol;
    const price = document.createElement("span");
    price.textContent = alarmFmt(h.price, h);
    const day = document.createElement("small");
    day.textContent = when;
    tile.append(name, price, day);
    tile.title = `${h.symbol} ${h.close ? "closed at" : "reached"} ${alarmFmt(h.price, h)} against your ` +
      `${h.flipTrail ? "neutral stop" : h.trail ? "trailing stop" : "alarm"} at ${alarmFmt(h.target, h)}, ${when}. Click to chart it.`;
    tile.setAttribute("aria-label", tile.title);
    tile.addEventListener("click", () => { el.input.value = h.symbol; loadChart(h.symbol); });
    box.append(tile);
  }
  return history.length;
}

function ringAlarm(a) {
  logFirings([a]);
  const text = alarmMessage(a);
  // 1. a system notification, so it is seen with the tab in the background
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "granted") {
      showAppNotification("Price alarm: " + a.symbol, text, "apd-alarm-" + a.id, a.symbol);
    }
  } catch {}
  // 2. a banner on the page that stays until dismissed
  const banner = document.getElementById("alarmBanner");
  if (banner) {
    const p = document.createElement("p");
    p.className = "alarm-ring";
    p.textContent = "🔔 " + text + " ";
    const again = document.createElement("button");
    again.type = "button"; again.className = "ghost-btn"; again.textContent = "Arm again";
    again.addEventListener("click", () => {
      const result = rearmAlarm(a.id, a.target);
      if (!result.ok) {
        alarmEditNote(result.reason === "now"
          ? "That is the price now. Type a level above or below it in the alarm list."
          : "Type a price in the alarm list to arm it again.");
        return;
      }
      p.remove();
      banner.hidden = !banner.children.length;
      alarmEditNote("");
      drawAlarms();
      drawAlarmForm();
    });
    const ok = document.createElement("button");
    ok.type = "button"; ok.className = "ghost-btn"; ok.textContent = "Dismiss";
    ok.addEventListener("click", () => { p.remove(); banner.hidden = !banner.children.length; });
    const actions = document.createElement("span");
    actions.className = "alarm-ring-actions";
    actions.append(again, ok);
    p.append(actions);
    banner.append(p);
    banner.hidden = false;
  }
  // 3. a short beep
  alarmBeep(880, 3, 0.15, 0.2, 0.35);
  // 4. the tab title & Safari Dock badge, for a tab the reader is not looking at
  if (!document.title.startsWith("🔔")) document.title = "🔔 " + document.title;
  syncAlarmBadge();
}

/* ---- the form under the chart and the list in the rail ---- */
function alarmFormNumber(value, data) {
  const digits = typeof digitsFor === "function" ? digitsFor(data) : 2;
  return Number(value).toFixed(Math.min(Math.max(Number.isFinite(digits) ? digits : 2, 0), 8));
}

function alarmFormPrice(d) {
  return alarmPrice(d) ?? (d && d.points && d.points.length ? d.points[d.points.length - 1].c : null);
}

function drawAlarmForm() {
  const box = document.getElementById("alarmBox");
  if (!box) return;
  const d = state.data;
  const price = alarmFormPrice(d);
  box.hidden = !d || !Number.isFinite(price);
  if (box.hidden) return;
  const input = document.getElementById("alarmPrice");
  if (input.dataset.symbol !== d.symbol) {      // a new asset: start from its price
    input.value = price.toFixed(digitsFor(d));
    input.dataset.symbol = d.symbol;
    delete input.dataset.neutral;
  }
  const modeSel = document.getElementById("alarmOnClose");
  if (modeSel && modeSel.value === "neutral") {
    const spec = neutralStopSpec(d);
    if (spec) {
      input.value = alarmFormNumber(spec.target, d);
      input.dataset.neutral = "1";
    } else {
      input.value = price.toFixed(digitsFor(d));
      delete input.dataset.neutral;
    }
  }
  const own = alarms.filter((a) => !a.fired && alarmSym(a.symbol) === alarmSym(d.symbol)).length;
  document.getElementById("alarmNote").textContent =
    `Now ${formatPrice(price, d)}.` + (own ? ` ${own} alarm${own > 1 ? "s" : ""} armed on ${d.symbol}.` : "");
}

function alarmDistance(a) {
  if (a.fired || !Number.isFinite(a.last) || !Number.isFinite(a.target)) return null;
  const gap = Math.abs(a.target - a.last);
  if (!a.last) return null;
  const pct = 100 * gap / Math.abs(a.last);
  return { pct, text: pct.toFixed(1) + "% away" };
}

function drawAlarms() {
  const list = document.getElementById("alarmList");
  if (!list) return;
  const section = document.getElementById("alarmSection");
  logFirings(alarms);                 // also catches a firing from before this log
  const past = drawAlarmHistory();
  section.hidden = !alarms.length && !past;
  list.textContent = "";
  for (const a of alarms) {
    const li = document.createElement("li");
    li.className = "alarm-row" + (a.fired ? " is-fired" : "");
    const open = document.createElement("button");
    open.type = "button"; open.className = "alarm-open";
    open.textContent = a.symbol;
    open.title = "Show " + a.name;
    open.addEventListener("click", () => { el.input.value = a.symbol; loadChart(a.symbol); });
    const what = document.createElement("span");
    what.className = "alarm-what";
    let edit = null;
    if (a.fired) {
      what.textContent = `went off ${a.fired.dir === "up" ? "▲" : "▼"} at ${alarmFmt(a.fired.price, a)}` +
        (a.onClose ? " (day's close)" : "");
      edit = document.createElement("span");
      edit.className = "alarm-edit";
      const input = document.createElement("input");
      input.type = "text";
      input.inputMode = "decimal";
      input.autocomplete = "off";
      input.spellcheck = false;
      input.className = "alarm-price";
      input.value = alarmInputValue(a);
      input.setAttribute("aria-label", `Price for the ${a.symbol} alarm`);
      const arm = document.createElement("button");
      arm.type = "button";
      arm.className = "watch-io-btn";
      arm.textContent = "Arm again";
      arm.setAttribute("aria-label", `Arm the ${a.symbol} alarm again at this price`);
      const apply = () => {
        const target = Number(String(input.value).replace(/,/g, ""));
        const result = rearmAlarm(a.id, target);
        if (result.ok) {
          alarmEditNote("");
          drawAlarms();
          drawAlarmForm();
          return;
        }
        input.setAttribute("aria-invalid", "true");
        alarmEditNote(result.reason === "above" ? "A trailing stop starts below the price. Type a lower level."
          : result.reason === "now"
          ? "That is the price now. Pick a level above or below it."
          : "Type a price to arm the alarm at.");
      };
      arm.addEventListener("click", apply);
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") { ev.preventDefault(); apply(); }
      });
      edit.append(input, arm);
    } else {
      const side = a.trail ? "close < " : a.onClose ? (a.side === "below" ? "close ≤ " : "close ≥ ")
        : Number.isFinite(a.last) ? (a.target >= a.last ? "▲ " : "▼ ") : "";
      const gate = a.needLabel ? ` · only while ${a.needLabel}` : "";
      const lead = a.flipTrail
        ? `neutral stop ${a.side === "below" ? "≤ " : "≥ "}`
        : a.trail
        ? `trail ${(a.trail * 100).toFixed(1)}% (high ${alarmFmt(a.high, a)}) · `
        : `${side}`;
      what.textContent = `${lead}${alarmFmt(a.target, a)}` +
        (Number.isFinite(a.last) ? ` · now ${alarmFmt(a.last, a)}` : " · waiting for a live price") +
        gate + (a.closeCount ? " · " + (a.streak || 0) + "/" + a.closeCount + " closes" : "");
    }
    const del = document.createElement("button");
    del.type = "button"; del.className = "watch-io-btn";
    del.textContent = a.fired ? "Clear" : "Remove";
    del.setAttribute("aria-label", `${del.textContent} alarm on ${a.symbol} at ${alarmFmt(a.target, a)}`);
    del.addEventListener("click", () => { removeAlarm(a.id); drawAlarmForm(); });
    li.append(open, what);
    const distance = alarmDistance(a);
    if (distance) {
      const meter = document.createElement("meter");
      meter.min = 0;
      meter.max = 100;
      meter.value = Math.min(100, distance.pct);
      meter.setAttribute("aria-label", "Distance to target: " + distance.text);
      meter.title = distance.text + " from the latest price. Scale runs from zero to 100%.";
      what.append(document.createTextNode(" · " + distance.text + " "), meter);
    }
    if (edit) li.append(edit);
    li.append(del);
    list.append(li);
  }
  drawAlarmForm();
  syncAlarmBadge();
  if (typeof drawFlipBells === "function") drawFlipBells();
}

function bindAlarmForm() {
  const form = document.getElementById("alarmBox");
  if (!form) return;
  if (typeof navigator !== "undefined" && navigator.serviceWorker) {
    navigator.serviceWorker.addEventListener("message", (ev) => {
      if (ev.data && ev.data.type === "open-chart-symbol") openNotifiedChart(ev.data.symbol);
    });
  }
  const mode = document.getElementById("alarmOnClose");
  const countBox = document.getElementById("alarmCountBox");
  const countInput = document.getElementById("alarmCount");
  const priceInput = document.getElementById("alarmPrice");
  const syncMode = () => {
    const neutral = !!mode && mode.value === "neutral";
    if (priceInput) {
      priceInput.disabled = neutral;
      const d = state.data;
      const price = d ? alarmFormPrice(d) : null;
      if (neutral && d && Number.isFinite(price)) {
        const spec = neutralStopSpec(d);
        if (spec) {
          priceInput.value = alarmFormNumber(spec.target, d);
          priceInput.dataset.neutral = "1";
        } else {
          priceInput.value = price.toFixed(digitsFor(d));
          delete priceInput.dataset.neutral;
        }
      } else if (!neutral && priceInput.dataset.neutral) {
        if (d && Number.isFinite(price)) priceInput.value = price.toFixed(digitsFor(d));
        delete priceInput.dataset.neutral;
      }
    }
    if (countBox && countInput) {
      countBox.hidden = !mode || mode.value !== "consecutive";
      countInput.disabled = countBox.hidden;
    }
  };
  if (mode) {
    mode.addEventListener("change", syncMode);
    syncMode();
  }
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const d = state.data;
    const input = document.getElementById("alarmPrice");
    const note = document.getElementById("alarmNote");
    const closeSel = document.getElementById("alarmOnClose");
    const modeVal = closeSel ? closeSel.value : "";
    const neutral = modeVal === "neutral";
    const trailing = modeVal === "trail";
    const count = modeVal === "consecutive" ? Number(document.getElementById("alarmCount").value) : 1;
    let target;
    let spec = null;
    if (neutral) {
      spec = d ? neutralStopSpec(d) : null;
      if (!spec) {
        note.textContent = "No neutral flip level on this chart to trail.";
        return;
      }
      target = spec.target;
    } else {
      target = Number(String(input.value).replace(/,/g, ""));
      if (!d || !Number.isFinite(target) || target <= 0 && d.unit !== "%") {
        note.textContent = "Type a price to set the alarm at.";
        return;
      }
    }
    if (!d) return;
    const now = alarmPrice(d);
    if (modeVal === "consecutive" && !(Number.isInteger(count) && count >= 2 && count <= 30)) {
      note.textContent = "Type a whole number of closes from 2 to 30.";
      return;
    }
    const onClose = neutral || count > 1 || trailing || modeVal === "close";
    if (!neutral && !onClose && now !== null && now === target) {
      note.textContent = "That is the price now. Pick a level above or below it.";
      return;
    }
    const ref = trailRef(d, now);
    if (trailing && trailGap(ref, snapAlarmTarget(d, target)) === null) {
      note.textContent = `A trailing stop starts below the price. Type a level under ${formatPrice(ref, d)}.`;
      return;
    }
    // Asked inside the click, the only moment a browser lets a page ask.
    try {
      if (typeof Notification !== "undefined" && Notification.permission === "default") Notification.requestPermission();
    } catch {}
    unlockAlarmAudio();
    const needSel = document.getElementById("alarmNeedLabel");
    const needLabel = needSel ? needSel.value : "";
    const a = neutral
      ? addAlarm(d, target, "", true, false, 1, spec.label)
      : addAlarm(d, target, needLabel, onClose, trailing, count);
    drawAlarms();
    const denied = typeof Notification === "undefined" || Notification.permission === "denied";
    const shown = a ? a.target : target;
    if (a && a.target !== target && typeof pseRoundToTick === "function") {
      input.value = String(a.target);
    }
    note.textContent = (a && a.flipTrail
      ? `Neutral stop set at ${formatPrice(shown, d)}. It is the neutral flip level, moves with it both ways, and rings when a day closes at or past it.`
      : `Alarm set at ${formatPrice(shown, d)}` +
      (a && a.target !== target ? " (snapped to a valid PSE tick)" : "") +
      (needLabel ? ` (only while currently labelled ${needLabel})` : "") +
      (a && a.trail ? `. It trails ${(a.trail * 100).toFixed(1)}% under the highest close and only moves up` : "") +
      (a && a.closeCount ? `. Needs ${a.closeCount} consecutive closes at or past the level` : a && a.trail ? ". Rings on a close below the stop" : a && a.onClose ? `. It goes off only when a day closes ${a.side === "below" ? "at or below" : "at or above"} it` : "") + ".") +
      (denied ? " Browser notifications are off, so it will show on this page and beep." : "");
  });
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && document.title.startsWith("🔔 ")) document.title = document.title.slice(3);
  });
}

/* Re-read every armed symbol each minute, tab visible or not: an alarm has to
   work while the reader is looking at something else. A symbol the chart
   already read within the last minute is skipped, its answer already counted. */
async function pollAlarms() {
  const due = [...new Set(alarms.filter((a) => !a.fired).map((a) => a.symbol))];
  for (const symbol of due) {
    if (state.data && alarmSym(state.data.symbol) === alarmSym(symbol) &&
        Date.now() - (state.chartLoadedAt || 0) < ALARM_POLL - 5000) continue;
    try {
      const data = await requestJSON(
        `/api/chart?symbol=${encodeURIComponent(symbol)}&range=${RANGE}&interval=${INTERVAL}`);
      checkAlarms(data);
    } catch { /* an outage is not a crossing: try again next minute */ }
  }
}
