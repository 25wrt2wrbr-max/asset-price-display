"use strict";

/* Split out of `tables.js` on 2026-12-11; loads right after it. */

/* ------------------------------------------------------------------ *
 * Leaning bullish -- not confirmed
 *
 * The near-misses of the same sweep: assets whose own chart reads Neutral
 * but whose window sits inside the band that keeps a bullish label
 * (score >= 0.15, drift t >= 1.0) without meeting the bar that earns one
 * (score >= 0.25, t >= 1.96). Same classifier, same window; ordered by how
 * much of that bar is met. No date: a label was never given, so there is
 * no run to date.
 * ------------------------------------------------------------------ */
function drawLeaning(payload) {
  const rows = payload.leaning || [];
  const card = document.createElement("div");
  card.className = "card";
  const head = document.createElement("div");
  head.className = "card-head";
  const title = document.createElement("h3");
  title.textContent = "Neutral on the chart, leaning bullish";
  const sub = document.createElement("span");
  sub.className = "card-sub";
  // The row count is every market. The subtitle names the filter that decides
  // whether a name is on this list at all (`onset.steady_lean`); the note under
  // the table spells out the rule and the Ondo shelf, so this stays short.
  sub.textContent = `${rows.length} row${rows.length === 1 ? "" : "s"} · steady leans only`;
  head.append(title, sub);
  card.append(head);

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  for (const heading of ["Market", "Asset", "% toward bullish", "Signal strength", "How clear the move is",
                         "Price", "Volume (5-day avg., ₱)"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = heading;
    if (heading === "Run") th.title = "How many trading days the current trend has lasted";
    if (heading === "Volume (5-day avg., ₱)") {
      th.title = "Average trading volume over the last five finished sessions, in Philippine pesos";
    }
    hrow.append(th);
  }
  thead.append(hrow);
  table.append(thead);

  const tbody = document.createElement("tbody");
  const built = rows.map((row, index) => {
    const tr = document.createElement("tr");
    tr.append(cell(row.market || "—", "market"));

    const label = document.createElement("td");
    const starBtn = makeRowStar(row);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tick-btn";
    button.textContent = row.ticker || row.symbol;
    const name = document.createElement("span");
    name.className = "tick-sub";
    name.textContent = row.note ? `${row.name || ""} (${row.note})` : (row.name || "");
    if (starBtn) label.append(starBtn);
    label.append(button, name);
    if (row.halt && row.halt.action) {
      const h = document.createElement("span");
      h.className = "halt-tag";
      h.textContent = row.halt.action === "Suspension" ? "Suspended" : "Halted";
      h.title = (typeof haltPhrase === "function" ? haltPhrase(row.halt) : row.halt.action) + " (via PSE Edge).";
      label.append(h);
    }
    tr.append(label);

    const pct = Number.isFinite(row.progress) ? Math.round(row.progress * 100) : null;
    const meter = document.createElement("td");
    meter.className = "meter-cell";
    const wrap = document.createElement("span");
    wrap.className = "meter";
    const bar = document.createElement("span");
    bar.className = "meter-bar";
    const fill = document.createElement("span");
    fill.className = "meter-fill";
    fill.style.width = `${Math.min(100, Math.max(0, pct || 0))}%`;
    bar.append(fill);
    const num = document.createElement("span");
    num.className = "num";
    num.textContent = pct === null ? "—" : `${pct}%`;
    wrap.append(bar, num);
    meter.append(wrap);
    const held = Number.isFinite(row.held) && Number.isFinite(row.holdBars)
      ? ` Steady: the same reading held on ${row.held} of the last ${row.holdBars} sessions.`
      : "";
    meter.title = "Share of the bullish entry bar met: score 0.25 and drift t 1.96 "
                + "both reached is 100%. Not a probability." + held;
    tr.append(meter);

    const score = Number.isFinite(row.score)
      ? (row.score >= 0 ? "+" : "−") + Math.abs(row.score).toFixed(3) : "—";
    tr.append(cell(score, "num"));
    const t = Number.isFinite(row.significance)
      ? (row.significance >= 0 ? "+" : "−") + Math.abs(row.significance).toFixed(2) : "—";
    tr.append(cell(t, "num"));
    // The window's shape beside its price. A leaning row has no move column,
    // so the line is coloured by its own first and last close; a yield's is
    // left uncoloured, as on the other tables.
    const priceCell = cell(recentPrice(row.price, row.currency, row.priceHint));
    const closes = Array.isArray(row.spark) ? row.spark : [];
    const spark = sparkline(closes, row.currency === "%" || closes.length < 2 ? null
      : closes[closes.length - 1] >= closes[0], 44);
    if (spark) {
      spark.classList.add("recent-spark");
      priceCell.prepend(spark);
    }
    tr.append(priceCell);
    if (typeof appendBoardLotPill === "function") appendBoardLotPill(priceCell, row);

    const vol = document.createElement("td");
    vol.className = "vol";
    vol.textContent = Number.isFinite(row.turnoverPhp) ? compact(row.turnoverPhp, "PHP") : "—";
    if (Number.isFinite(row.turnoverPhp)) {
      vol.title = "Average per day over the last 5 finished sessions";
    }
    tr.append(vol);

    if (row.chartable && row.chartSymbol) {
      tr.dataset.chart = row.chartSymbol;
      tr.addEventListener("click", () => {
        const scan = loadRecent.last || payload;
        loadChart(row.chartSymbol, { scanCall: { label: "neutral", at: scan.checkedAt || scan.fetchedAt } });
      });
    } else {
      tr.classList.add("no-chart");
    }
    return { row, tr, index };
  });
  table.append(tbody);

  const view = leaningView;
  const markets = [...new Set(rows.map((r) => r.market || ""))].sort();
  if (view.market && !markets.includes(view.market)) view.market = "";

  const controls = document.createElement("div");
  controls.className = "table-controls";
  const marketLabel = document.createElement("label");
  marketLabel.textContent = "Market ";
  const select = document.createElement("select");
  select.append(new Option(`All markets (${rows.length})`, ""));
  for (const m of markets) {
    const n = rows.filter((r) => (r.market || "") === m).length;
    select.append(new Option(`${m || "—"} (${n})`, m));
  }
  select.value = view.market;
  marketLabel.append(select);
  const searchLabel = document.createElement("label");
  searchLabel.textContent = "Find ";
  const search = document.createElement("input");
  search.type = "search";
  search.placeholder = "ticker or name";
  search.value = view.text;
  search.setAttribute("autocomplete", "off");
  searchLabel.append(search);
  const watchedLabel = document.createElement("label");
  watchedLabel.className = "check-filter";
  const watchedCheck = document.createElement("input");
  watchedCheck.type = "checkbox";
  watchedCheck.checked = Boolean(view.watchedOnly);
  watchedLabel.append(watchedCheck, "Watched only");
  const reset = document.createElement("button");
  reset.type = "button";
  reset.className = "ghost";
  reset.textContent = "Reset";
  const csvBtn = document.createElement("button");
  csvBtn.type = "button";
  csvBtn.className = "ghost";
  csvBtn.textContent = "Download CSV";
  const count = document.createElement("span");
  count.className = "view-count";
  count.setAttribute("role", "status");
  controls.append(marketLabel, searchLabel, watchedLabel, reset, csvBtn, count);

  const SORTS = {
    Market: ["market", 1, (r) => r.market || ""],
    Asset: ["asset", 1, (r) => (r.ticker || r.symbol || "").toUpperCase()],
    "% toward bullish": ["progress", -1, (r) => r.progress],
    "Signal strength": ["score", -1, (r) => r.score],
    "How clear the move is": ["significance", -1, (r) => r.significance],
    "Volume (5-day avg., ₱)": ["volume", -1, (r) => r.turnoverPhp],
  };
  const heads = [...hrow.children];
  heads.forEach((th) => {
    const spec = SORTS[th.textContent];
    if (!spec) return;
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "sort-btn";
    btn.textContent = th.textContent;
    btn.addEventListener("click", () => {
      if (view.key === spec[0]) view.dir = -view.dir;
      else { view.key = spec[0]; view.dir = spec[1]; }
      render();
    });
    th.textContent = "";
    th.append(btn);
    th.dataset.sort = spec[0];
  });

  let lastShown = [];
  function render() {
    const text = view.text.trim().toLowerCase();
    let shown = built.filter(({ row }) =>
      (!view.market || (row.market || "") === view.market) &&
      (!view.watchedOnly || (typeof isWatched === "function" &&
        (isWatched(row.chartSymbol) || isWatched(row.symbol)))) &&
      (!text || [row.ticker, row.symbol, row.name].some(
        (v) => String(v || "").toLowerCase().includes(text))));
    const spec = Object.values(SORTS).find((s) => s[0] === view.key);
    if (spec) {
      const get = spec[2];
      shown = shown.slice().sort((a, b) => {
        const x = get(a.row), y = get(b.row);
        const xMissing = x === null || x === undefined || Number.isNaN(x);
        const yMissing = y === null || y === undefined || Number.isNaN(y);
        if (xMissing || yMissing) return xMissing - yMissing;
        const c = typeof x === "string" ? x.localeCompare(y) : x - y;
        return (c * view.dir) || (a.index - b.index);
      });
    } else {
      shown = shown.slice().sort((a, b) => a.index - b.index);
    }
    lastShown = shown;
    tbody.textContent = "";
    shown.forEach(({ tr }) => tbody.append(tr));
    heads.forEach((th) => {
      if (!th.dataset.sort) return;
      const on = th.dataset.sort === view.key;
      th.setAttribute("aria-sort", on ? (view.dir > 0 ? "ascending" : "descending") : "none");
      th.firstChild.textContent = th.firstChild.textContent.replace(/ [▲▼]$/, "") +
        (on ? (view.dir > 0 ? " ▲" : " ▼") : "");
    });
    count.textContent = shown.length === built.length
      ? `${built.length} rows` : `Showing ${shown.length} of ${built.length} rows`;
    reset.hidden = !(view.key || view.market || view.text || view.watchedOnly);
    csvBtn.disabled = !shown.length;
  }
  select.addEventListener("change", () => { view.market = select.value; render(); });
  let typing = 0;  // wait for a pause in typing: each render re-sorts every row
  search.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(() => { view.text = search.value; render(); }, 150);
  });
  watchedCheck.addEventListener("change", () => { view.watchedOnly = watchedCheck.checked; render(); });
  reset.addEventListener("click", () => {
    view.market = ""; view.text = ""; view.watchedOnly = false; view.key = null; view.dir = 1;
    select.value = ""; search.value = ""; watchedCheck.checked = false;
    render();
  });
  tableViews.leaning = view;
  tableRenderers.leaning = render;
  csvBtn.addEventListener("click", () => {
    const headers = [
      "Market", "Ticker", "Symbol", "Name", "Toward bullish (%)",
      "Signal strength", "How clear the move is", "Price", "Currency", "5-day avg. trading volume (PHP)",
    ];
    const dataRows = lastShown.map(({ row }) => [
      row.market || "",
      row.ticker || row.symbol || "",
      row.symbol || "",
      row.name || "",
      Number.isFinite(row.progress) ? Math.round(row.progress * 100) : "",
      Number.isFinite(row.score) ? Number(row.score.toFixed(4)) : "",
      Number.isFinite(row.significance) ? Number(row.significance.toFixed(2)) : "",
      Number.isFinite(row.price) ? row.price : "",
      row.currency || "",
      Number.isFinite(row.turnoverPhp) ? Math.round(row.turnoverPhp) : "",
    ]);
    downloadCsv("leaning-bullish.csv", headers, dataRows);
  });
  render();

  const tw = document.createElement("div");
  tw.className = "table-wrap";
  tw.append(table);
  card.append(controls, tw);
  return card;
}

