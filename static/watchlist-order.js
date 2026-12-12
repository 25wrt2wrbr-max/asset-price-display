"use strict";

/* Split out of `watchlist.js` on 2026-12-11; loads right after it. */

/* ---- reordering ----
   The user's order is the list's own order: `state.watch` is the only thing
   persisted, so a drag or a keyboard nudge is just a move within it followed by
   a save and a repaint. Both entries keep their quote, so a reorder never
   re-fetches anything. */

function moveWatch(from, to) {
  if (from === to) return false;
  const n = state.watch.length;
  if (from < 0 || from >= n || to < 0 || to >= n) return false;
  const [item] = state.watch.splice(from, 1);
  state.watch.splice(to, 0, item);
  saveWatch();
  drawWatchList();   // full repaint: row contents are unchanged, only the order
  return true;
}

function reorderWatch(symbol, to) {
  const from = state.watch.findIndex((it) => it.symbol === symbol);
  if (from < 0) return false;
  const moved = moveWatch(from, to);
  if (moved) {
    setStatus(`${symbol} moved to position ${to + 1} of ${state.watch.length}.`);
  }
  return moved;
}

/* Move one row during a live drag, without a full repaint: the row under the
   pointer must stay alive for the rest of the gesture. Returns the new index. */
function shiftWatchRow(list, dragIndex, targetIndex) {
  if (dragIndex === targetIndex) return dragIndex;
  const item = state.watch[dragIndex];
  state.watch.splice(dragIndex, 1);
  state.watch.splice(targetIndex, 0, item);
  const nodes = [...list.children];
  const before = nodes[targetIndex < dragIndex ? targetIndex : targetIndex + 1];
  list.insertBefore(nodes[dragIndex], before || null);
  return targetIndex;
}

/* Where the row goes for a pointer at `clientY`: insert above or below the
   nearest row by which half of it the pointer is in. Read by the dragover
   handler and, while the rail scrolls itself, by the scroll loop -- the row
   under a pointer that is holding still changes as the list moves, and no
   `dragover` fires to say so. */
function dragPlaceAt(clientY) {
  if (dragSymbol === null) return;
  const list = el.watchList;
  const rows = [...list.children];
  const from = state.watch.findIndex((it) => it.symbol === dragSymbol);
  if (from < 0) return endDrag();

  let target = rows.length;
  for (let i = 0; i < rows.length; i++) {
    if (i === from) continue;
    const box = rows[i].getBoundingClientRect();
    const mid = box.top + box.height / 2;
    if (clientY < mid) { target = i; break; }
  }
  if (target > from) target -= 1;            // the dragged row vacates its slot
  shiftWatchRow(list, from, target);
}

/* Pointer drag, native HTML5 flavour, with one wrinkle: a drag has no DOM
   event of its own to listen to, so the handlers live on the grips, which every
   repaint throws away. `dragRepaint` fixes that -- a quote arriving mid-drag
   repaints the list and then re-derives the drag from state, so the gesture
   survives instead of silently dying with its grip.

   The list order is mutated as rows reflow, so there is no separate commit:
   `dragFrom` only remembers where the row started. dragend then either keeps
   the change or puts it back, and "did a drop land on the rail?" is what
   decides -- a drop fires `drop` on the list, a cancelled drag (Escape, or
   releasing outside the window) does not. */
let dragSymbol = null;   // symbol being dragged, null when idle
let dragFrom = -1;       // where it was lifted from, for a cancel
let dragDropped = false; // did the gesture end in a drop on the rail?
let dragPointY = null;   // last pointer y seen during a drag, client px
let dragScrollRaf = 0;   // pending auto-scroll frame, 0 when the loop is idle
let dragScrollAt = 0;    // when the previous frame ran, ms; 0 restarts the clock
let dragScrollAcc = 0;   // fractional px carried to the next frame

function endDrag() {
  dragSymbol = null;
  dragFrom = -1;
  dragDropped = false;
  stopDragScroll();
  el.watchList.classList.remove("is-reordering");
  el.watchList.querySelectorAll(".is-dragging").forEach((li) => li.classList.remove("is-dragging"));
}

/* Called by every drawWatchList(). Re-marks the dragged row in the new DOM,
   or -- if the symbol is gone, e.g. removed mid-drag -- ends the drag. */
