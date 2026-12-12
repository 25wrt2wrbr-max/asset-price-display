"use strict";
const ROLL_SYMBOLS = ["ZT=F", "Z3N=F", "ZF=F", "ZN=F", "TN=F", "ZB=F", "UB=F"];
const ROLL_NOTE = "Contract switch confirmed by the daily prices and volume of the two contracts.";
const rollReads = new Map();

function rollBars(symbol, points) {
  const hits = rollReads.get(symbol)?.marks || [];
  if (!hits.length) return [];
  const days = new Set(hits.map((m) => m.day));
  return points.flatMap((p, i) => days.has(sessionDay(p.t, "America/Chicago")) ? [i] : []);
}

async function loadRollMarks(symbol) {
  if (!ROLL_SYMBOLS.includes(symbol)) return;
  const old = rollReads.get(symbol);
  if (old && Date.now() < old.next) return;
  const entry = {marks: old?.marks || [], next: Infinity};
  rollReads.set(symbol, entry);
  try {
    const data = await requestJSON("/api/futures-rolls?symbol=" + encodeURIComponent(symbol));
    entry.marks = data.marks || [];
    entry.next = Date.now() + 3600000;
    if (state.data?.symbol === symbol) drawChart({keep: true});
  } catch {
    entry.next = Date.now() + 60000;
  }
}

function drawRollMarks(svg, bars, coords) {
  for (const i of bars) {
    const x = coords[i].x;
    const g = svgEl("g", { class: "roll-mark" });
    g.append(svgEl("line", { x1: x, x2: x, y1: M.top, y2: M.top + IH }));
    const letter = svgEl("text", { x, y: M.top - 2, "text-anchor": "middle" });
    letter.textContent = "R";
    const title = svgEl("title");
    title.textContent = ROLL_NOTE;
    g.append(title, letter);
    svg.append(g);
  }
}

if (typeof module !== "undefined") module.exports = {rollBars, rollReads};