function drawLeaningNote(payload) {
  if (!Array.isArray(payload.leaning) || (payload.pending && !payload.leaning.length)) {
    el.leaningNote.textContent = "Scanning — fills in when the next sweep finishes";
    return;
  }
  const n = (payload.leaning || []).length;
  const shelf = payload.ondoShelf;
  // What the Philippine sweep looked at, built server-side (`recent.ph_scan_line`)
  // so this note and the one above it print the same words about the same scan.
  // Absent on a table read from an older copy; the note simply says less then.
  const scan = payload.phScan ? " " + payload.phScan + "." : "";
  // The peso-volume floor covers Philippine stocks on this list too, so a name
  // missing here for volume is counted and named, not silently absent.
  const hiddenPh = payload.stats && payload.stats.Philippines && payload.stats.Philippines.hidden;
  const floor = hiddenPh
    ? " " + hiddenPh + " Philippine name" + (hiddenPh === 1 ? "" : "s") +
      " below ₱1,000,000 traded volume " + (hiddenPh === 1 ? "is" : "are") +
      " left out of this list and the tables above."
    : "";
  const shown = shelf
    ? " Only assets listed at app.ondo.finance are shown — a United States row needs an Ondo token, " +
      "and the funds are not on that shelf. Shelf read " +
      new Date(shelf.fetchedAt * 1000).toLocaleString() + "."
    : " The app.ondo.finance list could not be read, so nothing was filtered out of this list.";
  el.leaningNote.textContent =
    `${n} assets whose own chart reads Neutral but sit in the band that keeps a bullish label ` +
    "(score ≥ 0.15, drift t ≥ 1.0) without meeting the bar that earns one (score ≥ 0.25, t ≥ 1.96). " +
    "Only steady leans are listed: the drift has to clear 1.15, not just the 1.00 line, and the same " +
    "reading has to have held on at least 4 of the last 5 sessions — a name that flickers in and out of " +
    "the band is left out until it settles. Its own chart still shows the lean either way, so a name " +
    "missing here is not a name that changed. " +
    "Closest to Bullish first. Measured on saved history: about 1 in 4 of these became Bullish within " +
    "the next ~20 bars. Not a buy signal." + scan + floor + shown;
}

