"use strict";

/* Component keys in the order they are weighted, with readable names. Every
   bar the chart draws is scored; a component that cannot be measured is
   missing and filtered out. */
const TREND_PARTS = [
  ["momentum", "momentum"],
  ["trend", "trend"],
  ["efficiency", "efficiency"],
  ["range", "range"],
];

/* The one-sentence plain reading, shown under the price (empty hides it). */
function showPlainNote(text) {
  const p = document.getElementById("plainNote");
  if (!p) return;
  p.textContent = text;
  p.hidden = !text;
}

/* The verdict on the price graph itself (2026-12-22). Same words and colours
   as the badge beside the buttons, so the call sits next to the line the
   reader is looking at. A tag; it never changes the label. */
function plotTrendPhrase(t) {
  const d = state.data || {};
  const extreme = windowExtreme((d.points || []).map((p) => p.c));
  const extremeWords = extremePhrase(extreme, Boolean(d.yieldSeries));
  const spike = volumeSpike(chartVolumes(d));
  return badgePhrase(t) + (extremeWords ? " · " + extremeWords : "")
    + (spike ? " · " + volumePhrase(spike) : "");
}

function drawPlotTrend() {
  const plot = el.plot;
  if (!plot) return;
  let chip = document.getElementById("plotTrend");
  const d = state.data || {};
  const t = d.trend;
  if (!t || !TREND_GLYPH[t.label] || d.cached || Number.isFinite(d.staleDays)) {
    if (chip) chip.remove();
    return;
  }
  if (!chip) {
    chip = document.createElement("span");
    chip.id = "plotTrend";
    const glyph = document.createElement("span");
    glyph.className = "trend-glyph";
    glyph.setAttribute("aria-hidden", "true");
    const word = document.createElement("span");
    word.className = "trend-label";
    chip.append(glyph, word);
  }
  chip.className = "trend plot-trend " + t.label + (d.delayMinutes ? " is-late" : "");
  chip.querySelector(".trend-glyph").textContent = TREND_GLYPH[t.label];
  const phrase = plotTrendPhrase(t);
  chip.querySelector(".trend-label").textContent = phrase;
  const note = el.trendNote ? el.trendNote.textContent : "";
  chip.title = note || phrase;
  chip.setAttribute("role", "img");
  const label = (typeof wikaOn === "function" && wikaOn() ? wika("Trend") : "Trend") +
    ": " + phrase;
  chip.setAttribute("aria-label", label);
  // Sit just above the graph, in normal flow: an overlay on the plot hid the
  // newest prices, which sit at the top right on most charts.
  if (plot.parentNode && chip.nextSibling !== plot) {
    plot.parentNode.insertBefore(chip, plot);
  }
}

