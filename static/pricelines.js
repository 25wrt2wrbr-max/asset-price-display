"use strict";

/* ---- price lines ----
   A price line is a plain level drawn across one asset's chart. It never
   fires, beeps or notifies: it is only a line to look at. Lines are kept per
   asset and saved in this browser. */

const PRICE_LINE_KEY = "apd-price-lines";
let priceLines = [];

const lineSym = (s) => String(s || "").trim().toUpperCase();

function loadPriceLines() {
  try {
    const raw = JSON.parse(localStorage.getItem(PRICE_LINE_KEY) || "[]");
    priceLines = Array.isArray(raw)
      ? raw.filter((l) => l && typeof l.symbol === "string" && Number.isFinite(l.price))
      : [];
  } catch { priceLines = []; }
}

function savePriceLines() {
  try { localStorage.setItem(PRICE_LINE_KEY, JSON.stringify(priceLines)); } catch {}
}

/* The lines on one asset, lowest price first. */
function priceLinesFor(symbol) {
  const key = lineSym(symbol);
  return priceLines.filter((l) => lineSym(l.symbol) === key).sort((a, b) => a.price - b.price);
}

function holdingCostMark(data, shown, holdings) {
  if (!data.currency || data.yieldSeries || data.unit === "%") return null;
  const holding = holdings.find((h) => lineSym(h.symbol) === lineSym(data.symbol));
  if (!holding || !(holding.shares > 0) || !(holding.avgCost > 0) ||
      !Number.isFinite(Number(holding.avgCost))) return null;
  // A holding saved without a currency was typed for a symbol other than the
  // chart open at the time; it is then read in its own chart's currency.
  const currency = lineSym(holding.currency || data.currency);
  let level = Number(holding.avgCost);
  if (currency !== lineSym(shown.currency)) {
    if (!shown.peso || currency !== lineSym(data.currency)) return null;
    level *= shown.peso.rate;
  }
  if (!Number.isFinite(level)) return null;
  return { cost: true, alarm: false, level, text: "Cost " + formatPrice(level, shown) };
}

/* Adds a line; the same price twice on one asset is kept once. Returns the
   line, or null when the price is not a number. */
function addPriceLine(symbol, price) {
  const p = Number(price);
  if (!symbol || !Number.isFinite(p)) return null;
  const same = priceLines.find((l) => lineSym(l.symbol) === lineSym(symbol) && l.price === p);
  if (same) return same;
  const line = { id: "pl-" + Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 6),
    symbol: String(symbol), price: p };
  priceLines.push(line);
  savePriceLines();
  return line;
}

function removePriceLine(id) {
  const before = priceLines.length;
  priceLines = priceLines.filter((l) => l.id !== id);
  if (priceLines.length !== before) savePriceLines();
  return priceLines.length !== before;
}

/* ---- how lines and alarms are drawn ----
   Each level gets its own colour and its own tag in the right margin, so no
   two read as one. */
const MARK_COLORS = 7;      // .mark-c0 … .mark-c6 in app.css
const MARK_TAG_GAP = 17;    // tag height 15 plus 2 clear

/* Widen the price range to take in the levels, so each is a real line. A level
   more than one window-range past either end (a typo, a far target) is left
   out and only tagged at the edge; it would flatten the price otherwise. */
function markRange(lo, hi, levels) {
  const reach = hi - lo;
  const near = levels.filter((v) => v >= lo - reach && v <= hi + reach);
  return [Math.min(lo, ...near), Math.max(hi, ...near)];
}

/* Where each tag sits: as near its wanted y as it can without touching a
   neighbour. Returns one y per input, in the input's order. */
function layoutTags(wanted, gap, top, bottom) {
  const order = wanted.map((_, i) => i).sort((a, b) => wanted[a] - wanted[b]);
  const room = order.length > 1 ? Math.min(gap, (bottom - top) / (order.length - 1)) : gap;
  const out = [];
  let floor = top;
  for (const i of order) {
    out[i] = Math.max(wanted[i], floor);
    floor = out[i] + room;
  }
  let ceil = bottom;
  for (const i of order.slice().reverse()) {
    out[i] = Math.min(out[i], ceil);
    ceil = out[i] - room;
  }
  return out;
}

