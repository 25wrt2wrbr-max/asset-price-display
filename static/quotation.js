"use strict";

/* Yesterday's PSE quotation report. Foreign buy minus foreign sell, for the
   whole board and for a watched name. It does not change a trend label. */
let quotation = null;

function pesoWords(value) {
  if (!Number.isFinite(value)) return "";
  const sign = value < 0 ? "−" : "+";
  const abs = Math.abs(value);
  const body = abs >= 1e9 ? (abs / 1e9).toFixed(2) + " billion"
    : abs >= 1e6 ? (abs / 1e6).toFixed(1) + " million"
    : abs >= 1e3 ? Math.round(abs / 1e3) + " thousand"
    : Math.round(abs).toString();
  return sign + "₱" + body;
}

function quotationTicker(symbol) {
  const text = String(symbol || "").trim().toUpperCase();
  if (text.startsWith("PSE:") || text.startsWith("EDGE:")) return text.split(":")[1];
  if (text.endsWith(".PS")) return text.slice(0, -3);
  return "";
}

function quotationSummary(q) {
  if (!q || !q.ok || !Number.isFinite(q.foreignNet)) return "";
  let text = (q.date || "the last session") + ": market foreign net " + pesoWords(q.foreignNet) + ".";
  if (Number.isFinite(q.advances) && Number.isFinite(q.declines) && Number.isFinite(q.unchanged)) {
    text += " " + q.advances + " up, " + q.declines + " down, " + q.unchanged + " unchanged.";
  }
  if (q.cached) text += " Saved copy.";
  return text;
}

function quotationNote(symbol) {
  const ticker = quotationTicker(symbol);
  if (!ticker || !quotation) return null;
  const names = quotation.names || {};
  const blocks = (quotation.blocks || []).filter((b) => b.symbol === ticker);
  const parts = [];
  if (Number.isFinite(names[ticker])) parts.push("foreign " + pesoWords(names[ticker]));
  if (blocks.length) {
    const shares = blocks.reduce((n, b) => n + (Number(b.volume) || 0), 0);
    parts.push("block " + Math.round(shares).toLocaleString("en-PH") + " shares");
  }
  if (!parts.length) return null;
  const prices = blocks.map((b) => b.price).filter((p) => Number.isFinite(p));
  return {
    text: parts.join(" · "),
    title: "From the PSE daily quotation report for " + (quotation.date || "the last session")
      + (prices.length ? ". Block price " + prices.join(", ") : "")
      + ". Not a trend label.",
  };
}

function drawQuotationLine() {
  const line = document.getElementById("quotationLine");
  if (!line) return;
  const text = quotationSummary(quotation);
  line.hidden = !text;
  line.textContent = text;
}

function loadQuotation() {
  if (typeof requestJSON !== "function") return;
  requestJSON("/api/quotation").then((body) => {
    quotation = body;
    drawQuotationLine();
    if (typeof drawWatchList === "function") drawWatchList();
  }).catch(() => {});
}