function drawTrend() {
  const t = state.data && state.data.trend;
  const badge = el.trendBadge;
  const tradeNote = document.getElementById("pseFiveYearNote");
  if (tradeNote) {
    const trade = state.data && !state.data.cached && state.data.pseFiveYearTrade;
    tradeNote.hidden = !trade;
    tradeNote.textContent = "";
    if (trade?.status === "available") {
      const message = trade.entry === "buy" ? "Four finished sessions above the 200-session high, each cleared by 0.55 of a typical day's move: entry signal for the next session."
        : trade.exit === "sell" ? "100-session low: exit signal for the next session."
        : trade.tighten === "sell" ? "50-session low: exit only if this trade is already up 20%."
        : "No new entry or exit signal.";
      tradeNote.textContent = `5-year Philippine stock strategy · ${trade.asOf} · ${message}`;
    } else if (trade) {
      tradeNote.textContent = `5-year Philippine stock strategy: cannot run. ${trade.reason}.`;
    }
  }
  // A series whose source has stopped printing carries no verdict (the server
  // withholds it, see `staleDays`), and the note has to say why: a badge that
  // simply vanished would read as "nothing to report" on a line that ends
  // weeks ago, and an "Neutral · leaning bullish" over a frozen price is what
  // the reader objected to in the first place.
  const stopped = state.data && Number.isFinite(state.data.staleDays)
    ? `The source has not printed since ${state.data.staleBar || "the newest bar"} — ` +
      `the newest bar is ${state.data.staleDays === 1 ? "1 day" : state.data.staleDays + " days"} old. ` +
      `No three-month verdict and no profit odds are shown: a label read off a ` +
      `price that stopped moving is a label about that month, not about now. `
    : "";

  if (!t || !TREND_GLYPH[t.label]) {
    badge.hidden = true;
    // Cleared, not merely hidden -- the rule the odds line already follows. A
    // "Neutral · leaning bullish +0.26" left in the DOM behind a hidden badge is
    // one inspector away from being read as a claim about the chart on screen,
    // and for a stopped series it is a claim the chart explicitly refuses.
    badge.className = "trend";
    el.trendGlyph.textContent = "";
    el.trendLabel.textContent = "";
    el.trendScore.textContent = "";
    el.trendNote.textContent = stopped;
    el.trendNote.hidden = !stopped;
    showPlainNote("");
    document.getElementById("outlookNote").hidden = true;
    drawPlotTrend();
    return;
  }

  badge.className = "trend " + t.label;
  el.trendGlyph.textContent = TREND_GLYPH[t.label];
  // A neutral window in a side's hold band says which way it leans; the
  // label itself stays Neutral (trend.py's `lean`, never a second verdict).
  // A label whose last two weeks ran against it says so (trend.py's
  // `pullback`). The label is unchanged; the tag only names the newest bars.
  const extreme = windowExtreme((state.data.points || []).map((p) => p.c));
  const extremeWords = extremePhrase(extreme, Boolean(state.data.yieldSeries));
  const spike = volumeSpike(chartVolumes(state.data));
  el.trendLabel.textContent = badgePhrase(t) + (extremeWords ? " · " + extremeWords : "")
    + (spike ? " · " + volumePhrase(spike) : "");
  const pullWord = t.pullback && t.label !== "neutral";
  // The raw score means little to a newcomer: say it in a word, keep the
  // number on hover. (Labels need 0.25; past 0.4 is a clear-cut run.)
  const scoreText = (t.score >= 0 ? "+" : "−") + Math.abs(t.score).toFixed(3);
  const mag = Math.abs(t.score);
  // The word follows the label, never contradicts it: a neutral badge with a
  // big score failed the evidence check, and a held label is in its hold band.
  el.trendScore.textContent = t.label === "neutral" ? "no clear trend"
    : t.held ? "strength: holding"
    : "strength: " + (mag >= 0.4 ? "strong" : "medium");
  const turn = t.reversal;
  const flipDown = state.data.flip && state.data.flip.down;
  if (turn && t.label === "bullish") {
    el.trendScore.textContent = "neutral below "
      + formatPrice(flipDown ? flipDown.price : turn.sellPoint, state.data);
  }
  el.trendScore.title = turn
    ? "The point rises when the price makes a new high. It never drops while the label is bullish."
    : "Signal number " + scoreText + " (a clear label needs about ±0.25)";
  badge.hidden = false;

  // Technical signal breakdown stays on the note's title attribute; the
  // visible text stays in plain words (the open "Why this label" fold-out).
  const parts = TREND_PARTS
    .filter(([key]) => t.components && Number.isFinite(t.components[key]))
    .map(([key, name]) => `${name} ${t.components[key] >= 0 ? "+" : "−"}${Math.abs(t.components[key]).toFixed(2)}`);
  const fit = t.components && Number.isFinite(t.components.r2)
    ? ` · fit R² ${t.components.r2.toFixed(2)}` : "";
  const sig = Number.isFinite(t.significance)
    ? (Math.abs(t.significance) >= 99 ? "every bar moved the same way"
       : `drift t ${t.significance >= 0 ? "+" : "−"}${Math.abs(t.significance).toFixed(2)}`)
    : "";
  const techDetail = parts.length
    ? `Signals: ${parts.join(", ")}${fit}${sig ? " · " + sig : ""}. Score strength is not a probability.`
    : "";
  const evidence = turn ? turnSentence(t, state.data.flip, (p) => formatPrice(p, state.data), state.data.levels) + " "
    : t.label === "neutral"
    ? neutralExplanation(t) + " "
    : t.held
      ? `This ${TREND_WORD[t.label].toLowerCase()} trend has weakened but is holding: it stays until the move softens further. `
      : "";
  const pullNote = pullWord ? pullNoteSentence(t.label) + " " : "";
  const liveNote = state.data.lastBarBasis && state.data.lastBarBasis !== "close"
    && state.data.lastBarBasis !== "overnight"
    ? "The verdict includes the newest price and updates as it moves. " : "";
  const raw = state.data.yieldTrend;
  const yieldNote = state.data.yieldSeries
    ? "This line plots the yield in percent" +
      (raw && TREND_WORD[raw.label]
        ? `; the yield itself reads as ${TREND_WORD[raw.label].toLowerCase()}` : "") +
      ". " + bondBadgeClause() + " "
    : "";
  const fundFacts = state.data.facts || null;
  const factBits = [];
  if (fundFacts && Number.isFinite(fundFacts.fee)) factBits.push("yearly fee " + fundFacts.fee + "%");
  if (fundFacts && Number.isFinite(fundFacts.minAdd)) factBits.push("add from " + fundFacts.minAdd);
  if (fundFacts && Number.isFinite(fundFacts.redeemDays)) {
    factBits.push("pays in " + fundFacts.redeemDays + " dealing day" + (fundFacts.redeemDays === 1 ? "" : "s"));
  }
  const lagBit = Number.isFinite(state.data.navLagDays) && state.data.navLagDays >= 1
    ? " The last NAV is " + state.data.navDate + ", "
      + state.data.navLagDays + " banking day" + (state.data.navLagDays === 1 ? "" : "s") + " behind. "
    : (state.data.navDate ? " Last NAV " + state.data.navDate + ". " : "");
  const fundNote = state.data.fundSeries
    ? "This line plots the fund's daily unit value, set once a business day; "
      + "there is no volume and no price during the day. "
      + lagBit
      + (factBits.length ? factBits.join(", ") + ". " : "")
    : "";
  const plain = plainReading(t) || "";
  el.trendNote.textContent = yieldNote + fundNote +
    `Past-${state.data.yieldSeries ? "yield" : "price"} trend over all ${t.bars} trading days drawn; not a prediction or guarantee for the next three months. ` +
    evidence + pullNote +
    (extreme ? extremeSentence(extreme, Boolean(state.data.yieldSeries), t.bars) + " " : "") +
    (spike ? volumeSentence(spike) + " " : "") +
    liveNote +
    (plain ? plain + " " : (techDetail || ""));
  if (techDetail) el.trendNote.title = techDetail;
  else el.trendNote.removeAttribute("title");
  el.trendNote.hidden = !el.trendNote.textContent;
  // The plain-words reading also sits under the price, so the reader need not
  // open "Why this label" to learn what the badge means.
  showPlainNote(plain);
  const outlook = document.getElementById("outlookNote");
  const c = state.data.longTermContext;
  outlook.hidden = !c;
  if (c) {
    if (c.status !== "available") {
      outlook.textContent = `Longer-term context unavailable: ${c.reason}. No three-month forecast.`;
    } else {
      const comparisons = c.comparisons.map(x =>
        `${x.months}-month ${x.returnPct >= 0 ? "+" : "−"}${Math.abs(x.returnPct).toFixed(2)}%`).join(" · ");
      outlook.textContent = `Completed prices as of ${c.asOf}: ${comparisons}. ` +
        (c.confirmed ? "Both comparisons are positive. " : "Longer-term confirmation is mixed or absent. ") +
        "In a PSE historical holdout, bullish signals with both comparisons positive finished higher after three months in 47.9% of cases; 6.3% remained bullish throughout. Overlapping cases, surviving listings only; costs excluded. Not a forecast or guarantee.";
    }
  }
  if (typeof drawChanceOnChart === "function") drawChanceOnChart();
  drawPlotTrend();
}