/* Draws every mark ({alarm, level, text}) and the newest-price label, whose
   tag takes part in the spacing. `svg` must already be on the page, so tag
   widths can be measured. */
function drawMarks(svg, marks, { lo, hi, yOf, endLabel }) {
  if (!marks.length) return;
  const x0 = M.left, x1 = M.left + IW, tagX = x1 + 8;
  const sorted = marks.slice().sort((a, b) => b.level - a.level || a.alarm - b.alarm);
  let colorIdx = 0;
  sorted.forEach((m) => {
    m.color = m.cost ? "mark-cost" : m.pullback ? "mark-pullback" : m.flip ? "mark-flip" : "mark-c" + (colorIdx++ % MARK_COLORS);
    m.off = m.level > hi ? "▲ " : m.level < lo ? "▼ " : "";
    m.y = m.off ? (m.level > hi ? M.top : M.top + IH) : yOf(m.level);
    // A line sharing its price with an alarm sits just under it, so both show.
    if (!m.off && !m.alarm && !m.flip && marks.some((o) => o.alarm && o.level === m.level)) m.y += 2.5;
    if (!m.off && m.cost && marks.some((o) => !o.cost && !o.alarm && o.level === m.level)) m.y -= 3;
    // A flip line under an alarm at (nearly) the same height steps aside the same way.
    if (!m.off && m.flip && marks.some((o) => o.alarm && Math.abs(yOf(o.level) - m.y) < 2)) m.y += 2.5;
  });
  // Solid lines first: a dashed alarm at the same price then shows both colours.
  for (const m of sorted.slice().sort((a, b) => a.alarm - b.alarm)) {
    if (m.off || m.noLine) continue;
    svg.append(svgEl("line", {
      class: (m.flip ? "flip-line " : m.alarm ? "alarm-line " : "price-line ") + m.color, x1: x0, x2: x1, y1: m.y, y2: m.y,
    }));
  }
  const ys = layoutTags([...sorted.map((m) => m.y), Number(endLabel.getAttribute("y"))],
    MARK_TAG_GAP, M.top, M.top + IH);
  endLabel.setAttribute("y", ys[sorted.length]);
  sorted.forEach((m, i) => {
    const y = ys[i];
    const g = svgEl("g", { class: "mark-tag " + m.color + (m.alarm ? " alarm-tag" : "") });
    if (!m.off) g.append(svgEl("path", { class: "mark-leader", d: `M${x1} ${m.y} L${tagX} ${y}` }));
    const box = svgEl("rect", { x: tagX, y: y - 7.5, height: 15, rx: 4 });
    const text = svgEl("text", { x: tagX + 4, y, "dominant-baseline": "central" });
    text.textContent = m.off + (m.alarm ? "🔔 " : "") + m.text;
    const title = svgEl("title");
    title.textContent = m.cost ? "Average buy price · " + m.text.slice(5) : m.flip || m.pullback ? m.hover : (m.alarm ? "Price alarm " : "Price line ") + m.text;
    g.append(title, box, text);
    svg.append(g);
    // Some engines report 0 for an unmeasured label; estimate then.
    const measured = text.getComputedTextLength ? text.getComputedTextLength() : 0;
    const w = (measured || text.textContent.length * 6.6) + 8;
    const x = Math.min(tagX, PLOT_W - w);      // a long price grows leftwards
    box.setAttribute("x", x);
    box.setAttribute("width", w);
    text.setAttribute("x", x + 4);
  });
}

/* ---- flip prices ----
   The server's `flip` field (flip.py): the level where the newest price
   would change the badge. Drawn dotted and grey, with its own tag, so it never
   reads as a price line or an alarm. */
const FLIP_WORD = { bullish: "Bullish", bearish: "Bearish", neutral: "Neutral" };

