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
    m.color = m.flip ? "mark-flip" : "mark-c" + (colorIdx++ % MARK_COLORS);
    m.off = m.level > hi ? "▲ " : m.level < lo ? "▼ " : "";
    m.y = m.off ? (m.level > hi ? M.top : M.top + IH) : yOf(m.level);
    // A line sharing its price with an alarm sits just under it, so both show.
    if (!m.off && !m.alarm && !m.flip && marks.some((o) => o.alarm && o.level === m.level)) m.y += 2.5;
  });
  // Solid lines first: a dashed alarm at the same price then shows both colours.
  for (const m of sorted.slice().sort((a, b) => a.alarm - b.alarm)) {
    if (m.off) continue;
    svg.append(svgEl("line", {
      class: (m.flip ? "flip-line " : m.alarm ? "alarm-line " : "price-line ") + m.color, x1: x0, x2: x1, y1: m.y, y2: m.y,
    }));
  }
  const ys = layoutTags([...sorted.map((m) => m.y), Number(endLabel.getAttribute("y"))],
    MARK_TAG_GAP, M.top, M.top + IH);
  endLabel.setAttribute("y", ys[sorted.length]);
  sorted.forEach((m, i) => {
    const y = ys[i];
    const g = svgEl("g", { class: "mark-tag " + m.color });
    if (!m.off) g.append(svgEl("path", { class: "mark-leader", d: `M${x1} ${m.y} L${tagX} ${y}` }));
    const box = svgEl("rect", { x: tagX, y: y - 7.5, height: 15, rx: 4 });
    const text = svgEl("text", { x: tagX + 4, y, "dominant-baseline": "central" });
    text.textContent = m.off + (m.alarm ? "🔔 " : "") + m.text;
    const title = svgEl("title");
    title.textContent = m.flip ? m.hover : (m.alarm ? "Price alarm " : "Price line ") + m.text;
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
  chip.hidden = !parts;
  if (!parts) { chip.textContent = ""; delete chip.dataset.hover; return; }
  chip.textContent = parts.text;
  chip.dataset.hover = parts.hover;
  chip.setAttribute("aria-label", parts.text + ". " + parts.hover);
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