/* ---- SVG scaffolding ---- */
function svgEl(name, attrs = {}) {
  const node = document.createElementNS(NS, name);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

/* Round tick values to clean numbers. */
function niceTicks(min, max, count) {
  const span = max - min;
  if (!(span > 0)) return [min];
  const raw = span / count;
  const mag = Math.pow(10, Math.floor(Math.log10(raw)));
  const norm = raw / mag;
  const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 2.5 ? 2.5 : norm <= 5 ? 5 : 10) * mag;
  const out = [];
  for (let v = Math.ceil(min / step) * step; v <= max + step * 1e-6; v += step) out.push(v);
  return out;
}

/* A live quote only moves the newest close. Rebuilding the plot throws away
   the grid, the volume bars, the hover listeners and the measure line every
   half minute. This updates the line, the wash and the end mark in place
   when the price still fits the scale already on screen. Opt-in: dividend
   marks and alarm lines call drawChart({keep:true}) and must still rebuild. */
function tryPatchLiveChart() {
  const measuring = document.getElementById("chartMeasure");
  if (measuring && !measuring.hidden) return false;
  const svg = el.plot && el.plot.querySelector("svg");
  const stamp = svg && svg._apdLive;
  if (!stamp || !stamp.coords || stamp.n < 1) return false;
  const d = shownData();
  const pts = d && d.points;
  if (!pts || pts.length !== stamp.n) return false;
  if (String(d.symbol || "") !== stamp.symbol) return false;
  if (String(d.currency || "") !== stamp.currency) return false;
  const first = pts[0];
  const last = pts[pts.length - 1];
  if (!first || !last || !Number.isFinite(last.c)) return false;
  if (first.t !== stamp.firstT || last.t !== stamp.lastT) return false;
  if (last.c < stamp.lo || last.c > stamp.hi) return false;
  if (state.activeIndex != null || stamp.marked) return false;       // the tags are spaced around the end label
  const latestRatio = unusualMoves(pts.map((point) => point.c)).get(stamp.n - 1);
  if (latestRatio !== stamp.latestRatio) return false;
  if (stamp.extremes !== JSON.stringify(closeExtremes(pts.map((point) => point.c))) ||
      stamp.endExtreme) return false;
  // Flip tags share the right margin: redraw in full when the new end label
  // would land on one, so the two never overlap.
  if ((stamp.flipYs || []).some((fy) => !Number.isFinite(fy) || Math.abs(fy - stamp.yOf(last.c)) < MARK_TAG_GAP)) return false;
  const line = svg.querySelector(".series-line");
  const area = svg.querySelector(".series-area");
  if (!line || !area) return false;
  const y = stamp.yOf(last.c);
  const end = stamp.coords[stamp.n - 1];
  end.y = y;
  end.point = last;
  const linePath = stamp.coords.map((p, i) =>
    `${i ? "L" : "M"}${p.x.toFixed(2)} ${p.y.toFixed(2)}`).join(" ");
  line.setAttribute("d", linePath);
  const x0 = stamp.coords[0].x.toFixed(2);
  const x1 = end.x.toFixed(2);
  const base = stamp.baseY.toFixed(2);
  area.setAttribute("d", `${linePath} L ${x1} ${base} L ${x0} ${base} Z`);
  const dot = svg.querySelector(".end-dot");
  if (dot) dot.setAttribute("cy", y.toFixed(2));
  const ring = svg.querySelector(".onset-dot");
  if (ring && Math.abs(Number(ring.getAttribute("cx")) - end.x) < 0.2) {
    ring.setAttribute("cy", y.toFixed(2));
  }
  const endLabel = svg.querySelector(".end-label");
  if (endLabel) {
    endLabel.setAttribute("y", y.toFixed(2));
    endLabel.textContent = formatPrice(last.c, d);
  }
  return true;
}

function barMoves(points, i, yieldSeries, filipino) {
  const parts = [];
  const add = (name, from, to) => {
    const move = measureMove(from, to, 1);
    if (!move) return;
    const value = yieldSeries ? move.change : move.pct;
    if (!Number.isFinite(value)) return;
    parts.push(name + " " + (value < 0 ? "−" : "+") +
      Math.abs(value).toFixed(yieldSeries ? 3 : 2) + (yieldSeries ? " pt" : "%"));
  };
  if (i > 0) add(filipino ? "Araw" : "Day", points[i - 1].c, points[i].c);
  if (i < points.length - 1) add(filipino ? "Mula noon" : "Since then", points[i].c, points.at(-1).c);
  return parts.join(" · ");
}

function unusualMoves(closes) {
  const moves = new Map();
  const swings = [];
  for (let i = 1; i < closes.length; i++) {
    const pct = measureMove(closes[i - 1], closes[i], 1)?.pct;
    if (!Number.isFinite(pct)) continue;
    const size = Math.abs(pct);
    if (swings.length >= 10) {
      const sorted = swings.slice(-20).sort((a, b) => a - b);
      const mid = Math.floor(sorted.length / 2);
      const median = (sorted[mid] + sorted[sorted.length - mid - 1]) / 2;
      if (median > 0 && size >= 3 * median) moves.set(i, size / median);
    }
    swings.push(size);
  }
  return moves;
}

function turnWords(d) {
  const e = d.onset?.evidence;
  if (!e || ![e.score, e.drift, e.entryScore, e.entryDrift].every(Number.isFinite)) return "Trend started on this bar";
  const prefix = d.yieldSeries ? "Yield trend" : "Trend";
  return prefix + (e.held ? " held" : " started") + " · score " + e.score.toFixed(3) +
    " vs " + e.entryScore + " · drift t " + e.drift.toFixed(2) + " vs " + e.entryDrift + " for entry";
}