function flipMarks(data, fmt) {
  const f = data && data.flip;
  const now = data && data.trend && data.trend.label;
  if (!f || !now) return [];
  const out = [];
  for (const side of ["down", "up"]) {
    const e = f[side];
    if (!e || !Number.isFinite(e.price) || !FLIP_WORD[e.to]) continue;
    const price = fmt(e.price);
    const what = data.yieldSeries ? "yield" : "price";
    out.push({
      flip: true, alarm: false, price: e.price,
      text: (side === "down" ? "↓ " : "↑ ") + FLIP_WORD[e.to] + " " + price,
      hover: "Flip " + what + ": if the newest " + what + " is " + (side === "down" ? "at or below " : "at or above ") +
        price + ", the label turns " + FLIP_WORD[e.to] + " (now " + (FLIP_WORD[now] || now) +
        "). Same check as the badge, on the bars drawn. Not a forecast.",
    });
  }
  return out;
}

/* The same levels as words beside the badge, so they show even when the
   level sits off the plotted range. Gold, like the line. */
function flipChipParts(data, fmt) {
  const f = data && data.flip;
  const now = data && data.trend && data.trend.label;
  const pts = data && data.points;
  const last = pts && pts.length ? pts[pts.length - 1].c : null;
  if (!f || !FLIP_WORD[now] || !(last > 0)) return null;
  const parts = [];
  for (const side of ["down", "up"]) {
    const e = f[side];
    if (!e || !Number.isFinite(e.price) || !FLIP_WORD[e.to]) continue;
    const pct = (e.price / last - 1) * 100;
    parts.push((side === "down" ? "↓ " : "↑ ") + FLIP_WORD[e.to] + " at " + fmt(e.price) +
      " (" + (pct >= 0 ? "+" : "−") + Math.abs(pct).toFixed(1) + "%)");
  }
  const what = data.yieldSeries ? "yield" : "price";
  const text = parts.length ? "Flip: " + parts.join(" · ") : "Flip: none within half to double the " + what;
  const hover = parts.length
    ? flipMarks(data, fmt).map((m) => m.hover).join(" ")
    : "No " + what + " between half and double today's would change the " + FLIP_WORD[now] +
      " label, with every older bar kept as drawn. Not a forecast.";
  return { text, hover };
}

function drawFlipChip() {
  const chip = document.getElementById("flipChip");
  if (!chip) return;
  const d = typeof state !== "undefined" ? state.data : null;
  const parts = d ? flipChipParts(d, (p) => formatPrice(p, d)) : null;
  drawFlipBells();
  chip.hidden = !parts;
  if (!parts) { chip.textContent = ""; delete chip.dataset.hover; return; }
  chip.textContent = parts.text;
  chip.dataset.hover = parts.hover;
  chip.setAttribute("aria-label", parts.text + ". " + parts.hover);
}

/* ---- alarm at the flip price ----
   One bell per flip level. A click arms a close-only alarm there: the flip is
   about the newest close, so a passing intraday touch should not ring. The
   flip level is worked out again each day; the alarm stays where it was set. */
function flipBellSpecs(data, fmt, armed) {
  const f = data && data.flip;
  const now = data && data.trend && data.trend.label;
  if (!f || !FLIP_WORD[now] || !data.symbol) return [];
  const out = [];
  for (const side of ["down", "up"]) {
    const e = f[side];
    if (!e || !Number.isFinite(e.price) || !FLIP_WORD[e.to]) continue;
    // Snap away from the label: a down flip rounds down and an up flip rounds
    // up, so the tick sits at or past the flip and a close there turns the label.
    const target = typeof snapAlarmTarget === "function" ? snapAlarmTarget(data, e.price, side) : e.price;
    const already = (armed || []).some((a) => a.symbol === data.symbol && !a.fired &&
      Number.isFinite(a.target) && Math.abs(a.target - target) < 1e-9);
    const price = fmt(target);
    out.push({
      side, target, already,
      text: "🔔 " + (side === "down" ? "↓" : "↑"),
      title: already
        ? "An alarm is already set at " + price + ". Remove it in the alarm list below the chart."
        : "Ring when a day closes " + (side === "down" ? "at or below " : "at or above ") + price +
          ", where the label would turn " + FLIP_WORD[e.to] + ". The flip level moves each day; " +
          "this alarm stays at " + price + ". Not a forecast.",
    });
  }
  return out;
}

