"use strict";

/* ---- past-year label strip ----
   A thin band under the chart: one slice per trading bar of the past year,
   coloured by the label that bar carried (`/api/labelhistory`, which re-reads
   the same classifier on each past three-month window -- see labelhistory.py).
   Loaded after the chart draws, as its own request, so the chart never waits
   for it. History only: how often the label happened, never odds. */

const labelStripMemo = new Map();      // symbol -> {at, data}
const LABEL_STRIP_TTL = 30 * 60 * 1000;
const LABEL_STRIP_WORD = { bullish: "Bullish", bearish: "Bearish", neutral: "Neutral" };

/* Runs of equal labels: [{label, from, to}] with bar indices, None kept as null. */
function labelRuns(labels, held) {
  const runs = [];
  (labels || []).forEach((x, i) => {
    const last = runs[runs.length - 1];
    if (last && last.label === x && Boolean(held?.[i]) === Boolean(held?.[i - 1])) last.to = i;
    else runs.push({ label: x, from: i, to: i });
  });
  return runs;
}

/* Staying power (2026-12-11): how many bars past bullish and bearish runs in
   the strip lasted, and how long the run now on screen has gone. Only whole
   runs count: the first run is cut off by the strip's left edge and the last
   one has not ended. The median, so one long run does not set the number. */
function labelStaying(labels) {
  // Bars with no label are dropped first, as the note under the strip
  // counts runs (onset.history_summary), so the two never disagree.
  const list = labels || [];
  const runs = labelRuns(list.filter((x) => x != null));
  // An unscored newest bar: no run can be called current.
  const cur = runs.length && list[list.length - 1] != null ? runs[runs.length - 1] : null;
  const whole = runs.slice(1, -1);
  const typical = {};
  for (const k of ["bullish", "bearish"]) {
    const lens = whole.filter((r) => r.label === k).map((r) => r.to - r.from + 1).sort((a, b) => a - b);
    if (!lens.length) { typical[k] = null; continue; }
    const mid = lens.length >> 1;
    const median = lens.length % 2 ? lens[mid] : (lens[mid - 1] + lens[mid]) / 2;
    typical[k] = { median, runs: lens.length, longest: lens[lens.length - 1] };
  }
  return {
    current: cur ? { label: cur.label, bars: cur.to - cur.from + 1, cut: runs.length === 1 } : null,
    typical,
  };
}

/* One pill per label with whole runs: the typical length, and for the label
   now showing a bar of this run against it. */
function stayingPills(st) {
  const out = [];
  if (!st) return out;
  for (const k of ["bullish", "bearish"]) {
    const t = st.typical[k];
    const now = st.current && st.current.label === k ? st.current : null;
    if (!t && !now) continue;
    const word = LABEL_STRIP_WORD[k];
    const ratio = now && t ? Math.min(2, now.bars / t.median) : null;
    let hover;
    if (t) {
      hover = `Past ${k} runs this year lasted ${t.median} bars at the median (${t.runs} whole run${t.runs === 1 ? "" : "s"}, longest ${t.longest}).`;
    } else {
      hover = `No whole ${k} run in the past year to compare with.`;
    }
    if (now) hover = `This ${k} run is ${now.bars} bar${now.bars === 1 ? "" : "s"} long${now.cut ? " (started before the strip)" : ""}. ` + hover;
    out.push({
      label: k,
      text: word + (now ? ` ${now.bars}` : "") + (t ? ` · typical ${t.median}` : " · no past run"),
      ratio, hover: hover + " What happened, not odds.",
    });
  }
  return out;
}

function drawStayingPills(labels) {
  const wrap = document.createElement("div");
  wrap.className = "stay-pills";
  for (const p of stayingPills(labelStaying(labels))) {
    const pill = document.createElement("span");
    pill.className = "stay-pill is-" + p.label;
    pill.title = p.hover;
    pill.tabIndex = 0;            // keyboard reaches the sentence too
    const text = document.createElement("span");
    text.textContent = p.text;
    text.setAttribute("aria-hidden", "true");
    const said = document.createElement("span");
    said.className = "sr-only";
    said.textContent = p.hover;
    pill.append(text, said);
    if (p.ratio !== null) {
      const meter = document.createElement("span");
      meter.className = "stay-meter";
      meter.setAttribute("aria-hidden", "true");
      const fill = document.createElement("span");
      fill.className = "stay-fill" + (p.ratio >= 1 ? " is-past" : "");
      fill.style.width = (p.ratio / 2 * 100).toFixed(1) + "%";
      const mark = document.createElement("span");
      mark.className = "stay-typical";
      meter.append(fill, mark);
      pill.append(meter);
    }
    wrap.append(pill);
  }
  return wrap.childElementCount ? wrap : null;
}