function closeExtremes(closes) {
  if (closes.length < 2 || !closes.every(Number.isFinite)) return [];
  const high = Math.max(...closes);
  const low = Math.min(...closes);
  if (high === low) return [];
  return [{ i: closes.lastIndexOf(high), kind: "High", offset: -1 },
          { i: closes.lastIndexOf(low), kind: "Low", offset: 1 }];
}

function pullbackGuide(data) {
  const points = data.points || [];
  if (!data.trend?.pullback || data.trend.label === "neutral" || points.length < 20) return null;
  const mean = points.slice(-20).reduce((sum, p) => sum + p.c, 0) / 20;
  return { mean, start: points.length - 20, reference: points.length - 11 };
}

function swipeTarget(symbols, current, dx, dy, elapsed) {
  if (!symbols.length || elapsed > 500 || Math.abs(dx) < 60 || Math.abs(dx) < 2 * Math.abs(dy)) return null;
  const index = symbols.findIndex((symbol) => symbol.toUpperCase() === current.toUpperCase());
  const step = dx < 0 ? 1 : -1;
  if (index < 0) return step === 1 ? symbols[0] : symbols.at(-1);
  return symbols.length > 1 ? symbols[(index + step + symbols.length) % symbols.length] : null;
}

function bindChartSwipe(capture, symbol, clearMeasure) {
  let start = null;
  capture.addEventListener("touchstart", (event) => {
    start = event.touches.length === 1 ? {touch: event.touches[0], time: event.timeStamp} : null;
  }, {passive: true});
  capture.addEventListener("touchcancel", () => { start = null; });
  capture.addEventListener("touchend", (event) => {
    const origin = start;
    start = null;
    if (!origin || event.touches.length || state.loading || !capture.isConnected) return;
    const end = event.changedTouches[0];
    if (!end || end.identifier !== origin.touch.identifier) return;
    const next = swipeTarget(shownWatchSymbols(), symbol, end.clientX - origin.touch.clientX,
      end.clientY - origin.touch.clientY, event.timeStamp - origin.time);
    if (!next) return;
    event.preventDefault();  // suppress the tap used to start a measurement
    clearMeasure();
    el.input.value = next;
    loadChart(next);
  }, {passive: false});
}

function rangeWords() {
  return (typeof SPAN_WORDS !== "undefined" && SPAN_WORDS[RANGE]
    ? SPAN_WORDS[RANGE].toLowerCase() : "three-month");
}

