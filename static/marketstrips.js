"use strict";

const PESO_PAIRS = ["USD", "JPY", "EUR", "CNY", "SGD"].map((code) => ({
  symbol: code + "PHP=X", text: code + "/PHP",
  name: "Pesos per " + code + ". A rising pair means a weaker peso",
}));

const TREASURY_TENORS = [
  ["ZT", "2-year note"], ["Z3N", "3-year note"], ["ZF", "5-year note"],
  ["ZN", "10-year note"], ["TN", "Ultra 10-year note"],
  ["ZB", "30-year bond"], ["UB", "Ultra bond"],
].map(([text, tenor]) => ({symbol: text + "=F", text, name: "US Treasury " + tenor + " futures"}));

function stripQuote(data) {
  if (!data || data.cached || data.staleDays != null || data.stale > 0) return null;
  const price = data.points?.at(-1)?.c;
  const label = data.trend?.label;
  if (!Number.isFinite(price) || !["bullish", "neutral", "bearish"].includes(label)) return null;
  return { label, price };
}

async function loadMarketStrip(id, heading, items) {
  const box = document.getElementById(id);
  if (!box || box.dataset.reading) return;
  box.dataset.reading = "1";
  try {
    if (!box.children.length) {
      box.append(glanceSpan("glance-label", heading));
      for (const item of items) {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "triage-chip";
        button.textContent = item.text + " …";
        button.addEventListener("click", () => loadChart(item.symbol));
        box.append(button);
      }
    }
    box.hidden = false;
    // Two at a time so the selected chart can load while the desk fills.
    for (let offset = 0; offset < items.length; offset += 2) {
      await Promise.all(items.slice(offset, offset + 2).map(async (item, i) => {
        const button = box.children[offset + i + 1];
        const data = await getChart(item.symbol).catch(() => null);
        const quote = stripQuote(data);
        const mark = quote ? TREND_GLYPH[quote.label] : "—";
        button.className = "triage-chip " + (quote?.label || "");
        button.textContent = item.text + " " + mark;
        const detail = quote ? badgePhrase(data.trend) + " · " + formatPrice(quote.price, data)
          : "Current label unavailable";
        button.title = item.name + ". " + detail + ". Open chart.";
        button.setAttribute("aria-label", button.title);
      }));
    }
  } finally {
    delete box.dataset.reading;
  }
}

async function loadMarketStrips() {
  await loadMarketStrip("pesoPairs", "Peso pairs", PESO_PAIRS);
  await loadMarketStrip("treasuryTenors", "US Treasury futures", TREASURY_TENORS);
}

if (typeof module !== "undefined") module.exports = { PESO_PAIRS, stripQuote, loadMarketStrips };
