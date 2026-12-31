"use strict";
/* The range buttons over "Recently bullish assets" (2027-01-01). Each range is
   a separate list, judged on that range's own chart. Three months is the main
   list and stays drawn by `loadRecent`; the others are read here from
   `/api/recent?range=…` when picked, and re-read while they are on screen. */

const RANGE_LIST_POLL = 60 * 1000;
const RANGE_LIST_WAIT = 5 * 1000;
const rangeList = { span: "3mo", sig: null, timer: null, seq: 0 };
const rangeView = {
  market: "", text: "", hidePullback: false, freshOnly: false,
  watchedOnly: false, volSpikeOnly: false, extremeOnly: false, key: null, dir: 1,
};

function mainListShown() {
  return rangeList.span === "3mo";
}

function rangeListNote(payload) {
  if (payload.pending && !payload.checkedAt) {
    return "Building this list. It starts after the main scan, and the first one of the day can take a few minutes.";
  }
  const at = payload.checkedAt ? "Swept " + new Date(payload.checkedAt * 1000).toLocaleString() : "";
  return [at + (payload.cached ? " — saved copy" : ""), payload.note,
    payload.staleError ? "last refresh failed — " + payload.staleError : ""]
    .filter(Boolean).join(" · ");
}

function drawRangeButtons() {
  const box = document.getElementById("recentRanges");
  if (!box) return;
  if (!box.dataset.bound) {
    box.dataset.bound = "1";
    for (const span of Object.keys(LIST_SPANS)) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ghost-btn";
      b.dataset.range = span;
      b.textContent = span;
      b.title = "Assets bullish on their " + LIST_SPANS[span].adjective + " chart";
      b.addEventListener("click", () => showRangeList(span));
      box.append(b);
    }
  }
  for (const b of box.querySelectorAll("button[data-range]")) {
    b.setAttribute("aria-pressed", String(b.dataset.range === rangeList.span));
  }
}

function showRangeList(span) {
  if (!LIST_SPANS[span] || span === rangeList.span) return;
  rangeList.span = span;
  rangeList.seq += 1;
  clearTimeout(rangeList.timer);
  drawRangeButtons();
  const main = mainListShown();
  const grid = document.getElementById("recentRangeGrid");
  el.recentGrid.hidden = !main;
  grid.hidden = main;
  grid.textContent = "";
  rangeList.sig = null;
  delete tableRenderers.range;
  document.getElementById("recentRangeWords").textContent = LIST_SPANS[span].words;
  // Scan coverage counts the three-month verdicts only.
  document.getElementById("scanCoverage").hidden = !main;
  if (main) {
    if (loadRecent.last) {
      drawRecentNote(loadRecent.last);
      drawScanBadge(loadRecent.last);
    }
    return;
  }
  el.recentNote.textContent = "Loading…";
  loadRangeList();
}

async function loadRangeList() {
  const { span, seq } = rangeList;
  if (mainListShown()) return;
  clearTimeout(rangeList.timer);
  let wait = RANGE_LIST_POLL;
  try {
    const payload = await requestJSON("/api/recent?range=" + span);
    if (seq !== rangeList.seq) return;      // the reader picked another range
    const sig = JSON.stringify([payload.checkedAt, payload.rows.length]);
    if (sig !== rangeList.sig) {
      rangeList.sig = sig;
      const grid = document.getElementById("recentRangeGrid");
      grid.textContent = "";
      delete tableRenderers.range;
      if (payload.rows.length) grid.append(drawRecent(payload, "rows", rangeView));
    }
    el.recentNote.textContent = rangeListNote(payload);
    drawScanBadge(payload);
    if (payload.pending) wait = RANGE_LIST_WAIT;
  } catch (err) {
    if (seq !== rangeList.seq) return;
    drawScanBadge(null, true);
    el.recentNote.textContent = "This list is unavailable — " + err.message;
    wait = RANGE_LIST_WAIT;
  }
  rangeList.timer = setTimeout(rangeListDue, wait);
}

function rangeListDue() {
  if (!document.hidden) return loadRangeList();
  document.addEventListener("visibilitychange", rangeListDue, { once: true });
}

drawRangeButtons();