function drawChart(opts = {}) {
  if (opts.patch && tryPatchLiveChart()) return;
  const d = shownData();   // the peso copy when that view is on (static/peso.js)
  const pts = d.points;
  const n = pts.length;
  // A live-price redraw keeps what the reader had: the hovered bar and focus.
  const keepIndex = opts.keep ? state.activeIndex : null;
  const hadFocus = Boolean(opts.keep && el.plot.contains(document.activeElement));

  el.plot.textContent = "";
  el.plot.classList.remove("is-stale");

  const closes = pts.map((p) => p.c);
  let lo = Math.min(...closes);
  let hi = Math.max(...closes);

  // Price lines and armed alarms on this symbol. Both are kept on the asset's
  // own price; the peso view places them at today's rate and still prints that.
  const symKey = String(d.symbol || "").trim().toUpperCase();
  const userLines = typeof priceLinesFor === "function" ? priceLinesFor(d.symbol) : [];
  const armedAlarms = (typeof alarms !== "undefined" && Array.isArray(alarms))
    ? alarms.filter((a) => !a.fired && String(a.symbol || "").trim().toUpperCase() === symKey)
    : [];
  const marks = [
    ...userLines.map((l) => ({ alarm: false, price: l.price })),
    ...armedAlarms.filter((a) => Number.isFinite(a.target))
      .map((a) => ({ alarm: true, price: a.target, trail: Boolean(a.trail), neutralStop: Boolean(a.flipTrail) })),
  ].map((m) => ({
    alarm: m.alarm,
    level: d.peso ? m.price * d.peso.rate : m.price,
    text: (m.neutralStop ? "Neutral stop " : m.trail ? "Trail " : "") + formatPrice(m.price, state.data),
  }));
  if (typeof loadHoldings === "function" && typeof holdingCostMark === "function") {
    const cost = holdingCostMark(state.data, d, loadHoldings());
    if (cost) marks.push(cost);
  }
  // Flip prices: where the newest price would change the badge (flip.py).
  if (typeof flipMarks === "function") {
    marks.push(...flipMarks(state.data, (p) => formatPrice(p, state.data))
      .map((m) => ({ ...m, level: d.peso ? m.price * d.peso.rate : m.price })));
  }
  // A far label point joins the scale only when it is close by; past a third of
  // the price range it stays a tag at the edge, so the price keeps its shape.
  const farRoom = (hi - lo) / 3;
  if (marks.length) {
    [lo, hi] = markRange(lo, hi, marks
      .filter((m) => !m.far || (m.level >= lo - farRoom && m.level <= hi + farRoom)).map((m) => m.level));
  }

  if (hi === lo) {                       // flat series still needs a band
    const pad = Math.abs(lo || 1) * 0.01;
    lo -= pad; hi += pad;
  }
  const pad = (hi - lo) * 0.06;
  lo -= pad; hi += pad;

  const yOf = (v) => M.top + IH - ((v - lo) / (hi - lo)) * IH;
  const xOf = (i) => M.left + (n === 1 ? IW / 2 : (i / (n - 1)) * IW);

  const svg = svgEl("svg", {
    viewBox: `0 0 ${PLOT_W} ${PLOT_H}`,
    role: "img",
    tabindex: "0",
    "aria-label": `${d.name} (${d.symbol}) daily closing ` +
                  (d.yieldSeries ? "yield in percent" : "price") +
                  `, ${rangeWords()} window. Use the table view for exact values. ` +
                  "Arrow keys move between bars, Shift or Page Up and Page Down jump five, Home and End go to the ends.",
  });

  // --- gridlines + y ticks (hairline, solid, recessive) ---
  for (const tick of niceTicks(lo, hi, 5)) {
    const y = yOf(tick);
    if (y < M.top - 1 || y > M.top + IH + 1) continue;
    svg.append(svgEl("line", { class: "grid-line", x1: M.left, x2: M.left + IW, y1: y, y2: y }));
    const label = svgEl("text", {
      class: "tick-text", x: M.left - 10, y, "text-anchor": "end", "dominant-baseline": "middle",
    });
    label.textContent = axisTickFmt(tick);   // clean numbers, no trailing zeros
    svg.append(label);
  }

  // --- x ticks: five evenly spaced dates, always ending on the last point ---
  const tickCount = 5;
  const idxSet = new Set();
  for (let k = 0; k < tickCount; k++) {
    idxSet.add(Math.round((k / (tickCount - 1)) * (n - 1)));
  }
  idxSet.add(n - 1);
  for (const i of [...idxSet].sort((a, b) => a - b)) {
    const x = xOf(i);
    const anchor = i === 0 ? "start" : i === n - 1 ? "end" : "middle";
    const label = svgEl("text", {
      class: "tick-text", x, y: M.top + IH + 20, "text-anchor": anchor,
    });
    label.textContent = dayFmt.format(toDate(pts[i].t));
    svg.append(label);
  }

  // --- baseline ---
  svg.append(svgEl("line", {
    class: "axis-line", x1: M.left, x2: M.left + IW, y1: M.top + IH, y2: M.top + IH,
  }));

  // A late Philippine price says so on the graph itself.
  if (d.delayMinutes) {
    const late = svgEl("text", { class: "axis-title", x: M.left + IW, y: M.top - 12, "text-anchor": "end" });
    late.textContent = d.delayMinutes + " min late";
    svg.append(late);
  }

  // --- axis titles ---
  const yTitle = svgEl("text", { class: "axis-title", x: M.left - 10, y: M.top - 12, "text-anchor": "end" });
  // A bond chart's axis is a rate, not a price, and saying so is the only
  // place on the plot that names the unit: the line is the yield in percent.
  yTitle.textContent = d.yieldSeries
    ? "YIELD %"
    : showsCurrency(d) ? String(d.currency).toUpperCase() : "PRICE";
  svg.append(yTitle);

  // --- geometry ---
  const coords = pts.map((p, i) => ({ x: xOf(i), y: yOf(p.c), point: p }));
  if (n >= 1) {
    svg._apdLive = {
      symbol: String(d.symbol || ""),
      currency: String(d.currency || ""),
      n,
      lo, hi,
      firstT: pts[0].t,
      lastT: pts[n - 1].t,
      coords,
      yOf,
      baseY: M.top + IH,
      extremes: JSON.stringify(closeExtremes(closes)),
      endExtreme: closes.at(-1) === Math.max(...closes) || closes.at(-1) === Math.min(...closes),
      marked: Boolean(d.trend?.pullback) || marks.some((m) => !m.flip),
      flipYs: marks.filter((m) => m.flip)
        .map((m) => Math.max(M.top, Math.min(M.top + IH, yOf(m.level)))),
    };
  }
  const linePath = coords.map((c, i) => `${i ? "L" : "M"}${c.x.toFixed(2)} ${c.y.toFixed(2)}`).join(" ");

  // --- volume strip (bottom 18% of plot, behind the price curve) ---
  const vols = typeof chartVolumes === "function" ? chartVolumes(d) : null;
  const volMed = vols && typeof volumeMedian === "function" ? volumeMedian(vols) : null;
  const maxVol = vols ? Math.max(0, ...vols.filter((v) => Number.isFinite(v) && v > 0)) : 0;
  if (vols && maxVol > 0) {
    const volH = IH * 0.18;
    const bw = Math.max(1.5, Math.min(8, (IW / Math.max(1, n - 1)) * 0.62));
    const vg = svgEl("g", { class: "vol-bars", "aria-hidden": "true" });
    for (let i = 0; i < n; i++) {
      const v = Number(vols[i]);
      if (!Number.isFinite(v) || v <= 0) continue;
      const h = Math.max(1, (v / maxVol) * volH);
      const isSpike = Boolean(volMed && v >= volMed * VOLUME_SPIKE);
      vg.append(svgEl("rect", {
        class: "vol-bar" + (isSpike ? " is-spike" : ""),
        x: (coords[i].x - bw / 2).toFixed(2),
        y: (M.top + IH - h).toFixed(2),
        width: bw.toFixed(2),
        height: h.toFixed(2),
      }));
    }
    svg.append(vg);
  }

  // area wash at ~10% under the line (single series -> no legend needed)
  svg.append(svgEl("path", {
    class: "series-area",
    d: `${linePath} L ${coords[coords.length - 1].x.toFixed(2)} ${M.top + IH} ` +
       `L ${coords[0].x.toFixed(2)} ${M.top + IH} Z`,
  }));
  svg.append(svgEl("path", { class: "series-line", d: linePath }));

  const unusual = unusualMoves(closes);
  if (svg._apdLive) svg._apdLive.latestRatio = unusual.get(n - 1);
  for (const [i] of unusual) {
    const x = coords[i].x;
    const base = M.top + IH;
    svg.append(svgEl("line", {class: "unusual-move", x1: x, x2: x, y1: base + 1, y2: base + 7,
      stroke: "currentColor", "stroke-width": 2}));
  }
  const extremes = closeExtremes(closes);
  for (const {i, kind, offset} of extremes) {
    const {x, y} = coords[i];
    const tip = y + offset * 7;
    const base = tip + offset * 6;
    const marker = svgEl("path", {class: "close-extreme", fill: "currentColor",
      d: `M${x} ${tip}L${x - 4} ${base}H${x + 4}Z`});
    marker.setAttribute("aria-label", kind + " · " + formatPrice(closes[i], d));
    svg.append(marker);
  }

  const guide = pullbackGuide(state.data);
  if (guide) {
    const path = coords.slice(guide.start).map((c, j) => {
      const native = state.data.points[guide.start + j].c;
      const rate = d.peso && native ? c.point.c / native : 1;
      return `${j ? "L" : "M"}${c.x} ${yOf(guide.mean * rate)}`;
    }).join(" ");
    const average = svgEl("path", { class: "pullback-average", d: path });
    const title = svgEl("title");
    title.textContent = "20-bar average · " + formatPrice(guide.mean, state.data);
    average.append(title);
    const ref = coords[guide.reference];
    const ring = svgEl("circle", { class: "pullback-reference", cx: ref.x, cy: ref.y, r: 5 });
    const ringTitle = svgEl("title");
    ringTitle.textContent = "Close 10 bars ago · " + formatPrice(ref.point.c, d);
    ring.append(ringTitle);
    svg.append(average, ring);
    const lastRate = d.peso && state.data.points.at(-1).c ? pts[n - 1].c / state.data.points.at(-1).c : 1;
    marks.push({ level: guide.mean * lastRate, alarm: false, pullback: true, noLine: true,
      text: "20-bar avg " + formatPrice(guide.mean * lastRate, d),
      hover: "20-bar average price. Next to the ring (close 10 bars ago), it is why the badge says pulling back or bouncing." });
  }

  // --- onset marker dot (hollow ring where the current trend run started) ---
  let onsetIdx = -1;
  if (d.onset && Number.isFinite(d.onset.since) && !d.onset.censored && n >= 2) {
    const targetT = d.onset.since;
    if (targetT >= pts[0].t && targetT <= pts[n - 1].t) {
      let best = -1, bestDiff = Infinity;
      for (let i = 0; i < n; i++) {
        const diff = Math.abs(pts[i].t - targetT);
        if (diff < bestDiff) { bestDiff = diff; best = i; }
      }
      if (best >= 0 && bestDiff <= 86400) onsetIdx = best;
    }
  }
  if (onsetIdx >= 0) {
    const oc = coords[onsetIdx];
    const dirCls = d.trend && (d.trend.label === "bullish" || d.trend.label === "bearish")
      ? " is-" + d.trend.label : "";
    const ring = svgEl("circle", {
      class: "onset-dot" + dirCls, cx: oc.x, cy: oc.y, r: 5.5,
    });
    const title = svgEl("title");
    title.textContent = turnWords(d) + " · " + fullFmt.format(toDate(oc.point.t)) +
      (Number.isFinite(d.onset.run) ? ` (${d.onset.run} bars)` : "");
    ring.append(title);
    svg.append(ring);
  }

  const qualityByBar = new Map();
  for (const flag of d.quality || []) {
    for (const [j, index] of (flag.bars || []).entries()) {
      const stamp = flag.stamps?.[j];
      let i = index;
      if (!Number.isFinite(stamp)) continue;
      if (pts[i]?.t !== stamp) {
        i = pts.findIndex((p) => p.t === stamp);
        if (i < 0 || pts.some((p, k) => k !== i && p.t === stamp)) continue;
      }
      if (!qualityByBar.has(i)) qualityByBar.set(i, []);
      qualityByBar.get(i).push(flag.text);
    }
  }
  for (const [i, messages] of qualityByBar) {
    const x = coords[i].x, y = M.top + 1;
    const pin = svgEl("path", { class: "quality-pin", d: `M${x - 3} ${y}h6l-3 6Z` });
    const title = svgEl("title");
    title.textContent = messages.join(" · ");
    pin.append(title);
    svg.append(pin);
  }

  // --- "R" ticks where a Treasury future changes contract (static/rollticks.js)
  const rolls = typeof rollBars === "function" ? rollBars(d.symbol, pts, vols) : [];
  if (rolls.length) drawRollMarks(svg, rolls, coords);

  // --- ex-dividend "D" ticks on PSE names (static/dividends.js) ---
  if (typeof drawDividendMarks === "function") drawDividendMarks(svg, d, coords);

  // --- end marker + a single direct label (the endpoint) ---
  const lastC = coords[coords.length - 1];
  svg.append(svgEl("circle", { class: "end-dot", cx: lastC.x, cy: lastC.y, r: 4.5 }));

  // --- hover layer: crosshair, dot, tooltip, keyboard focus target ---
  const crosshair = svgEl("line", {
    class: "crosshair", y1: M.top, y2: M.top + IH, x1: 0, x2: 0, visibility: "hidden",
  });
  const hoverDot = svgEl("circle", { class: "hover-dot", r: 4.5, cx: 0, cy: 0, visibility: "hidden" });
  svg.append(crosshair, hoverDot);

  // one transparent target spanning the plot so the pointer only has to be close
  const capture = svgEl("rect", {
    x: M.left, y: M.top, width: IW, height: IH, fill: "transparent", style: "cursor:crosshair",
  });
  svg.append(capture);

  el.plot.append(svg);

  const tooltip = document.createElement("div");
  tooltip.className = "tooltip";
  tooltip.hidden = true;
  const dateLine = document.createElement("div");
  dateLine.className = "tt-date";

  const row = document.createElement("div");
  row.className = "tt-row";
  const key = document.createElement("span");
  key.className = "tt-key";
  const value = document.createElement("span");
  value.className = "tt-value";
  const label = document.createElement("span");
  label.className = "tt-label";
  row.append(key, value, label);
  const volLine = document.createElement("div");
  volLine.className = "tt-sub";
  const onsetLine = document.createElement("div");
  onsetLine.className = "tt-sub";
  onsetLine.textContent = turnWords(d);
  const qualityLine = document.createElement("div");
  qualityLine.className = "tt-sub";
  const moveLine = document.createElement("div");
  moveLine.className = "tt-sub tt-moves";
  tooltip.append(dateLine, row, moveLine, volLine, onsetLine, qualityLine);
  el.plot.append(tooltip);

  // endpoint label lives in the SVG so it tracks the plot's own scale
  const endLabel = svgEl("text", {
    class: "end-label", x: lastC.x + 14, y: lastC.y, "dominant-baseline": "middle",
  });
  endLabel.textContent = formatPrice(lastC.point.c, d);
  svg.append(endLabel);
  if (marks.length) drawMarks(svg, marks, { lo, hi, yOf, endLabel });

  /* ---- interaction ---- */
  // The peso pair's Saturday and Sunday points are Coins.ph's USDC/PHP price
  // (`weekendProxy.stamps`), not an interbank close. The server names them so
  // this readout can say whose number each one is.
  const proxyStamps = new Set((d.weekendProxy && d.weekendProxy.stamps) || []);
  const indexFromEvent = (ev) => {
    const box = svg.getBoundingClientRect();
    const mx = ((ev.clientX - box.left) / box.width) * PLOT_W;
    const ratio = (mx - M.left) / IW;
    return Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1))));
  };

  const showAt = (i) => {
    const c = coords[i];
    state.activeIndex = i;

    crosshair.setAttribute("x1", c.x);
    crosshair.setAttribute("x2", c.x);
    crosshair.setAttribute("visibility", "visible");
    hoverDot.setAttribute("cx", c.x);
    hoverDot.setAttribute("cy", c.y);
    hoverDot.setAttribute("visibility", "visible");

    dateLine.textContent = fullFmt.format(toDate(c.point.t));
    value.textContent = formatPrice(c.point.c, d);
    // Every bar but the newest is the session's own close. The newest may not
    // be -- it can be the price trading now or the last extended-hours print --
    // and `lastBarBasis` is the server's call on which, so a post-market print
    // never reads as the official close. A weekend bar is neither: it is the
    // stablecoin's price for a day the FX week did not trade.
    label.textContent = proxyStamps.has(c.point.t)
      ? basisWord("weekend", d)
      : i === n - 1 ? basisWord(d.lastBarBasis, d) : basisWord(null, d);
    const volume = Number(vols?.[i]);
    volLine.hidden = !(Number.isFinite(volume) && volume > 0);
    if (!volLine.hidden) {
      const ratioTxt = volMed && volume >= volMed * VOLUME_SPIKE
        ? ` (${(volume / volMed).toFixed(1)}× usual)` : "";
      volLine.textContent = `Vol ${shareFmt.format(volume)}${ratioTxt}`;
    }
    moveLine.textContent = barMoves(coords.map((p) => p.point), i, d.yieldSeries || d.unit === "%",
      typeof wikaOn === "function" && wikaOn());
    moveLine.hidden = !moveLine.textContent;
    onsetLine.hidden = i !== onsetIdx;
    const barNotes = [...(qualityByBar.get(i) || []), ...(rolls.includes(i) ? [ROLL_NOTE] : [])];
    if (unusual.has(i)) barNotes.push(unusual.get(i).toFixed(1) + "× the usual daily move");
    const extreme = extremes.find((mark) => mark.i === i);
    if (extreme) {
      const gap = coords[n - 1].point.c - c.point.c;
      barNotes.push(extreme.kind + " · to latest " + formatDelta(gap, d));
    }
    qualityLine.hidden = !barNotes.length;
    qualityLine.textContent = barNotes.join(" · ");
    tooltip.hidden = false;

    const box = svg.getBoundingClientRect();
    const scale = box.width / PLOT_W;
    let left = c.x * scale;
    const halfTip = tooltip.offsetWidth / 2;
    left = Math.max(halfTip + 4, Math.min(box.width - halfTip - 4, left));
    tooltip.style.left = left + "px";
    tooltip.style.top = (c.y * (box.height / PLOT_H)) + "px";
  };

  const clear = () => {
    if (moveRaf) cancelAnimationFrame(moveRaf);
    moveRaf = 0;
    state.activeIndex = null;
    crosshair.setAttribute("visibility", "hidden");
    hoverDot.setAttribute("visibility", "hidden");
    tooltip.hidden = true;
  };

  // One readout per frame, and none when the nearest bar has not changed.
  let moveRaf = 0, moveEv = null;
  capture.addEventListener("pointermove", (ev) => {
    moveEv = ev;
    if (moveRaf) return;
    moveRaf = requestAnimationFrame(() => {
      moveRaf = 0;
      if (!svg.isConnected) return;
      const i = indexFromEvent(moveEv);
      if (i !== state.activeIndex || tooltip.hidden) showAt(i);
    });
  });
  capture.addEventListener("pointerleave", clear);
  svg.addEventListener("blur", clear);

  // Two clicks measure the past move between those bars. The line is a
  // picture of bars already drawn. It does not name a target.
  let measureStart = null;
  const measureLine = svgEl("line", {
    class: "measure-line", x1: 0, x2: 0, y1: 0, y2: 0, visibility: "hidden",
  });
  svg.append(measureLine);
  const measureNote = document.getElementById("chartMeasure");
  const clearMeasure = () => {
    measureStart = null;
    measureLine.setAttribute("visibility", "hidden");
    if (measureNote) { measureNote.hidden = true; measureNote.textContent = ""; }
  };
  bindChartSwipe(capture, d.symbol, clearMeasure);
  capture.addEventListener("click", (ev) => {
    const i = indexFromEvent(ev);
    if (measureStart === null) {
      measureStart = i;
      if (measureNote) {
        measureNote.hidden = false;
        measureNote.textContent = "Click a second bar to measure the move.";
      }
      return;
    }
    if (measureStart === i) { clearMeasure(); return; }
    const from = coords[Math.min(measureStart, i)];
    const to = coords[Math.max(measureStart, i)];
    const move = typeof measureMove === "function"
      ? measureMove(from.point.c, to.point.c, Math.abs(i - measureStart)) : null;
    measureLine.setAttribute("x1", from.x);
    measureLine.setAttribute("y1", from.y);
    measureLine.setAttribute("x2", to.x);
    measureLine.setAttribute("y2", to.y);
    measureLine.setAttribute("visibility", "visible");
    if (measureNote && move) {
      const sign = move.change >= 0 ? "+" : "−";
      const money = formatPrice(Math.abs(move.change), d);
      const pct = Number.isFinite(move.pct)
        ? `, ${sign}${Math.abs(move.pct).toFixed(2)}%` : "";
      measureNote.hidden = false;
      measureNote.textContent = `${sign}${money} over ${move.bars} bar${move.bars === 1 ? "" : "s"}${pct}. Past bars only.`;
    }
    measureStart = null;
  });

  // keyboard: the same readout as hover, reachable without a pointer
  svg.addEventListener("keydown", (ev) => {
    const cur = state.activeIndex === null ? n - 1 : state.activeIndex;
    let next = null;
    const step = ev.shiftKey ? 5 : 1;
    if (ev.key === "ArrowRight") next = Math.min(n - 1, cur + step);
    else if (ev.key === "ArrowLeft") next = Math.max(0, cur - step);
    else if (ev.key === "PageDown") next = Math.max(0, cur - 5);
    else if (ev.key === "PageUp") next = Math.min(n - 1, cur + 5);
    else if (ev.key === "Home") next = 0;
    else if (ev.key === "End") next = n - 1;
    else if (ev.key === "Escape") { clear(); clearMeasure(); return; }
    if (next === null) return;
    ev.preventDefault();
    showAt(next);
  });

  if (hadFocus) svg.focus({ preventScroll: true });
  if (keepIndex !== null && keepIndex < n) showAt(keepIndex);
  drawPlotTrend();
}