function labelStripSentence(h) {
  const s = h.summary || {};
  const c = s.counts || {};
  if (!s.bars) return "";
  const pct = (k) => Math.round((c[k] || 0) / s.bars * 100);
  const bits = [
    `Past year: bullish on ${c.bullish || 0} of ${s.bars} bars (${pct("bullish")}%), ` +
    `bearish on ${c.bearish || 0} (${pct("bearish")}%), neutral on ${c.neutral || 0}`,
    `${s.changes} label change${s.changes === 1 ? "" : "s"}`,
  ];
  const longest = s.longest || {};
  if (longest.bullish) bits.push(`longest bullish run ${longest.bullish} bars`);
  if (longest.bearish) bits.push(`longest bearish run ${longest.bearish} bars`);
  return bits.join(" · ") + ". What happened, not odds.";
}

function boughtRibbon(h, bought) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(bought || "") || !Array.isArray(h.t)) return null;
  const start = h.t.findIndex((t) => sessionDay(t, h.timezone || "UTC") >= bought);
  if (start < 0) return null;
  return { start, labels: h.labels.slice(start), partial: bought < sessionDay(h.t[0], h.timezone || "UTC") };
}

function drawBoughtRibbon(h) {
  const holding = typeof loadHoldings === "function" && loadHoldings().find((row) =>
    String(row.symbol).toUpperCase() === String(h.symbol).toUpperCase());
  const ribbon = holding && boughtRibbon(h, holding.bought);
  if (!ribbon) return null;
  const box = document.createElement("div");
  const text = document.createElement("span");
  text.textContent = "Labels since buy · " + holding.bought + (ribbon.partial ? " · available history only" : "");
  const svg = svgEl("svg", {class: "label-strip", viewBox: "0 0 " + ribbon.labels.length + " 10",
    preserveAspectRatio: "none", role: "img", "aria-label": text.textContent});
  for (const run of labelRuns(ribbon.labels, h.held?.slice(ribbon.start))) {
    const rect = svgEl("rect", {x:run.from, y:0, height:10, width:run.to-run.from+1, class:"strip-"+(run.label || "none")});
    const title = svgEl("title");
    title.textContent = (run.label || "Unscored") + " · " + sessionDay(h.t[ribbon.start+run.from],h.timezone) +
      " to " + sessionDay(h.t[ribbon.start+run.to],h.timezone);
    if (h.held?.[ribbon.start + run.from]) {
      rect.setAttribute("fill-opacity", 0.5);
      title.textContent += " · held";
    }
    rect.append(title);
    svg.append(rect);
  }
  box.append(text,svg);
  return box;
}

function firstUnseen(h, start) {
  if (!h.tuningEnd || !h.t) return -1;
  return h.t.findIndex((stamp, i) => i >= start && h.labels[i] &&
    sessionDay(stamp, h.timezone || "UTC") > h.tuningEnd);
}

function postTuningRate(labels, first) {
  if (first < 0) return null;
  let changes = 0, pairs = 0;
  for (let i = first + 1; i < labels.length; i++) {
    if (!labels[i] || !labels[i - 1]) continue;
    pairs++;
    if (labels[i] !== labels[i - 1]) changes++;
  }
  return pairs ? {changes, pairs, rate: 100 * changes / pairs} : null;
}