function dragRepaint() {
  if (dragSymbol === null) return;
  const index = state.watch.findIndex((it) => it.symbol === dragSymbol);
  const row = el.watchList.children[index];
  if (!row) return endDrag();
  row.classList.add("is-dragging");
  el.watchList.classList.add("is-reordering");
}

function finishDrag() {
  if (dragSymbol === null) return;
  const symbol = dragSymbol;
  const from = dragFrom;
  const dropped = dragDropped;
  endDrag();

  if (!dropped) {
    // Cancelled: rows reflowed live purely as preview, so put the order back.
    const at = state.watch.findIndex((it) => it.symbol === symbol);
    if (at >= 0 && at !== from) {
      const [item] = state.watch.splice(at, 1);
      state.watch.splice(from, 0, item);
      drawWatchList();
      setStatus("Reorder cancelled.");
    }
    return;
  }

  const to = state.watch.findIndex((it) => it.symbol === symbol);
  if (to === from || to < 0) return;       // nothing moved: nothing to say
  saveWatch();
  setStatus(`${symbol} moved to position ${to + 1} of ${state.watch.length}.`);
}

/* ---- dragging a row past the rail's edge scrolls the rail ----

   A drag reports where the pointer is only while it moves, so a row carried to
   the bottom of a long rail would sit there scrolling nothing, waiting for the
   hand to move another pixel -- which is exactly the manual arranging this rail
   has to make easy. The list therefore scrolls on its own clock: while the
   pointer sits inside an edge band, an rAF loop keeps pushing the rail, and each
   push re-places the row through dragPlaceAt, because the row under a pointer
   that is holding still has moved without a `dragover` to announce it. */
const DRAG_SCROLL_EDGE = 56;   // px band at either end that starts the scroll
const DRAG_SCROLL_SLOW = 120;  // px per second on entering the band
const DRAG_SCROLL_FAST = 900;  // px per second at the very edge

function stopDragScroll() {
  if (dragScrollRaf) cancelAnimationFrame(dragScrollRaf);
  dragScrollRaf = 0;
  dragPointY = null;
  dragScrollAt = 0;
  dragScrollAcc = 0;
}

/* The box that actually moves: the rail keeps its own overflow on a wide page,
   while a narrow one stacks the rail into the flow and the page scrolls instead. */
function dragScroller(list) {
  if (list.scrollHeight > list.clientHeight + 1) return list;
  return document.scrollingElement || document.documentElement;
}

function dragScrollStep(now) {
  dragScrollRaf = 0;
  if (dragSymbol === null || dragPointY === null) return;
  const list = el.watchList;

  // The band belongs to the slice of the rail that is on screen: a stacked rail
  // is taller than the window, so its own top and bottom are not the edges to aim at.
  const box = list.getBoundingClientRect();
  const top = Math.max(box.top, 0);
  const bottom = Math.min(box.bottom, window.innerHeight);
  const edge = Math.min(DRAG_SCROLL_EDGE, (bottom - top) / 3);
  if (!(edge > 0)) { dragScrollAt = 0; dragScrollAcc = 0; return; }

  const depth = dragPointY < top + edge
    ? (top + edge - dragPointY) / edge
    : dragPointY > bottom - edge
      ? -(dragPointY - (bottom - edge)) / edge
      : 0;
  if (!depth) { dragScrollAt = 0; dragScrollAcc = 0; return; }

  const scroller = dragScroller(list);
  if (scroller.scrollHeight <= scroller.clientHeight) return;   // nothing hidden

  // Pixels per *second*, not per frame: the same gesture has to travel the same
  // distance on a screen painting at 60 Hz and on one struggling at 25.
  const dt = dragScrollAt ? Math.min(50, now - dragScrollAt) : 16;
  dragScrollAt = now;
  const t = Math.min(1, Math.abs(depth));
  dragScrollAcc += (depth > 0 ? -1 : 1) *
    (DRAG_SCROLL_SLOW + (DRAG_SCROLL_FAST - DRAG_SCROLL_SLOW) * t) * dt / 1000;

  // Scroll whole pixels and carry the remainder, so a slow band cannot round to
  // nothing and stall the loop just inside the edge.
  const step = dragScrollAcc < 0 ? Math.ceil(dragScrollAcc) : Math.floor(dragScrollAcc);
  if (step) {
    const before = scroller.scrollTop;
    scroller.scrollTop = before + step;
    dragScrollAcc -= step;
    if (scroller.scrollTop === before) return;   // already at that end
    dragPlaceAt(dragPointY);
  }
  dragScrollRaf = requestAnimationFrame(dragScrollStep);
}