/* ---- table view: the WCAG-clean twin of the chart ---- */
function patchLastTableRow() {
  const d = shownData();
  const pts = d && d.points;
  const rows = el.tableWrap && el.tableWrap.querySelectorAll("tbody tr");
  if (!pts || pts.length < 2 || !rows || rows.length !== pts.length) {
    drawTable();
    return;
  }
  const i = pts.length - 1;
  const cells = rows[i].children;
  if (!cells || cells.length < 3) { drawTable(); return; }
  cells[1].textContent = formatPrice(pts[i].c, d);
  cells[2].textContent = formatDelta(pts[i].c - pts[i - 1].c, d);
}

function drawTable() {
  const d = shownData();   // the peso copy when that view is on (static/peso.js)
  const pts = d.points;
  const proxyStamps = new Set((d.weekendProxy && d.weekendProxy.stamps) || []);
  const hasPts = Boolean(pts && pts.length);
  el.tableToggle.hidden = !hasPts;
  el.csvExport.hidden = !hasPts;
  // A folded table is built when it is opened (events.js), not on every redraw.
  if (el.tableWrap.hidden) return;

  el.tableWrap.textContent = "";
  const table = document.createElement("table");

  const caption = document.createElement("caption");
  // The newest row can be a price that has not settled (live, or the last
  // extended-hours print). Say so here too: the table is the keyboard- and
  // screen-reader-clean twin of the chart, and its "Close" heading would
  // otherwise be the only thing that column ever said.
  const basis = BASIS_WORDS[d.lastBarBasis];
  caption.textContent = `${d.name} (${d.symbol}) — daily closes, ${rangeWords()} window.` +
    (basis
      ? ` The newest row is ${basis === "after-hours" ? "an" : "a"} ${basis} price, not a settled close.`
      : "") +
    (d.weekendProxy
      ? ` Saturday and Sunday rows are Coins.ph's ${d.weekendProxy.pair || "USDC/PHP"} price: the peso pair does not trade at the weekend.`
      : "");
  table.append(caption);

  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  for (const heading of ["Date", "Close", "Change"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = heading;
    hrow.append(th);
  }
  thead.append(hrow);
  table.append(thead);

  const tbody = document.createElement("tbody");
  pts.forEach((p, i) => {
    const tr = document.createElement("tr");
    const date = document.createElement("td");
    date.textContent = fullFmt.format(toDate(p.t));

    const close = document.createElement("td");
    close.textContent = formatPrice(p.c, d);
    // The newest row is the point the chart's tooltip labels: when that figure
    // is live or an extended-hours print, the cell says so on hover instead of
    // passing under a "Close" heading it does not answer to. A weekend row of
    // the peso pair is the stablecoin's price, and says that instead.
    if (proxyStamps.has(p.t)) {
      close.title = basisWord("weekend", d);
    } else if (i === pts.length - 1 && BASIS_WORDS[d.lastBarBasis]) {
      close.title = basisWord(d.lastBarBasis, d);
    }

    const change = document.createElement("td");
    change.textContent = i === 0 ? "—" : formatDelta(p.c - pts[i - 1].c, d);

    tr.append(date, close, change);
    tbody.append(tr);
  });
  table.append(tbody);

  el.tableWrap.append(table);
}

function exportChartCsv() {
  const d = shownData();   // the peso copy when that view is on (static/peso.js)
  if (!d || !d.points || !d.points.length) return;
  const pts = d.points;
  const proxyStamps = new Set((d.weekendProxy && d.weekendProxy.stamps) || []);
  const unit = d.unit || d.currency || "";
  const rows = pts.map((p, i) => {
    const change = i === 0 ? "" : Number((p.c - pts[i - 1].c).toFixed(8));
    let note = "";
    if (proxyStamps.has(p.t)) note = basisWord("weekend", d);
    else if (i === pts.length - 1 && BASIS_WORDS[d.lastBarBasis]) note = basisWord(d.lastBarBasis, d);
    return [sessionDate(p.t), p.c, change, unit, note];
  });
  const slug = String(d.symbol || "chart").replace(/[^A-Za-z0-9._-]+/g, "_");
  downloadCsv(`${slug}-${RANGE}.csv`, ["Date", "Close", "Change", "Unit", "Note"], rows);
}
