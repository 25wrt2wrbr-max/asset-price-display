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