function startDragScroll() {
  if (dragScrollRaf) return;
  dragScrollRaf = requestAnimationFrame(dragScrollStep);
}

/* Where an up/down button sends a row: the slot of its nearest *shown*
   neighbour, so a group filter never makes a press swap with a hidden row and
   look like it did nothing. -1 when there is no neighbour that way. */
function watchStepTarget(order, shown, symbol, dir) {
  const at = shown.indexOf(symbol);
  if (at < 0) return -1;
  const next = shown[at + (dir < 0 ? -1 : 1)];
  if (next === undefined) return -1;
  return order.indexOf(next);
}

/* The order the rail drew its rows in, read back from the rows themselves. */
function shownWatchSymbols() {
  return [...el.watchList.children].map((li) => li.dataset.symbol).filter(Boolean);
}

function stepWatch(symbol, dir) {
  const order = state.watch.map((it) => it.symbol);
  const to = watchStepTarget(order, shownWatchSymbols(), symbol, dir);
  if (to < 0 || !reorderWatch(symbol, to)) return;
  // The repaint threw the pressed button away; focus its twin on the moved row,
  // or the other arrow when the row has reached an end.
  const row = [...el.watchList.children].find((li) => li.dataset.symbol === symbol);
  if (!row) return;
  const want = row.querySelector(dir < 0 ? ".watch-up" : ".watch-down");
  const other = row.querySelector(dir < 0 ? ".watch-down" : ".watch-up");
  (want && !want.disabled ? want : other || want)?.focus();
}

/* Focus and the DOM order are rebuilt by every repaint, so a keyboard nudge
   restores both by hand: move the row it acted on, then put focus back. */
function nudgeWatch(symbol, step) {
  const from = state.watch.findIndex((it) => it.symbol === symbol);
  if (from < 0) return;
  const to = Math.max(0, Math.min(state.watch.length - 1, from + step));
  if (!reorderWatch(symbol, to)) return;
  const row = el.watchList.children[to];
  const grip = row && row.querySelector(".watch-grip");
  if (grip) grip.focus();
}