function drawBearishNote(payload) {
  if (payload.pending && !(payload.bearish && payload.bearish.length)) {
    el.bearishNote.textContent = "Scanning — this table fills in when the first sweep finishes";
    return;
  }
  if (!Array.isArray(payload.bearish)) {
    el.bearishNote.textContent = "This sweep did not record a bearish list.";
    return;
  }
  const n = payload.bearish.length;
  let when = "";
  if (payload.cached && payload.fetchedAt) {
    when = "Swept " + retrievedAt(payload.fetchedAt) + " — source offline · ";
  } else if (payload.checkedAt) {
    when = "Swept " + new Date(payload.checkedAt * 1000).toLocaleTimeString() + " · ";
  }
  const ph = payload.phBearish
    ? ""
    : " Philippine names join this list on the next Philippine sweep.";
  el.bearishNote.textContent =
    when + n + " bearish, from the same sweep as the table above. " +
    "A rising bond yield is not listed. Money-market and short-term funds are not listed." +
    ph;
}

function swingPriceCell(pair, row) {
  if (!Array.isArray(pair) || pair.length !== 2 || !pair.every(Number.isFinite)) {
    return cell("—");
  }
  let prices = pair.map((price) => recentPrice(price, row.currency, row.priceHint));
  if (prices[0] === prices[1] && pair[0] !== pair[1]) {
    prices = pair.map((price) => recentPrice(price, row.currency, 8));
  }
  const td = cell(prices.join(" → "));
  td.title = `Previous: ${pair[0]} · Latest: ${pair[1]}`;
  return td;
}

