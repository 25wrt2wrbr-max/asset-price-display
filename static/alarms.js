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

function syncAlarmsToServer() {
  if (typeof postJSON !== "function") {
    pendingRearm.clear();
    return;
  }
  const ids = [...pendingRearm];
  const body = alarms.map((a) => ids.includes(a.id) ? { ...a, rearm: true } : a);
  postJSON("/api/alarms", body).then(() => {
    ids.forEach((id) => pendingRearm.delete(id));
  }).catch(() => {});
}

async function restoreAlarmsFromServer() {
  if (typeof requestJSON !== "function") return;
  try {
    const res = await requestJSON("/api/alarms");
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
      if (srv && srv.fired && !local.fired && !pendingRearm.has(local.id)) {
        local.fired = srv.fired;
        local.last = srv.last;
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
  for (const local of alarms) {
    const srv = byId.get(local.id);
    if (!srv || !srv.fired || local.fired || pendingRearm.has(local.id)) continue;
    // An answer from before the user changed or armed it again is not news.
    if (srv.target !== local.target || srv.fired.at <= (local.armedAt || 0)) continue;
    local.fired = srv.fired;
    local.last = srv.last;
    rang.push(local);
  }
  if (!rang.length) return;
  try { localStorage.setItem(ALARM_KEY, JSON.stringify(alarms)); } catch {}
  rang.forEach(ringAlarm);
  drawAlarms();
  rang.forEach((a) => redrawChartForAlarm(a.symbol));
}

/* A reloaded page may not make sound until it is clicked once, so the first
   click or key readies the beep for alarms set before the reload. */
function readyAlarmSound() {
  if (!alarms.some((a) => !a.fired)) return;
  try {
    if (!alarmAudio) alarmAudio = new (window.AudioContext || window.webkitAudioContext)();
    if (alarmAudio.state === "suspended") alarmAudio.resume();
  } catch {}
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
  if (!pts.length) return null;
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

function snapAlarmTarget(data, target) {
  let t = Number(target);
  if (!Number.isFinite(t)) return null;
  // PSE names: snap to a valid tick so the alert matches what can be traded.
  const sym = String(data && data.symbol || "").toUpperCase();
  const pse = data && data.currency === "PHP"
    && (sym.startsWith("PSE:") || sym.startsWith("EDGE:") || sym.endsWith(".PS")
      || Number.isFinite(data.boardLot));
  if (pse && typeof pseRoundToTick === "function") {
    const snapped = pseRoundToTick(t, "nearest");
    if (Number.isFinite(snapped)) t = snapped;
  }
  return t;
}

function addAlarm(data, target, needLabel, onClose) {
  const price = alarmPrice(data);
  const want = needLabel === "bullish" || needLabel === "bearish" ? needLabel : null;
  const snapped = snapAlarmTarget(data, target);
  if (!Number.isFinite(snapped)) return null;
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
    onClose: !!onClose,
    fired: null,                 // {at, price, dir} once it has gone off
  };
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
  a.side = Number.isFinite(ref) && a.target < ref ? "below" : "above";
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
  a.target = snapped;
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
      const r = checkCloseAlarm(a, data, labelNow);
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
    if (gateOk && closeMeets(a.side, p.c, a.target)) {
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
  if (a.onClose) {
    return `${a.symbol} closed the day at ${alarmFmt(f.price, a)}, ` +
      `${a.side === "below" ? "at or below" : "at or above"} your close alarm at ${alarmFmt(a.target, a)}.`;
  }
  return `${a.symbol} ${f.dir === "up" ? "rose to" : "fell to"} ${alarmFmt(f.price, a)}, ` +
    `crossing your alarm at ${alarmFmt(a.target, a)}.`;
}

function ringAlarm(a) {
  const text = alarmMessage(a);
  // 1. a system notification, so it is seen with the tab in the background
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "granted") {
      const n = new Notification("Price alarm: " + a.symbol, { body: text, tag: "apd-alarm-" + a.id, requireInteraction: true });
      n.onclick = () => { window.focus(); loadChart(a.symbol); n.close(); };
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
  try {
    if (alarmAudio) {
      if (alarmAudio.state === "suspended") alarmAudio.resume();
      const t0 = alarmAudio.currentTime;
      for (let i = 0; i < 3; i++) {
        const osc = alarmAudio.createOscillator(), gain = alarmAudio.createGain();
        osc.frequency.value = 880;
        gain.gain.value = 0.15;
        osc.connect(gain).connect(alarmAudio.destination);
        osc.start(t0 + i * 0.35); osc.stop(t0 + i * 0.35 + 0.2);
      }
    }
  } catch {}
  // 4. the tab title & Safari Dock badge, for a tab the reader is not looking at
  if (!document.title.startsWith("🔔")) document.title = "🔔 " + document.title;
  syncAlarmBadge();
}

/* ---- the form under the chart and the list in the rail ---- */
function drawAlarmForm() {
  const box = document.getElementById("alarmBox");
  if (!box) return;
  const d = state.data;
  const price = alarmPrice(d) ?? (d && d.points && d.points.length ? d.points[d.points.length - 1].c : null);
  box.hidden = !d || !Number.isFinite(price);
  if (box.hidden) return;
  const input = document.getElementById("alarmPrice");
  if (input.dataset.symbol !== d.symbol) {      // a new asset: start from its price
    input.value = price.toFixed(digitsFor(d));
    input.dataset.symbol = d.symbol;
  }
  const own = alarms.filter((a) => !a.fired && alarmSym(a.symbol) === alarmSym(d.symbol)).length;
  document.getElementById("alarmNote").textContent =
    `Now ${formatPrice(price, d)}.` + (own ? ` ${own} alarm${own > 1 ? "s" : ""} armed on ${d.symbol}.` : "");
}

function drawAlarms() {
  const list = document.getElementById("alarmList");
  if (!list) return;
  const section = document.getElementById("alarmSection");
  section.hidden = !alarms.length;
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
        alarmEditNote(result.reason === "now"
          ? "That is the price now. Pick a level above or below it."
          : "Type a price to arm the alarm at.");
      };
      arm.addEventListener("click", apply);
      input.addEventListener("keydown", (ev) => {
        if (ev.key === "Enter") { ev.preventDefault(); apply(); }
      });
      edit.append(input, arm);
    } else {
      const side = a.onClose ? (a.side === "below" ? "close ≤ " : "close ≥ ")
        : Number.isFinite(a.last) ? (a.target >= a.last ? "▲ " : "▼ ") : "";
      const gate = a.needLabel ? ` · only while ${a.needLabel}` : "";
      what.textContent = `${side}${alarmFmt(a.target, a)}` +
        (Number.isFinite(a.last) ? ` · now ${alarmFmt(a.last, a)}` : " · waiting for a live price") +
        gate;
    }
    const del = document.createElement("button");
    del.type = "button"; del.className = "watch-io-btn";
    del.textContent = a.fired ? "Clear" : "Remove";
    del.setAttribute("aria-label", `${del.textContent} alarm on ${a.symbol} at ${alarmFmt(a.target, a)}`);
    del.addEventListener("click", () => { removeAlarm(a.id); drawAlarmForm(); });
    li.append(open, what);
    if (edit) li.append(edit);
    li.append(del);
    list.append(li);
  }
  drawAlarmForm();
  syncAlarmBadge();
}