function drawFlipBells() {
  const box = document.getElementById("flipBells");
  if (!box) return;
  const d = typeof state !== "undefined" ? state.data : null;
  const armed = typeof alarms !== "undefined" ? alarms : [];
  const specs = d ? flipBellSpecs(d, (p) => formatPrice(p, d), armed) : [];
  box.textContent = "";
  box.hidden = !specs.length;
  for (const s of specs) {
    const b = document.createElement("button");
    b.type = "button";
    b.className = "flip-bell" + (s.already ? " is-set" : "");
    b.textContent = s.text;
    b.title = s.title;
    b.setAttribute("aria-label", s.title);
    b.setAttribute("aria-pressed", s.already ? "true" : "false");
    b.addEventListener("click", () => setFlipAlarm(s.side));
    box.append(b);
  }
}

function setFlipAlarm(side) {
  const d = typeof state !== "undefined" ? state.data : null;
  const say = (t) => { if (typeof chartNotice === "function") chartNotice(t); };
  const spec = d ? flipBellSpecs(d, (p) => formatPrice(p, d), typeof alarms !== "undefined" ? alarms : [])
    .find((s) => s.side === side) : null;
  if (!spec || typeof addAlarm !== "function") { say("No flip price to set an alarm at."); return; }
  if (spec.already) { say(spec.title); return; }
  // Asked inside the click, the only moment a browser lets a page ask.
  try {
    if (typeof Notification !== "undefined" && Notification.permission === "default") Notification.requestPermission();
  } catch {}
  if (typeof unlockAlarmAudio === "function") unlockAlarmAudio();
  const a = addAlarm(d, spec.target, "", true);
  if (!a) { say("Could not set the alarm at this price."); return; }
  if (typeof drawAlarms === "function") drawAlarms();
  drawFlipBells();
  say("Alarm set at " + formatPrice(a.target, d) + ". It rings when a day closes " +
    (a.side === "below" ? "at or below" : "at or above") + " it. The flip price moves each day; this alarm does not.");
}

function redrawChartForLines() {
  if (typeof state !== "undefined" && state.data && typeof drawChart === "function") drawChart({ keep: true });
}

/* The form under the chart: a price box, an add button, and one chip per
   line on this asset with a remove button. */
function drawPriceLineForm() {
  const box = document.getElementById("priceLineBox");
  if (!box) return;
  const d = typeof state !== "undefined" ? state.data : null;
  const pts = d && d.points;
  const last = pts && pts.length ? pts[pts.length - 1].c : null;
  box.hidden = !d || !Number.isFinite(last);
  if (box.hidden) return;
  const input = document.getElementById("priceLineInput");
  if (input.dataset.symbol !== d.symbol) {
    input.value = last.toFixed(digitsFor(d));
    input.dataset.symbol = d.symbol;
  }
  const list = document.getElementById("priceLineList");
  list.textContent = "";
  for (const l of priceLinesFor(d.symbol)) {
    const chip = document.createElement("span");
    chip.className = "price-line-chip";
    chip.textContent = formatPrice(l.price, d);
    const del = document.createElement("button");
    del.type = "button";
    del.className = "price-line-del";
    del.textContent = "×";
    del.title = "Remove this line";
    del.setAttribute("aria-label", "Remove the line at " + formatPrice(l.price, d));
    del.addEventListener("click", () => {
      removePriceLine(l.id);
      drawPriceLineForm();
      redrawChartForLines();
      document.getElementById("priceLineNote").textContent = "Line removed.";
    });
    chip.append(del);
    list.append(chip);
  }
}

function bindPriceLineForm() {
  const form = document.getElementById("priceLineBox");
  if (!form) return;
  form.addEventListener("submit", (ev) => {
    ev.preventDefault();
    const d = state.data;
    const input = document.getElementById("priceLineInput");
    const note = document.getElementById("priceLineNote");
    const price = Number(String(input.value).replace(/,/g, ""));
    if (!d || !Number.isFinite(price) || (price <= 0 && d.unit !== "%")) {
      note.textContent = "Type a price to draw the line at.";
      return;
    }
    addPriceLine(d.symbol, price);
    drawPriceLineForm();
    redrawChartForLines();
    note.textContent = "Line drawn at " + formatPrice(price, d) + ". It is only a line, not an alarm.";
  });
}