function drawWatchList() {
  drawWatchChanges();
  const list = el.watchList;
  // A repaint is not a scroll. Emptying the list to rebuild it drops the
  // container's scrollTop to 0 for the length of that frame, so every quote
  // arriving yanked a long rail back to its first row — and with it undid the
  // reveal of the lit row, which is the whole point of the highlight. The rail's
  // own position is therefore captured here and put back before returning.
  const keepTop = list.scrollTop;
  list.textContent = "";                    // untrusted labels -> no innerHTML
  el.watchCount.textContent = state.watch.length ? `${state.watch.length}` : "";
  const rail = list.closest(".watch");
  if (rail) rail.classList.toggle("is-filled", state.watch.length > 0);

  if (!state.watch.length) {
    const empty = document.createElement("li");
    empty.className = "watch-empty";
    empty.textContent = "Nothing saved yet. Chart a symbol, then press Add to watchlist.";
    list.append(empty);
    el.watchHint.textContent = "";
    const haltEmpty = document.getElementById("haltWatchLine");
    if (haltEmpty) { haltEmpty.hidden = true; haltEmpty.textContent = ""; }
    syncWatchToggle();
    if (typeof drawWatchHeat === "function") drawWatchHeat();
    if (typeof syncTableStars === "function") syncTableStars();
    return;
  }

  el.watchHint.textContent = state.watch.length > 1
    ? "Select a symbol to chart it. Drag or use the arrows to reorder."
    : "Select the symbol to chart it.";

  const haltLine = document.getElementById("haltWatchLine");
  if (haltLine && typeof haltWatchLine === "function") {
    const text = haltWatchLine(state.watch.map((item) => {
      const quote = state.watchQuotes[item.symbol];
      const halt = quote && quote.data && quote.data.halt;
      return halt ? { symbol: item.symbol, halt } : null;
    }).filter(Boolean));
    haltLine.hidden = !text;
    haltLine.textContent = text;
  }

  state.watch.forEach((item) => {
    const quote = state.watchQuotes[item.symbol];
    if (typeof watchItemVisible === "function" && !watchItemVisible(item, quote)) return;
    const active = isWatchActive(item);

    // The row's verdict. `quote.data` is the very payload the chart draws, so
    // this label is the chart's own badge, not a second opinion about the
    // symbol. A missing or unscoreable series shows no pill rather than
    // inventing a neutral one -- a missing fetch is not a verdict.
    const trend = quote && quote.data && quote.data.trend ? quote.data.trend : null;
    const verdict = trend && TREND_WORD[trend.label] ? trend.label : null;
    const verdictScore = verdict && Number.isFinite(trend.score)
      ? ` (score ${trend.score >= 0 ? "+" : "−"}${Math.abs(trend.score).toFixed(2)})`
      : "";
    // A neutral window inside one side's hold band says so, in the chart's own
    // terms: `trend.lean` is the classifier's own field, not a second reading.
    // Its label stays Neutral — a lean is not a verdict, so the tag it draws
    // says "leaning", never "Bullish".
    const lean = verdict === "neutral" && TREND_WORD[trend.lean] ? trend.lean : null;
    // A row whose series the source has stopped printing carries no verdict and
    // no odds either (the chart's payload says so, `staleDays`), and the row
    // says the date rather than letting an old price pass for today's. It is the
    // same rule that kept ATKR off the leaning table.
    const staleDays = quote && quote.data && Number.isFinite(quote.data.staleDays)
      ? quote.data.staleDays : null;

    // The chart's own 0-1 odds for the next three months, from the same payload
    // the chart prints. A yield, a futures contract whose chart supports no
    // estimate, or a row still loading has none, and then the line is left out
    // rather than filled with a default: a missing number is missing.
    const odds = quote && quote.data ? quote.data.profitProbability : null;
    const oddsP = odds && Number.isFinite(odds.probability) ? odds.probability : null;

    const li = document.createElement("li");
    li.className = "watch-item" + (active ? " is-active" : "");
    li.dataset.symbol = item.symbol;

    const pick = document.createElement("button");
    pick.type = "button";
    pick.className = "watch-pick";
    pick.setAttribute("aria-label",
      `Chart ${item.name} (${item.symbol})` +
      (verdict ? `, trend ${TREND_WORD[verdict]}` : "") +
      (lean ? `, leaning ${lean}` : "") +
      (staleDays === null ? ""
        : `, no verdict: the newest bar is ${staleDays} days old`) +
      (oddsP === null ? "" : `, three-month profit odds ${oddsP.toFixed(2)}`));
    if (active) pick.setAttribute("aria-current", "true");

    const top = document.createElement("span");
    top.className = "watch-top";
    const id = document.createElement("span");
    id.className = "watch-id";
    const sym = document.createElement("span");
    sym.className = "watch-sym";
    sym.textContent = item.symbol;
    const context = document.createElement("span");
    context.className = "watch-context";
    const since = watchSinceText(item, quote && quote.data);
    if (since) {
      const chip = document.createElement("span");
      chip.className = "glance-pill";
      chip.textContent = since;
      chip.title = "Added " + new Date(item.addedAt).toLocaleDateString() +
        (item.addedPrice ? " · Starting price " + item.addedPrice : " · Starting price unavailable");
      context.append(chip);
    }
    if (typeof appendFlagDot === "function") appendFlagDot(id, item.symbol);
    if (quote && quote.data && typeof appendFreshnessChip === "function") {
      appendFreshnessChip(id, quote.data, item.symbol);
    } else if (quote && quote.error && typeof appendFreshnessChip === "function") {
      const chip = document.createElement("span");
      chip.className = "fresh-chip kind-offline";
      chip.textContent = "offline";
      chip.title = quote.error;
      id.append(chip);
    }
    const metaNote = typeof getWatchMeta === "function" ? getWatchMeta(item.symbol).note : "";
    if (metaNote) {
      const tip = document.createElement("span");
      tip.className = "watch-note-mark";
      tip.textContent = "✎";
      tip.title = metaNote;
      id.append(tip);
    }
    const tagPhrase = watchTagPhrase(trend);
    if (tagPhrase && tagPhrase.kind === "lean") {
      // The lean replaces the plain Neutral tag rather than sitting beside it.
      // "leaning bullish" already implies the verdict is Neutral, and the second
      // pill cost the symbol 55px -- at a 340px rail that read "US…" for
      // `USDPHP=X`. The tooltip and the accessible name still say Neutral out
      // loud, so nothing is hidden, only shortened.
      const leanTag = document.createElement("span");
      leanTag.className = "watch-trend leaning " + tagPhrase.lean;
      leanTag.textContent = tagPhrase.text;
      leanTag.title = tagPhrase.title;
      id.append(leanTag);
    } else if (verdict) {
      const tag = document.createElement("span");
      tag.className = "watch-trend " + verdict;
      tag.textContent = TREND_WORD[verdict];
      tag.title = `${SPAN_WORDS[RANGE] || "Window"} trend${verdictScore}: the same ` +
        `classifier the chart's badge uses, scored on the same bars.`;
      id.append(tag);
    }

    const price = document.createElement("span");
    price.className = "watch-price";
    if (quote && quote.data) {
      price.textContent = formatPrice(quote.price, quote.data);
      // A disk fallback's price is true of `fetchedAt`, not of now; the row
      // keeps its single-line shape and puts the date where hovering finds it.
      if (quote.data.cached && quote.data.fetchedAt) {
        price.title = "Last retrieved " + retrievedAt(quote.data.fetchedAt);
      } else if (staleDays !== null) {
        // The source stopped printing: the price on this row is that last bar's
        // close, and the tooltip carries the date the same way a disk copy's
        // does -- the row keeps its shape, the fact is one hover away.
        price.title = `Newest bar is from ${quote.data.staleBar || "the last print"} — ` +
          `${staleDays === 1 ? "1 day" : staleDays + " days"} old. The source has ` +
          `not printed since, so this row has no verdict and no odds.`;
      }
    } else if (quote && quote.loading) {
      price.textContent = "…";
    } else {
      price.textContent = "";               // error -> the sub-line carries it
    }
    top.append(sym, price);
    if (typeof appendBoardLotPill === "function") appendBoardLotPill(context, quote?.data, quote?.price);

    const sub = document.createElement("span");
    sub.className = "watch-sub";
    const name = document.createElement("span");
    name.className = "watch-name";
    name.textContent = item.name;
    const rowHalt = quote && quote.data && quote.data.halt;
    if (rowHalt && rowHalt.action) {
      const h = document.createElement("span");
      h.className = "halt-tag";
      h.textContent = rowHalt.action === "Suspension" ? "Suspended" : "Halted";
      h.title = (typeof haltPhrase === "function" ? haltPhrase(rowHalt) : rowHalt.action)
        + " (via PSE Edge).";
      id.append(h);
    }
    if (typeof quotationNote === "function") {
      const qn = quotationNote(item.symbol);
      if (qn) {
        const qSpan = document.createElement("span");
        qSpan.className = "watch-foreign";
        qSpan.textContent = qn.text;
        qSpan.title = qn.title;
        name.append(document.createTextNode(" · "), qSpan);
      }
    }

    const chg = document.createElement("span");
    if (quote && quote.data && Number.isFinite(quote.pct)) {
      const up = quote.up;
      chg.className = "watch-chg " + (up ? "up" : "down");
      // The tooltip says which move this is and which bar it starts from: a
      // bare "-9.34%" beside a price reads as today's move until told otherwise.
      chg.setAttribute("title", quote.moveTitle || "Change over the charted window");
      // Glyph carries the direction, so this never depends on color alone.
      chg.textContent =
        `${up ? "▲" : "▼"} ${up ? "+" : "−"}${Math.abs(quote.pct).toFixed(2)}%`;
    } else if (quote && quote.error) {
      chg.className = "watch-chg";
      chg.textContent = "unavailable";
      chg.title = quote.error;
    } else {
      chg.className = "watch-chg";
      chg.textContent = "";
    }
    const right = document.createElement("span");
    right.className = "watch-right";
    const spark = quote && quote.data ? watchSparkline(quote.data.points, quote.up) : null;
    if (spark) right.append(spark);
    right.append(chg);
    // PSE liquidity: 5-day peso turnover from this chart's own bars.
    if (quote && quote.data && typeof watchTurnover === "function") {
      const turn = watchTurnover(quote.data, 5);
      if (Number.isFinite(turn)) {
        const liq = document.createElement("span");
        liq.className = "watch-liq";
        liq.textContent = typeof compact === "function" ? compact(turn, "PHP") : String(Math.round(turn));
        liq.title = "Average close × volume over the last five bars with volume on this chart (pesos). Liquidity context only.";
        const warn = typeof thinBookWarn === "function" ? thinBookWarn(turn) : null;
        if (warn) {
          liq.classList.add("thin-book-warn");
          liq.textContent += " · thin";
          liq.title = warn.title;
        }
        context.append(liq);
      }
    }
    // Against-market chip when a benchmark reading is already memoised.
    if (quote && quote.data && typeof againstMarketLine === "function"
        && typeof benchmarkFor === "function") {
      const pick = benchmarkFor(quote.data);
      const memo = pick && typeof benchMemo !== "undefined" ? benchMemo.get(pick.symbol) : null;
      if (pick && memo && memo.data) {
        const line = againstMarketLine(quote.data, memo.data, pick);
        if (line) {
          const vs = document.createElement("span");
          vs.className = "watch-vs-market " + (line.label || "");
          vs.textContent = line.text;
          vs.title = `Vs ${pick.name} over shared days — context only, not this row's label.`;
          context.append(vs);
        }
      }
    }
    // UITF peer drift / ladder among watched funds in the same category.
    if (quote && quote.data && typeof fundPeerDrift === "function") {
      const drift = fundPeerDrift(item.symbol, state.watch, state.watchQuotes);
      if (drift) {
        const peer = document.createElement("span");
        peer.className = "watch-peer " + drift.kind;
        peer.textContent = drift.kind === "top" ? "↑ peers" : "↓ peers";
        peer.title = `${drift.text} among ${drift.peers} watched funds in ${drift.category}. Rank of past 1M moves only.`;
        context.append(peer);
      }
    }
    if (quote && quote.data && typeof fundPeerLadder === "function") {
      const ladder = fundPeerLadder(item.symbol, state.watch, state.watchQuotes);
      if (ladder && ladder.rank > 0) {
        const lad = document.createElement("span");
        lad.className = "watch-peer-ladder";
        lad.textContent = `#${ladder.rank}/${ladder.peers.length}`;
        lad.title = ladder.peers.map((p, i) =>
          `${i + 1}. ${p.symbol.split(":").pop()} ${p.pct >= 0 ? "+" : "−"}${Math.abs(p.pct).toFixed(1)}%`
        ).join(" · ") + ` · ${ladder.category} (1M moves among watched peers)`;
        context.append(lad);
      }
    }
    sub.append(name, right);

    pick.append(top, sub);
    if (id.childElementCount) pick.append(id);
    if (context.childElementCount) pick.append(context);

    // The week and the month inside the same window, one footnote line, each
    // figure with its own sign so it never depends on colour alone. The
    // distance from the window's high and low rides in the tooltip.
    const periods = quote && quote.data ? periodChanges(quote.data.points) : null;
    if (periods && periods.periods.some((p) => p.pct !== null)) {
      const line = document.createElement("span");
      line.className = "watch-periods";
      for (const p of periods.periods) {
        if (p.pct === null) continue;
        const part = document.createElement("span");
        const label = document.createElement("span");
        label.textContent = p.name;
        const val = document.createElement("span");
        val.className = "watch-period-val " + (p.pct >= 0 ? "up" : "down");
        val.textContent = signedPct(p.pct);
        part.append(label, " ", val);
        line.append(part);
      }
      const tips = ["Change from the last close at least 7 / 30 days before the newest"];
      if (Number.isFinite(periods.fromHigh) && Number.isFinite(periods.fromLow)) {
        tips.push(`${Math.abs(periods.fromHigh).toFixed(1)}% below the 3-month high, `
          + `${periods.fromLow.toFixed(1)}% above the 3-month low`);
        const off = document.createElement("span");
        off.textContent = periods.fromHigh === 0 ? "at high"
          : periods.fromLow === 0 ? "at low"
          : `${Math.abs(periods.fromHigh).toFixed(1)}% off high`;
        line.append(off);
      }
      line.title = tips.join(". ") + ".";
      pick.append(line);
    }

    // Below the name and the window's move, because it is a different kind of
    // claim: the move is what the last three months did, this is a model's odds
    // about the next three. Same figure, same tooltip and same above/below 0.5
    // colour as the stat-line under the price.
    if (oddsP !== null) {
      const oddsLine = document.createElement("span");
      oddsLine.className = "watch-odds";
      oddsLine.title = profitOddsClaim(odds);
      const oddsLabel = document.createElement("span");
      oddsLabel.textContent = "3-mo chance";
      const oddsVal = document.createElement("span");
      oddsVal.className = "watch-odds-val " + (oddsP >= 0.5 ? "above" : "below");
      oddsVal.textContent = oddsP.toFixed(2);
      oddsLine.append(oddsLabel, oddsVal);
      pick.append(oddsLine);
    }
    pick.dataset.chart = item.symbol;
    pick.addEventListener("click", () => loadChart(item.symbol));

    // The grip is the only draggable part, so the rest of the row keeps its
    // click-to-chart. Arrow keys on a focused grip move the row instead.
    const grip = document.createElement("button");
    grip.type = "button";
    grip.className = "watch-grip";
    grip.textContent = "⠿";
    grip.draggable = true;
    grip.title = "Drag to reorder";
    grip.setAttribute("aria-label",
      `Reorder ${item.symbol}. Drag, or press arrow up or down to move it.`);
    grip.addEventListener("dragstart", (ev) => {
      dragSymbol = item.symbol;
      dragFrom = state.watch.findIndex((it) => it.symbol === item.symbol);
      ev.dataTransfer.effectAllowed = "move";
      // Some browsers cancel a drag that carries no payload.
      ev.dataTransfer.setData("text/plain", item.symbol);
      li.classList.add("is-dragging");
      list.classList.add("is-reordering");
    });
    grip.addEventListener("dragend", finishDrag);
    grip.addEventListener("keydown", (ev) => {
      let step = 0;
      if (ev.key === "ArrowUp") step = -1;
      else if (ev.key === "ArrowDown") step = 1;
      else if (ev.key === "Home") step = -state.watch.length;   // clamped to 0
      else if (ev.key === "End") step = state.watch.length;     // clamped to last
      else return;
      ev.preventDefault();   // else the rail scrolls instead of the row moving
      nudgeWatch(item.symbol, step);
    });

    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "remove-btn";
    remove.textContent = "×";
    remove.setAttribute("aria-label", `Remove ${item.symbol} from watchlist`);
    remove.addEventListener("click", (ev) => {
      ev.stopPropagation();
      removeFromWatch(item.symbol);
      setStatus(`Removed ${item.symbol} from the watchlist.`);
    });

    // Up/down buttons: one press moves the row one place. Ends are set after
    // the loop, once the drawn order is known.
    const steps = document.createElement("span");
    steps.className = "watch-steps";
    for (const [cls, glyph, dir, word] of [["watch-up", "▲", -1, "up"], ["watch-down", "▼", 1, "down"]]) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "watch-step " + cls;
      b.textContent = glyph;
      b.title = `Move ${word}`;
      b.setAttribute("aria-label", `Move ${item.symbol} ${word}`);
      b.addEventListener("click", (ev) => { ev.stopPropagation(); stepWatch(item.symbol, dir); });
      steps.append(b);
    }

    li.append(grip, steps, pick, remove);
    list.append(li);
  });

  // The first shown row cannot go up, the last cannot go down.
  const drawn = [...list.querySelectorAll(":scope > .watch-item")];
  drawn.forEach((li, i) => {
    const up = li.querySelector(".watch-up");
    const down = li.querySelector(".watch-down");
    if (up) up.disabled = i === 0;
    if (down) down.disabled = i === drawn.length - 1;
  });

  if (!list.children.length && state.watch.length) {
    const empty = document.createElement("li");
    empty.className = "watch-empty";
    empty.textContent = watchInboxMode && watchInboxMode()
      ? "No watched name has a pullback, volume spike, or window extreme right now."
      : "No rows match this group filter.";
    list.append(empty);
  }

  syncWatchToggle();
  dragRepaint();   // a drag outlives the rows it started on
  list.scrollTop = keepTop;   // the rail keeps the place the reader left it in
  if (typeof drawWatchHeat === "function") drawWatchHeat();
  if (typeof drawMovers === "function") drawMovers();
  if (typeof syncTableStars === "function") syncTableStars();
  if (typeof deskOnWatchDrawn === "function") deskOnWatchDrawn();
}

/* The charted asset is the only thing the toggle can add, so it mirrors
   state.data — there is no typed text to mistype. Called at the end of
   drawWatchList, which every mutation repaints through. */
function syncWatchToggle() {
  const btn = el.watchToggle;
  const d = state.data;
  btn.hidden = !d;
  if (!d) return;
  const on = isWatched(d.symbol);
  btn.setAttribute("aria-pressed", on ? "true" : "false");
  el.watchGlyph.textContent = on ? "\u2605" : "\u2606";
  el.watchToggleLabel.textContent = on ? "On watchlist" : "Add to watchlist";
}