let interestingNewestFirst = true;

function drawInteresting(rows) {
  const card = document.createElement("div");
  card.className = "card";
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  const tbody = document.createElement("tbody");
  const dateSort = document.createElement("button");
  dateSort.type = "button";
  dateSort.className = "sort-btn";
  dateSort.title = "Date the pattern first met the rules on completed daily bars. Click to reverse the order.";
  function sortByPatternDate() {
    const direction = interestingNewestFirst ? "descending" : "ascending";
    dateSort.textContent = `Pattern date ${interestingNewestFirst ? "↓" : "↑"}`;
    dateSort.parentElement.setAttribute("aria-sort", direction);
    const sorted = Array.from(tbody.rows).sort((a, b) => {
      const left = a.dataset.patternDate;
      const right = b.dataset.patternDate;
      if (!left || !right) return Number(!left) - Number(!right);
      return interestingNewestFirst ? right.localeCompare(left) : left.localeCompare(right);
    });
    tbody.append(...sorted);
  }
  dateSort.addEventListener("click", () => {
    interestingNewestFirst = !interestingNewestFirst;
    sortByPatternDate();
  });
  for (const heading of ["Market", "Asset", "Trend (3 months)", "Pattern date", "Higher highs", "Higher lows"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = heading;
    if (heading === "Asset") th.className = "pin-name";
    if (heading === "Pattern date") th.replaceChildren(dateSort);
    if (heading.startsWith("Higher")) th.title = "Previous level → latest level";
    hrow.append(th);
  }
  thead.append(hrow);
  for (const row of rows) {
    const tr = document.createElement("tr");
    tr.dataset.patternDate = row.patternSince || "";
    const asset = cell("", "pin-name");
    const symbol = row.chartSymbol || row.symbol;
    const chartable = Boolean(symbol && row.chartable !== false);
    const ticker = document.createElement(chartable ? "button" : "span");
    if (chartable) {
      ticker.type = "button";
      ticker.className = "tick-btn";
      tr.dataset.chart = symbol;
      tr.addEventListener("click", () => loadChart(symbol));
    } else {
      tr.classList.add("no-chart");
    }
    ticker.textContent = row.ticker || row.symbol || symbol || "—";
    if (row.source) ticker.title = `Swing prices from ${row.source}`;
    const name = document.createElement("span");
    name.className = "tick-sub";
    name.textContent = row.name || "";
    const star = makeRowStar(row);
    if (star) asset.append(star);
    asset.append(ticker, name);

    const phrase = rowDirectionPhrase(row);
    const trend = cell(row.direction ? phrase.text.trim() : "—",
      `dir ${row.direction || "neutral"}`);
    const lean = row.direction === "neutral"
      ? watchTagPhrase({ label: row.direction, lean: row.lean, progress: row.progress }) : null;
    const detail = phrase.pull || (lean && lean.kind === "lean" ? lean.text : "");
    if (detail) {
      const tag = document.createElement("span");
      tag.className = "pull";
      tag.textContent = detail;
      if (lean?.title) tag.title = lean.title;
      trend.append(tag);
    }

    const date = cell(row.patternSince || "—", "since");
    if (row.patternStage === "Breakout") {
      const stage = document.createElement("span");
      stage.className = "tick-sub";
      stage.textContent = "Breakout";
      date.append(stage);
    }
    date.title = row.patternBasis || "";
    tr.append(cell(row.market || "—", "market"), asset, trend, date,
      swingPriceCell(row.swingHigh, row), swingPriceCell(row.swingLow, row));
    tbody.append(tr);
  }
  sortByPatternDate();
  table.append(thead, tbody);
  wrap.append(table);
  card.append(wrap);
  return card;
}

function updateInteresting(payload) {
  const rows = Array.isArray(payload.interesting) ? payload.interesting : null;
  const sig = JSON.stringify((rows || []).map((row) => [
    row.market, row.symbol, row.chartSymbol, row.chartable, row.ticker, row.name,
    row.direction, row.note, row.pullback, row.lean, row.progress, row.patternSince,
    row.swingHigh, row.swingLow, row.currency, row.priceHint, row.source,
    row.patternStage, row.patternBasis,
  ]));
  if (sig !== updateInteresting.sig) {
    el.interestingGrid.replaceChildren(...(rows?.length ? [drawInteresting(rows)] : []));
    updateInteresting.sig = sig;
  }
  let note;
  if (!rows && (payload.pending || loadRecent.retry)) {
    note = payload.error || payload.staleError ? "Scan failed. Waiting for fresh data…" : "Scanning…";
  } else if (!rows) {
    note = "Pattern results are unavailable in this scan.";
  } else if (!rows.length) {
    note = "No matching patterns in this scan.";
  } else {
    note = `${rows.length} ${rows.length === 1 ? "match" : "matches"}`;
  }
  if (rows && (payload.cached || payload.staleError)) note += " · Previous scan";
  if (rows && payload.interestingUnavailable?.length) {
    note += ` · No scan for ${payload.interestingUnavailable.join(", ")}`;
  }
  el.interestingNote.textContent = note;
}

/* ------------------------------------------------------------------ *
 * Philippine market by sector
 *
 * Eight fixed rows: the PSEi, All Shares and the six sector indexes. Each row
 * carries its chart's own points and trend (`sectors.py`), so the label, the
 * moves and the high/low tag are read with the chart's own functions and a
 * click opens the same series.
 * ------------------------------------------------------------------ */
function sectorMove(from, to) {
  return from && from.c > 0 && to ? (to.c / from.c - 1) * 100 : null;
}

function sectorMoveCell(pct, title) {
  const td = document.createElement("td");
  td.className = "move" + (pct === null ? "" : pct >= 0 ? " up" : " down");
  td.textContent = pct === null ? "—" : `${pct >= 0 ? "+" : "−"}${Math.abs(pct).toFixed(2)}%`;
  if (title) td.title = title;
  return td;
}

function drawSectors(payload) {
  const rows = payload.rows || [];
  const card = document.createElement("div");
  card.className = "card";
  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  for (const heading of ["Index", "Trend (3 months)", "Level", "1 day", "1 week",
                         "1 month", "3 months"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = heading;
    if (heading === "Run") th.title = "How many trading days the current trend has lasted";
    if (heading === "Volume (5-day avg., ₱)") {
      th.title = "Average trading volume over the last five finished sessions, in Philippine pesos";
    }
    hrow.append(th);
  }
  thead.append(hrow);
  const tbody = document.createElement("tbody");
  for (const row of rows) {
    const pts = row.points || [];
    const last = pts[pts.length - 1];
    const tr = document.createElement("tr");

    const label = document.createElement("td");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tick-btn";
    button.textContent = row.name;
    const sub = document.createElement("span");
    sub.className = "tick-sub";
    sub.textContent = row.symbol;
    label.append(button, sub);
    tr.append(label);

    const dir = document.createElement("td");
    const t = row.trend;
    dir.className = "dir " + ((t && t.label) || "neutral");
    dir.textContent = t ? `${TREND_GLYPH[t.label] || ""} ${badgePhrase(t)}`.trim() : "—";
    const extreme = windowExtreme(pts.map((p) => p.c));
    if (extreme) {
      const tag = document.createElement("span");
      tag.className = "pull";
      tag.textContent = extremePhrase(extreme, false);
      tag.title = extremeSentence(extreme, false, pts.length);
      dir.append(tag);
    }
    tr.append(dir);

    const level = document.createElement("td");
    level.textContent = last ? last.c.toLocaleString(undefined,
      { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—";
    tr.append(level);

    const periods = periodChanges(pts);
    const week = periods && periods.periods.find((p) => p.name === "1W");
    const month = periods && periods.periods.find((p) => p.name === "1M");
    tr.append(
      sectorMoveCell(pts.length > 1 ? sectorMove(pts[pts.length - 2], last) : null,
        "Newest close against the one before"),
      sectorMoveCell(week ? week.pct : null, "Against the last close at least 7 days earlier"),
      sectorMoveCell(month ? month.pct : null, "Against the last close at least 30 days earlier"),
      sectorMoveCell(pts.length > 1 ? sectorMove(pts[0], last) : null,
        "The chart's first close to its newest"));

    tr.dataset.chart = row.symbol;
    tr.addEventListener("click", () => loadChart(row.symbol));
    tbody.append(tr);
  }
  table.append(thead, tbody);
  wrap.append(table);
  card.append(wrap);
  return card;
}

const SECTOR_NAMES = { "PSE:PSEI": "PSEi", "PSE:ALL": "All Shares", "PSE:FIN": "Financials",
  "PSE:IND": "Industrial", "PSE:HDG": "Holding Firms", "PSE:PRO": "Property",
  "PSE:SVC": "Services", "PSE:M_O": "Mining & Oil" };

/* Draw-facing fields only — skips spark/points arrays that inflate stringify. */
function recentRowsSig(rows) {
  if (!rows || !rows.length) return "0";
  return rows.length + "#" + rows.map((r) => [
    r.symbol || r.ticker || "",
    r.direction || "",
    r.since || "",
    r.price,
    r.score,
    r.pullback ? 1 : 0,
    r.progress,
    r.significance,
  ].join(",")).join(";");
}

function recentPayloadSig(payload) {
  if (!payload) return "";
  return [
    recentRowsSig(payload.rows),
    recentRowsSig(payload.bearish),
    recentRowsSig(payload.leaning),
    payload.luck && payload.luck.note,
    payload.note,
  ].join("|");
}

function sectorsRowsSig(rows) {
  if (!rows || !rows.length) return "0";
  return rows.length + "#" + rows.map((r) => [
    r.symbol || "",
    r.move,
    r.trend && r.trend.label,
    r.trend && r.trend.score,
    (r.points && r.points.length) || 0,
    r.points && r.points.length && r.points[r.points.length - 1].c,
  ].join(",")).join(";");
}

async function loadSectors() {
  try {
    const payload = await requestJSON("/api/sectors");
    const parts = [];
    // An unchanged answer keeps the table on screen as it is: no rebuild,
    // no lost scroll or focus.
    // A 304 hands back the very object kept last time: no need to stringify.
    const same = payload === loadSectors.last;
    loadSectors.last = payload;
    const sig = same ? loadSectors.sig : sectorsRowsSig(payload.rows);
    if (sig !== loadSectors.sig) {
      loadSectors.sig = sig;
      el.sectorGrid.textContent = "";
      if (payload.rows && payload.rows.length) el.sectorGrid.append(drawSectors(payload));
    }
    if (payload.pending) {
      parts.push("Loading the eight indexes — this fills in shortly");
      // The first build runs in the background; ask again soon.
      clearTimeout(loadSectors.retry);
      const retry = () => {
        // A hidden tab stops asking and reads once when it comes back.
        if (document.hidden) {
          document.addEventListener("visibilitychange", loadSectors, { once: true });
          return;
        }
        loadSectors();
      };
      loadSectors.retry = setTimeout(retry, 8000);
    } else if (payload.checkedAt) {
      parts.push("Read " + new Date(payload.checkedAt * 1000).toLocaleTimeString());
    }
    if (payload.rows && payload.rows.length) {
      parts.push("Past price trend only — not a forecast");
    }
    const failed = Object.keys(payload.errors || {}).map((s) => SECTOR_NAMES[s] || s);
    if (failed.length) parts.push(`${failed.join(", ")} did not answer`);
    if (payload.staleError) parts.push("last refresh failed — " + payload.staleError);
    el.sectorNote.textContent = parts.join(" · ");
    // Morning ribbon shares this payload; redraw when sectors moved.
    if (typeof deskSectors !== "undefined") {
      deskSectors = payload;
      if (typeof drawMorningRibbon === "function" && typeof deskPacket !== "undefined") {
        drawMorningRibbon(deskSectors, { rows: (deskPacket && deskPacket.recentSample) || [] });
      }
    }
  } catch (err) {
    el.sectorNote.textContent = "Sector table unavailable — " + err.message;
  }
}

async function loadRecent() {
  const scanNow = !loadRecent.asked;
  loadRecent.asked = true;
  if (scanNow) loadRecent.waitUntil = Date.now() + 5 * 60 * 1000;
  clearTimeout(loadRecent.retry);
  loadRecent.retry = null;
  try {
    // The first read after a page load asks for a fresh scan (the server
    // starts one unless one ran in the last 30 s); polls just read.
    const payload = await requestJSON(scanNow ? "/api/recent?scan=1" : "/api/recent");
    if (scanNow) loadRecent.initialCheck = payload.checkedAt;
    if (Date.now() < loadRecent.waitUntil && (payload.pending || scanNow ||
        payload.checkedAt === loadRecent.initialCheck)) {
      loadRecent.retry = setTimeout(loadRecent, 4000);
    }
    // The sweep runs every fifteen minutes; a poll that brings the same rows
    // back leaves the three tables (and any filter being typed) alone. The
    // notes still redraw, since they carry the read time.
    const same = payload === loadRecent.last;
    loadRecent.last = payload;
    const sig = same ? loadRecent.sig
      : recentPayloadSig(payload);
    const changed = sig !== loadRecent.sig;
    loadRecent.sig = sig;
    if (changed) {
      el.recentGrid.textContent = "";
      delete tableRenderers.rows;
      // Nothing to draw before the first sweep lands; the note carries it.
      if (payload.rows && payload.rows.length) {
        el.recentGrid.append(drawRecent(payload, "rows", recentView));
      }
    }
    updateInteresting(payload);
    drawRecentNote(payload);
    drawMarketStatus(payload);
    drawHealth(payload);
    if (typeof deskOnRecent === "function") deskOnRecent(payload);
    // Bearish and leaning sit below the fold: build them when the browser is
    // idle so the bullish table paints first. Notes still update at once.
    // Cancel any earlier idle build; a generation stamp drops a stale one too.
    // Only a changed answer cancels: an unchanged one landing within the
    // idle wait used to cancel the pending build and leave both tables empty.
    if (changed && loadRecent.idle != null && typeof cancelIdleCallback === "function") {
      cancelIdleCallback(loadRecent.idle);
      loadRecent.idle = null;
    }
    const gen = changed ? (loadRecent.gen = (loadRecent.gen || 0) + 1) : loadRecent.gen;
    const finishLower = () => {
      loadRecent.idle = null;
      if (!changed || gen !== loadRecent.gen) return;
      el.bearishGrid.textContent = "";
      delete tableRenderers.bearish;
      if (payload.bearish && payload.bearish.length) {
        el.bearishGrid.append(drawRecent(payload, "bearish", bearishView));
      }
      el.leaningGrid.textContent = "";
      delete tableRenderers.leaning;
      if (payload.leaning && payload.leaning.length) {
        el.leaningGrid.append(drawLeaning(payload));
      }
    };
    if (changed && typeof requestIdleCallback === "function") {
      loadRecent.idle = requestIdleCallback(finishLower, { timeout: 400 });
    } else {
      finishLower();
    }
    drawBearishNote(payload);
    drawLeaningNote(payload);
  } catch (err) {
    if (Date.now() < loadRecent.waitUntil) loadRecent.retry = setTimeout(loadRecent, 4000);
    // Same rule as the leaderboards: a failed refresh must not clear a table
    // already on screen.
    el.recentNote.textContent = "Recently bullish table unavailable — " + err.message;
    el.interestingNote.textContent = el.interestingGrid.firstChild
      ? "Previous scan · Last refresh failed" : "Pattern results unavailable — " + err.message;
    el.bearishNote.textContent = "Recently bearish table unavailable — " + err.message;
    el.leaningNote.textContent = "Leaning table unavailable — " + err.message;
  }
}