function bindAlarmForm() {
  const form = document.getElementById("alarmBox");
  if (!form) return;
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const d = state.data;
    const input = document.getElementById("alarmPrice");
    const target = Number(String(input.value).replace(/,/g, ""));
    const note = document.getElementById("alarmNote");
    if (!d || !Number.isFinite(target) || target <= 0 && d.unit !== "%") {
      note.textContent = "Type a price to set the alarm at.";
      return;
    }
    const now = alarmPrice(d);
    const closeSel = document.getElementById("alarmOnClose");
    const onClose = !!(closeSel && closeSel.value === "close");
    if (!onClose && now !== null && now === target) {
      note.textContent = "That is the price now. Pick a level above or below it.";
      return;
    }
    // Asked inside the click, the only moment a browser lets a page ask.
    try {
      if (typeof Notification !== "undefined" && Notification.permission === "default") Notification.requestPermission();
    } catch {}
    try { if (!alarmAudio) alarmAudio = new (window.AudioContext || window.webkitAudioContext)(); } catch {}
    const needSel = document.getElementById("alarmNeedLabel");
    const needLabel = needSel ? needSel.value : "";
    const a = addAlarm(d, target, needLabel, onClose);
    drawAlarms();
    const denied = typeof Notification === "undefined" || Notification.permission === "denied";
    const shown = a ? a.target : target;
    if (a && a.target !== target && typeof pseRoundToTick === "function") {
      input.value = String(a.target);
    }
    note.textContent = `Alarm set at ${formatPrice(shown, d)}` +
      (a && a.target !== target ? " (snapped to a valid PSE tick)" : "") +
      (needLabel ? ` (only while currently labelled ${needLabel})` : "") +
      (a && a.onClose ? `. It goes off only when a day closes ${a.side === "below" ? "at or below" : "at or above"} it` : "") + "." +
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