function drawLabelStrip(h) {
  const box = document.getElementById("labelHistory");
  if (!box) return;
  const labels = h && h.labels;
  if (!labels || !labels.length || !(h.summary && h.summary.bars)) { box.hidden = true; return; }
  // The oldest bars have no three-month window behind them (no label). They
  // drew as an empty gap at the left, so the strip starts at the first label.
  let start = labels.findIndex((x) => x != null);
  if (start < 0) start = 0;
  const n = labels.length - start;
  const svg = svgEl("svg", {
    class: "label-strip", viewBox: `0 0 ${n} 10`, preserveAspectRatio: "none",
    role: "img", "aria-label": labelStripSentence(h),
  });
  const fmt = new Intl.DateTimeFormat("en-CA", {
    timeZone: h.timezone || "UTC", year: "numeric", month: "2-digit", day: "2-digit" });
  const day = (i) => {
    const t = h.t && h.t[i + start];
    return t ? fmt.format(new Date(t * 1000)) : "";
  };
  for (const r of labelRuns(labels.slice(start), h.held?.slice(start))) {
    const rect = svgEl("rect", {
      x: r.from, y: 0, width: r.to - r.from + 1, height: 10,
      class: "strip-" + (r.label || "none"),
    });
    const title = svgEl("title", {});
    const bars = r.to - r.from + 1;
    title.textContent = `${r.label ? LABEL_STRIP_WORD[r.label] : "Not enough history"}: ` +
      `${day(r.from)} to ${day(r.to)} (${bars} bar${bars === 1 ? "" : "s"})`;
    if (h.held?.[start + r.from]) {
      rect.setAttribute("fill-opacity", 0.5);
      title.textContent += " · held";
    }
    rect.append(title);
    svg.append(rect);
  }
  const ends = document.createElement("div");
  ends.className = "label-strip-ends";
  const a = document.createElement("span");
  a.textContent = day(0);
  const b = document.createElement("span");
  b.textContent = day(n - 1);
  ends.append(a);
  const unseen = firstUnseen(h, start);
  if (unseen >= 0) {
    const x = unseen - start;
    const mark = svgEl("rect", {x, y: 0, width: n - x, height: 2, fill: "currentColor",
      "pointer-events": "none"});
    svg.append(mark);
    const key = document.createElement("span");
    key.textContent = "After tuning · " + (n - x) + " bars";
    key.title = "The dark edge marks bars after " + h.tuningEnd + ", excluded from tuning.";
    ends.append(key);
  }
  ends.append(b);
  const note = document.createElement("p");
  note.className = "stat-note";
  note.textContent = labelStripSentence(h) +
    (h.inverted ? " Read as the bond price, like the badge." : "") +
    " Each bar is labelled from the three months before it." +
    (h.held?.some(Boolean) ? " Lighter bars held an earlier label." : "") +
    (h.cached && h.fetchedAt && !h.revalidate ? ` Source unreachable; bars last retrieved ${new Date(h.fetchedAt * 1000).toLocaleString()}.` : "");
  const stay = drawStayingPills(labels.slice(start));
  const rate = postTuningRate(labels, unseen);
  let pill = null;
  if (rate && Number.isFinite(h.baselineChanges)) {
    pill = document.createElement("span");
    pill.className = "stay-pill";
    pill.textContent = rate.rate.toFixed(1) + " changes per 100 bars · baseline " + h.baselineChanges;
    pill.title = rate.changes + " label changes across " + rate.pairs +
      " consecutive bar pairs after " + h.tuningEnd + ". The baseline covers all tuning assets.";
  }
  box.replaceChildren(...[svg, ends, drawBoughtRibbon(h), stay, pill, note].filter(Boolean));
  if (h.windowStarts && h.closes && h.tailTimes) {
    const panel = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "Inspect a historical trend call";
    const slider = document.createElement("input");
    slider.type = "range";
    slider.setAttribute("aria-label", "Historical bar");
    slider.min = start;
    slider.max = labels.length - 1;
    slider.value = box.dataset.historyAsset === h.symbol && h.t.includes(Number(box.dataset.historyTime))
      ? h.t.indexOf(Number(box.dataset.historyTime)) : slider.max;
    const caption = document.createElement("p");
    caption.setAttribute("aria-live", "polite");
    const chart = svgEl("svg", {viewBox: "0 0 400 70", preserveAspectRatio: "none",
      "aria-hidden": "true", class: "history-window"});
    function selectBar() {
      const i = Number(slider.value);
      const first = h.windowStarts[i];
      const end = h.offset + i;
      const values = first == null ? [] : h.closes.slice(first, end + 1);
      const date = day(i - start);
      slider.setAttribute("aria-valuetext", date);
      box.dataset.historyAsset = h.symbol;
      box.dataset.historyTime = h.t[i];
      chart.replaceChildren();
      if (!values.length || !labels[i]) {
        caption.textContent = date + " · Insufficient history";
        return;
      }
      let verdict = LABEL_STRIP_WORD[labels[i]];
      if (labels[i] !== "neutral") {
        if (h.held[i]) verdict += " (held in the hold band)";
        else if (labels[i-1] && labels[i-1] !== labels[i]) verdict += " (new call)";
      }
      const unit = h.inverted ? "%" : h.currency || h.unit || "";
      caption.textContent = date + " · " + verdict + " · " + (h.inverted ? "Yield " : "Close ") +
        h.closes[end] + " " + unit + " · " + values.length + " bars";
      const startTime = first < h.offset ? h.tailTimes[first] : h.t[first - h.offset];
      caption.textContent += " from " + fmt.format(new Date(startTime * 1000));
      const lo = Math.min(...values), span = Math.max(...values) - lo;
      const line = values.map((v, j) => [j * 398 / Math.max(1, values.length - 1) + 1,
        span ? 67 - 64 * (v - lo) / span : 35].join(",")).join(" ");
      chart.append(svgEl("polyline", {points: line, stroke: "currentColor", fill: "none",
        "stroke-width": 2, "vector-effect": "non-scaling-stroke"}));
    }
    panel.open = box.dataset.historyOpen === h.symbol;
    panel.ontoggle = () => { if (panel.isConnected) box.dataset.historyOpen = panel.open ? h.symbol : ""; };
    slider.oninput = selectBar;
    svg.onclick = (event) => {
      const bounds = svg.getBoundingClientRect();
      slider.value = start + Math.min(n - 1, Math.max(0, Math.floor(n * (event.clientX - bounds.left) / bounds.width)));
      panel.open = true;
      selectBar();
    };
    panel.append(summary, slider, caption, chart);
    box.append(panel);
    selectBar();
  }
  box.hidden = false;
}

let labelStripTimer = null;
let labelStripPending = null;
let labelStripVisible = true;
let labelStripIO = null;

(function wireLabelStripVisibility() {
  // Node unit tests load this file without a document.
  if (typeof document === "undefined") return;
  // Watch the plot, not #labelHistory: the strip starts hidden, and a hidden
  // box never intersects, which would starve the first fetch forever.
  const plot = document.getElementById("plot");
  if (!plot || typeof IntersectionObserver !== "function") return;
  labelStripIO = new IntersectionObserver((entries) => {
    for (const e of entries) {
      labelStripVisible = e.isIntersecting;
      if (labelStripVisible && labelStripPending) {
        const sym = labelStripPending;
        labelStripPending = null;
        loadLabelStrip(sym);
      }
    }
  }, { rootMargin: "80px 0px" });
  labelStripIO.observe(plot);
})();

/* Asked after a short rest, and only if the chart is still on that asset:
   stepping through table rows must not queue a year of bars per row.
   Deferred while the strip is scrolled off-screen (IntersectionObserver). */
function loadLabelStrip(symbol) {
  const box = document.getElementById("labelHistory");
  if (!box || !symbol) return;
  const key = String(symbol).toUpperCase();
  if (box.dataset.symbol !== key) box.hidden = true;
  if (!labelStripVisible) {
    labelStripPending = symbol;
    return;
  }
  clearTimeout(labelStripTimer);
  labelStripTimer = setTimeout(() => {
    if (String(state.chartSymbol || "").toUpperCase() === key) fetchLabelStrip(symbol);
  }, 500);
}

async function fetchLabelStrip(symbol) {
  const box = document.getElementById("labelHistory");
  if (!box || !symbol) return;
  const key = String(symbol).toUpperCase();
  if (box.dataset.symbol !== key) box.hidden = true;    // never show another asset's strip
  box.dataset.symbol = key;
  // The strip's newest slice is the badge's label. When the badge has moved
  // on since the strip was read, the strip is read again.
  const badge = state.data && state.data.trend && state.data.trend.label;
  const agrees = (h) => !badge || !h.labels || !h.labels.length || h.labels[h.labels.length - 1] === badge;
  const hit = labelStripMemo.get(key);
  // `hit.badge` is the badge a copy was fetched under: one re-read per badge
  // change, not one per redraw, if the two still differ afterwards.
  if (hit && Date.now() - hit.at < LABEL_STRIP_TTL && (agrees(hit.data) || hit.badge === badge)) {
    drawLabelStrip(hit.data);
    return;
  }
  try {
    const fresh = Boolean(hit);   // a stale or disagreeing copy: ask the server anew
    const data = await requestJSON("/api/labelhistory?symbol=" + encodeURIComponent(symbol) +
      (fresh ? "&fresh=1" : ""));
    labelStripMemo.delete(key);
    labelStripMemo.set(key, { at: Date.now(), data, badge });
    // Kept to the 40 most recent symbols, so a long session of browsing
    // does not hold every year of labels it ever opened.
    while (labelStripMemo.size > 40) labelStripMemo.delete(labelStripMemo.keys().next().value);
    if (String(state.chartSymbol || "").toUpperCase() !== key) return;   // reader moved on
    drawLabelStrip(data);
  } catch {
    if (String(state.chartSymbol || "").toUpperCase() === key) box.hidden = true;
  }
}

if (typeof module !== "undefined") module.exports = { labelRuns, labelStripSentence, labelStaying, stayingPills };
