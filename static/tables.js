"use strict";

/* ------------------------------------------------------------------ *
 * Shared table helpers
 *
 * Every table is ranked server-side; the page only draws the rows, formats
 * each figure in the currency it was quoted in, and (where a row carries a
 * second currency) offers the converted amount beneath it.
 * ------------------------------------------------------------------ */
function compact(value, currency) {
  if (!Number.isFinite(value)) return "—";
  try {
    return nf(2, { notation: "compact", style: "currency", currency }).format(value);
  } catch { return "—"; }
}

function leaderMoney(value, currency) {
  if (!Number.isFinite(value)) return "—";
  try { return nf(2, { style: "currency", currency }).format(value); }
  catch { return nf(2).format(value); }
}

function cell(text, className) {
  const td = document.createElement("td");
  if (className) td.className = className;
  td.textContent = text;
  return td;
}

/* A calendar date with no clock time: a trading session is the unit here, and
   the second the bar opened is noise. Read as UTC, which is what the server
   dated it in -- `toLocaleDateString` on a timestamp from a Manila session
   slips to the previous day in a western timezone. */
function sessionDate(stamp) {
  const d = new Date(stamp * 1000);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
}

/* The same date, read in the timezone the row names.
   A Philippine bond yield is closed at five in the morning, which is 21:00
   the day before in UTC -- so read as UTC it lands on the wrong day. The
   server says which timezone each row's bars are stamped in, and this reads
   the date there. Rows without a timezone are read as UTC, like every other
   date on the page. */
function rowDate(stamp, tz) {
  if (!tz) return sessionDate(stamp);
  try {
    // The parts are formatted in the named timezone and then put together
    // here, rather than formatted as a whole: `toLocaleDateString`'s output
    // is whatever the locale says a date looks like, and this table's dates
    // are read against the other tables' -- which are all `YYYY-MM-DD`.
    const parts = new Intl.DateTimeFormat("en-US", {
      timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit",
    }).formatToParts(new Date(stamp * 1000));
    const get = (type) => parts.find((p) => p.type === type)?.value ?? "";
    return `${get("year")}-${get("month")}-${get("day")}`;
  } catch {
    return sessionDate(stamp);
  }
}

/* ------------------------------------------------------------------ *
 * Recently bullish assets
 *
 * The page's one list of what is bullish now: every market it follows, in a
 * single table. Every row carries the day its current run began, and the rows
 * are ordered newest-turn first, so what turned most recently across every
 * market is at the top.
 *
 * The label is the badge's -- the same `trend.classify` the chart's own
 * badge uses -- and the date is the same walk, worked out server-side
 * (`onset.py`), because it needs a year of bars per instrument and a
 * classification per bar walked.
 *
 * Bond rows invert the yield's direction to reflect the usual price movement
 * of an existing fixed-rate bond, and name the yield movement explicitly.
 * Only a falling yield is a row: a rising yield is a falling bond price, and a
 * flat one has no run to date, so neither belongs in a table of what turned
 * bullish.
 *
 * This absorbed two tables that used to sit below it -- "Most traded crypto"
 * and "Bullish Philippine stocks" -- because both were narrow views of the same
 * scan: the crypto rows and the Philippine rows already appear here, judged by
 * the same classifier over the same bars.
 *
 * The sweep behind this reads the whole Ondo shelf, the chartable crypto
 * ranking and every fund, so the server keeps an answer warm on a background
 * thread; this only ever draws the last one it produced.
 * ------------------------------------------------------------------ */
/* Matches the server's refresh interval on purpose: polling faster than the
   sweep runs re-renders the same table from the same payload. */
const RECENT_TTL = 900 * 1000;

/* The chart's own clock. While the newest bar is a price still moving -- a
   live, pre-market or after-hours print, which the server names in
   `lastBarBasis` -- the chart and its badge re-read every minute, the
   server's own chart-cache lifetime, so the trend verdict follows the market
   in real time. Once the newest bar is a settled close nothing moves, and
   the slow fifteen-minute clock is enough to notice the next session. */
const CHART_TTL = 900 * 1000;
const CHART_LIVE_TTL = 60 * 1000;

/* A price the way this table draws it. A yield is a percentage, not an
   amount of money, so it never gets a currency symbol -- the `%` is the
   unit and the number is the yield. `priceHint` is the row's own precision
   where it has one: a fund's NAVPU is published with two or four decimals,
   and printing a four-decimal fund at two would round away the digits that
   actually moved. */
function recentPrice(value, currency, hint) {
  if (!Number.isFinite(value)) return "—";
  if (currency === "%") return `${nf(3).format(value)}%`;
  const digits = Number.isFinite(Number(hint)) ? Math.min(Math.max(Number(hint), 0), 8) : 2;
  try { return nf(digits, { style: "currency", currency: currency || "USD" }).format(value); }
  catch { return nf(digits).format(value); }
}

const tableRenderers = {};
// Each table's filter state, so a star change redraws only a table that
// filters on the watchlist; the others just repaint their star buttons.
const tableViews = {};

function makeRowStar(row) {
  const sym = row.chartSymbol || row.symbol;
  if (!sym || typeof isWatched !== "function") return null;
  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "row-star";
  btn.dataset.watchStar = sym;
  btn.dataset.watchLabel = row.ticker || sym;
  if (row.symbol && row.symbol !== sym) btn.dataset.watchAlt = row.symbol;
  const paint = () => {
    const on = isWatched(sym) || (row.symbol && isWatched(row.symbol));
    btn.textContent = on ? "★" : "☆";
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.setAttribute("aria-label", `${on ? "Remove" : "Add"} ${row.ticker || sym} ${on ? "from" : "to"} watchlist`);
    btn.title = on ? "On watchlist — click to remove" : "Add to watchlist";
  };
  paint();
  btn.addEventListener("click", (ev) => {
    ev.stopPropagation();
    const on = isWatched(sym) || (row.symbol && isWatched(row.symbol));
    if (on) {
      removeFromWatch(isWatched(sym) ? sym : row.symbol);
      if (typeof setStatus === "function") setStatus(`Removed ${row.ticker || sym} from the watchlist.`);
    } else {
      addToWatch(sym, row.name || row.ticker || sym);
    }
  });
  return btn;
}

function syncTableStars() {
  // Called on every rail redraw (each quote that lands). Stars and the
  // watched-only tables only change when the watched set does.
  const sig = (state.watch || []).map((w) => (w && w.symbol) || w).join("|");
  if (sig === syncTableStars.sig) return;
  syncTableStars.sig = sig;
  for (const btn of document.querySelectorAll("button[data-watch-star]")) {
    const sym = btn.dataset.watchStar;
    const label = btn.dataset.watchLabel || sym;
    const alt = btn.dataset.watchAlt;
    const on = typeof isWatched === "function" && (isWatched(sym) || Boolean(alt && isWatched(alt)));
    btn.textContent = on ? "★" : "☆";
    btn.setAttribute("aria-pressed", on ? "true" : "false");
    btn.setAttribute("aria-label", `${on ? "Remove" : "Add"} ${label} ${on ? "from" : "to"} watchlist`);
    btn.title = on ? "On watchlist — click to remove" : "Add to watchlist";
  }
  for (const [key, fn] of Object.entries(tableRenderers)) {
    const view = tableViews[key];
    if (typeof fn === "function" && (!view || view.watchedOnly)) fn();
  }
}

/* The words each range's list uses. The payload names its range; the main
   table has none and is the three-month list. */
const LIST_SPANS = {
  "1mo": { move: "1-mo change", high: "1M", adjective: "1-month", words: "one month" },
  "3mo": { move: "3-mo change", high: "3M", adjective: "3-month", words: "three months" },
  "6mo": { move: "6-mo change", high: "6M", adjective: "6-month", words: "six months" },
  "1y": { move: "1-yr change", high: "1Y", adjective: "1-year", words: "one year" },
  "2y": { move: "2-yr change", high: "2Y", adjective: "2-year", words: "two years" },
  "5y": { move: "5-yr change", high: "5Y", adjective: "5-year", words: "five years" },
};

/* A row was judged on its own list's range, so its chart opens on it too. */
function openListChart(row, span, scanCall) {
  if (typeof setChartRange === "function") setChartRange(span, { quiet: true });
  loadChart(row.chartSymbol, { scanCall });
}

function drawRecent(payload, listKey, view) {
  const span = LIST_SPANS[payload.span] ? payload.span : "3mo";
  const spanWords = LIST_SPANS[span];
  const viewKey = span === "3mo" ? listKey : "range";
  const card = document.createElement("div");
  card.className = "card";

  // No card head: this table is the whole section, and its heading sits right
  // above it. A second title and a second row count inside the card (the note
  // already opens with the count) said the same thing three times.
  if (payload.error) {
    const p = document.createElement("p");
    p.className = "card-error";
    p.textContent = payload.error;
    card.append(p);
    return card;
  }

  const table = document.createElement("table");
  const thead = document.createElement("thead");
  const hrow = document.createElement("tr");
  for (const heading of
       ["Market", "Asset", "Direction", "Turn began", "Days in trend", "Price", spanWords.move,
        "Volume (5-day avg., ₱)"]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = heading;
    if (heading === "Asset") th.className = "pin-name";
    if (heading === "Turn began") th.title = "The day the current trend run began";
    if (heading === "Days in trend") th.title = "How many trading days the current trend has lasted";
    if (heading === spanWords.move) {
      th.title = "Move from the window's first close to its newest close — the same bars the badge was scored on";
    }
    if (heading === "Volume (5-day avg., ₱)") {
      th.title = "Average trading volume over the last five finished sessions, in Philippine pesos";
    }
    hrow.append(th);
  }
  thead.append(hrow);
  table.append(thead);

  // The newest bar each market reaches, which is what "began on the latest
  // bar" is measured against: recency is a fact about the data, not about
  // the reader's clock. It is measured per market, because the markets do
  // not trade on the same clock -- the Philippine bond yield is closed at
  // five in the morning, hours before the American session opens -- and a
  // bond row compared against a New York bar would never be "fresh" for a
  // reason that has nothing to do with the bond.
  const latest = {};
  const rows = payload[listKey] || [];
  for (const row of rows) {
    const market = row.market || "";
    latest[market] = Math.max(latest[market] || 0, row.last || 0);
  }

  const tbody = document.createElement("tbody");
  // The rate the peso volume column converted at, named once and read on
  // every row's hover; the server already said it in the note.
  const rate = payload.fx && payload.fx.phpPerUsd;
  const built = rows.map((row, index) => {
    const tr = document.createElement("tr");

    tr.append(cell(row.market || "—", "market"));

    // The asset cell stacks a ticker over its name, so it is the one cell
    // allowed to wrap -- a long instrument name held on one line would need a
    // column wider than the five others leave over. It stays pinned when the
    // table slides sideways.
    const label = document.createElement("td");
    label.className = "pin-name";
    const starBtn = makeRowStar(row);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tick-btn";
    button.textContent = row.ticker || row.symbol;
    // As in the leaderboards: no handler of its own, so a mouse click and a
    // keyboard activation bubble to the row's one handler and take the same
    // path.
    const name = document.createElement("span");
    name.className = "tick-sub";
    name.textContent = row.name || "";
    if (row.navDate || row.facts) {
      const bits = [];
      if (row.navDate) {
        bits.push("NAV " + row.navDate
          + (row.navLagDays >= 1
            ? ", " + row.navLagDays + " banking day" + (row.navLagDays === 1 ? "" : "s") + " behind"
            : ""));
      }
      const facts = row.facts || {};
      if (Number.isFinite(facts.fee)) bits.push("fee " + facts.fee + "% a year");
      if (Number.isFinite(facts.minAdd)) bits.push("add from " + facts.minAdd);
      if (Number.isFinite(facts.redeemDays)) {
        bits.push("pays in " + facts.redeemDays + " dealing day" + (facts.redeemDays === 1 ? "" : "s"));
      }
      if (bits.length) name.append(document.createTextNode(" · " + bits.join(", ")));
    }
    if (starBtn) label.append(starBtn);
    label.append(button, name);
    if (row.halt && row.halt.action) {
      const h = document.createElement("span");
      h.className = "halt-tag";
      h.textContent = row.halt.action === "Suspension" ? "Suspended" : "Halted";
      h.title = (typeof haltPhrase === "function" ? haltPhrase(row.halt) : row.halt.action) + " (via PSE Edge).";
      label.append(h);
    }
    // Two honest marks beside the name: where the bars came from when it was
    // not the primary source, and any defect found in them. Both describe the
    // data; neither changes the verdict in the next column.
    if (row.source) {
      const via = document.createElement("span");
      via.className = "src-tag";
      via.textContent = "via " + row.source;
      via.title = row.source === "PSE Edge"
        ? "TradingView did not answer, so this row was read from PSE Edge, the " +
          "exchange's own site. Its bars can run a day behind and are not adjusted " +
          "for splits. The chart this row opens draws these same bars."
        : "Yahoo did not answer, so this row was read from " + row.source +
          " daily closes. They can differ slightly from the chart's series.";
      label.append(via);
    }
    if (row.quality && row.quality.length) {
      const flag = document.createElement("span");
      flag.className = "q-flag";
      flag.textContent = "⚠";
      flag.setAttribute("role", "img");
      const why = row.quality.map((f) => f.text).join("; ");
      flag.setAttribute("aria-label", "Data check: " + why);
      flag.title = "Data check: " + why + ". The verdict is unchanged.";
      label.append(flag);
    }
    tr.append(label);

    // Bond direction is inferred from yield movement, which is named too.
    const dir = document.createElement("td");
    const phrase = rowDirectionPhrase(row);
    if (phrase.yield) {
      dir.className = "dir yield";
      dir.textContent = phrase.text;
      dir.title = "Inferred from the yield: existing fixed-rate bond prices generally "
                + "move inversely to yields. The chart this row opens plots the "
                + "yield in percent, not a bond price.";
    } else {
      dir.className = `dir ${row.direction || "neutral"}`;
      dir.textContent = phrase.text;
    }
    // The badge's own tag for a label whose last two weeks ran against it
    // (trend.py's `pullback`): the row says what its chart will say.
    if (phrase.pull) {
      const pull = document.createElement("span");
      pull.className = "pull";
      pull.textContent = phrase.pull;
      pull.title = "The last 10 bars moved against this trend and the newest one is on the "
                 + "wrong side of its 20-bar average. The label is unchanged.";
      dir.append(pull);
    }
    // Newest close at the window's high or low, read off the same closes the
    // row's chart draws. A tag beside the label, like the one above.
    const extreme = windowExtreme(row.spark);
    if (extreme) {
      const tag = document.createElement("span");
      tag.className = "pull extreme";
      tag.textContent = extremePhrase(extreme, phrase.yield, spanWords.adjective);
      tag.title = extremeSentence(extreme, phrase.yield,
        row.windowBars || (Array.isArray(row.spark) ? row.spark.length : undefined));
      dir.append(tag);
    }
    // Newest bar's volume against the window's median bar (`sparkVol`).
    const spike = volumeSpike(row.sparkVol);
    if (spike) {
      const tag = document.createElement("span");
      tag.className = "pull volume";
      tag.textContent = volumePhrase(spike);
      tag.title = volumeSentence(spike);
      dir.append(tag);
    }
    tr.append(dir);

    // The date the current run started. A run that began on the latest bar is
    // the freshest signal in the table and the reason the sort order is worth
    // reading, so it is marked rather than left to be found by comparing dates.
    const since = cell(row.since ? rowDate(row.since, row.tz) : "—", "since");
    if (row.since && row.since === latest[row.market || ""]) since.classList.add("fresh");
    if (row.censored) {
      since.title = "Running for at least this long — the run starts before the bars fetched";
    }
    if (row.stale) {
      since.title = `Read from a stored copy — the source did not answer (${row.stale}s old)`;
    }
    tr.append(since);

    // Bars, not days: the label is decided a bar at a time, so a run of five
    // is five sessions of it however far apart they fell.
    tr.append(cell(Number.isFinite(row.run) ? String(row.run) : "—"));
    const priceCell = cell(recentPrice(row.price, row.currency, row.priceHint));
    if (typeof appendBoardLotPill === "function") appendBoardLotPill(priceCell, row);
    tr.append(priceCell);

    // The window's move: the first bar the chart draws to the newest close,
    // which is the same pair the chart prints under the price when the row is
    // opened ("+12.95% three-month move, since Jul 31"), so the row and its
    // chart cannot disagree about how the window went.
    //
    // A yield gets none, by name: "for bonds, the most important thing is
    // yield. changes don't mean shit. + the bearish or bullish judgment". The
    // yield is the price column; the verdict is the direction column; a points
    // change between them would be a figure about a figure.
    const moveCell = document.createElement("td");
    moveCell.className = "move";
    // The shape of the same window, drawn beside its move. A yield's line is
    // left uncoloured, for the reason its move is left out below.
    const spark = sparkline(row.spark, row.currency === "%" ? null
      : Number.isFinite(row.windowMove) ? row.windowMove >= 0 : null, 44);
    if (spark) spark.classList.add("recent-spark");
    if (row.currency === "%") {
      moveCell.textContent = "—";
      moveCell.title = "A yield's level is the figure — it is in the price column — "
                     + "and the badge says which way a bond price read it.";
    } else if (Number.isFinite(row.windowMove)) {
      const pct = row.windowMove * 100;
      moveCell.textContent = `${pct > 0 ? "+" : ""}${pct.toFixed(2)}%`;
      moveCell.classList.add(pct > 0 ? "up" : pct < 0 ? "down" : "flat");
      moveCell.title = "The window's first close to its newest close — the same "
                     + "bars the badge beside it was scored on.";
    } else {
      // A window that could not be measured is not a zero.
      moveCell.textContent = "—";
      moveCell.title = "This series has no window to measure a move over.";
    }
    if (spark) moveCell.prepend(spark);
    tr.append(moveCell);

    // The latest bar's value traded, in pesos, whatever the row's own
    // currency -- the same turnover the other tables rank on, converted at
    // the payload's own rate rather than a second one. The compact figure is
    // what the column shows (a peso turnover reaches thirteen digits); the
    // exact figure, and for a converted row the native one, ride on the
    // cell's title. A yield trades no shares, so its cell is empty -- an
    // empty cell is the honest reading, not a zero.
    const vol = document.createElement("td");
    vol.className = "vol";
    if (Number.isFinite(row.turnoverPhp)) {
      vol.textContent = compact(row.turnoverPhp, "PHP");
      const native = recentPrice(row.turnover, row.currency, row.priceHint);
      // Average daily value traded over the last five finished sessions
      // (`turnover.py`): today's session still trading is left out.
      vol.title = "Average per day over the last 5 finished sessions: " +
        ((row.currency || "").toUpperCase() === "PHP"
          ? leaderMoney(row.turnoverPhp, "PHP")
          : `${native} at USDPHP ${rate ? rate : "—"}`);
    } else if (row.kind === "INDEX") {
      // The PSEi is scanned with the stocks so its own chart can put it on
      // either table; an index is a reading of its members, not a security,
      // so it has no traded value to print. A dash, not a zero.
      vol.textContent = "—";
      vol.title = "An index tracks its members; it has no traded volume of its own";
    } else if (row.market === "Philippine bond") {
      vol.textContent = "—";
      vol.title = "A yield has no traded volume";
    } else if (row.market === "Philippine fund") {
      // A fund is not traded: units are bought from and sold back to the
      // manager at the day's NAVPU, so there is no volume to report and no
      // liquidity test to fail. A dash, not a zero.
      vol.textContent = "—";
      vol.title = "A fund publishes one net asset value per unit; nothing is traded on an exchange";
    } else if (row.market === "US Treasury") {
      // A contract's volume is a count of contracts, not money: close times
      // contracts is not a traded value in any currency, so there is no peso
      // figure to print. A dash, not a zero.
      vol.textContent = "—";
      vol.title = "A futures contract's volume counts contracts, not currency, so there is no traded value to convert";
    } else if (row.market === "Ondo portfolio") {
      // A portfolio token is bought and redeemed at the basket's value; its
      // price bars carry no exchange volume, so there is nothing to convert.
      vol.textContent = "—";
      vol.title = "A portfolio token is bought and redeemed, not traded on an exchange, so it carries no traded volume";
    } else if (row.market === "Ondo peso") {
      // An Ondo peso token is a published price in pesos, not an exchange print.
      vol.textContent = "—";
      vol.title = "An Ondo peso token is bought and redeemed at its published price, with no exchange volume to convert";
    } else {
      vol.textContent = "—";
    }
    tr.append(vol);

    // Every row on this table opens a chart: a price row through its own
    // source, a bond yield through `tv.py`'s series of the same bars the row
    // was judged on. The fallback stays for a row that genuinely has no chart
    // (a payload with no `chartSymbol`), and says so rather than pretending.
    if (row.chartable && row.chartSymbol) {
      tr.dataset.chart = row.chartSymbol;
      tr.addEventListener("click", () => {
        const scan = (span === "3mo" && loadRecent.last) || payload;
        openListChart(row, span, {
          label: listKey === "bearish" ? "bearish" : "bullish",
          at: scan.checkedAt || scan.fetchedAt,
        });
      });
    } else {
      tr.classList.add("no-chart");
      tr.title = "No chart for this row.";
    }
    return { row, tr, index, extreme, spike };
  });
  table.append(tbody);

  // Sorting and filtering are the reader's view of the table, not the
  // sweep's: they reorder and hide rows already on the page and never touch
  // what was judged. The server's order (newest turn first) is the default,
  // and the choice survives the 15-minute refresh.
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

  const hidePullLabel = document.createElement("label");
  hidePullLabel.className = "check-filter";
  const hidePullCheck = document.createElement("input");
  hidePullCheck.type = "checkbox";
  hidePullCheck.checked = Boolean(view.hidePullback);
  hidePullLabel.append(hidePullCheck, listKey === "bearish" ? "Hide bouncing" : "Hide pulling back");

  const freshLabel = document.createElement("label");
  freshLabel.className = "check-filter";
  const freshCheck = document.createElement("input");
  freshCheck.type = "checkbox";
  freshCheck.checked = Boolean(view.freshOnly);
  freshLabel.append(freshCheck, "Fresh turns only");

  const watchedLabel = document.createElement("label");
  watchedLabel.className = "check-filter";
  const watchedCheck = document.createElement("input");
  watchedCheck.type = "checkbox";
  watchedCheck.checked = Boolean(view.watchedOnly);
  watchedLabel.append(watchedCheck, "Watched only");

  const volLabel = document.createElement("label");
  volLabel.className = "check-filter";
  const volCheck = document.createElement("input");
  volCheck.type = "checkbox";
  volCheck.checked = Boolean(view.volSpikeOnly);
  volLabel.append(volCheck, "Volume 2×+");

  const extremeLabel = document.createElement("label");
  extremeLabel.className = "check-filter";
  const extremeCheck = document.createElement("input");
  extremeCheck.type = "checkbox";
  extremeCheck.checked = Boolean(view.extremeOnly);
  extremeLabel.append(extremeCheck, `At ${spanWords.high} high/low`);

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
  controls.append(marketLabel, searchLabel, hidePullLabel, freshLabel,
                  watchedLabel, volLabel, extremeLabel, reset, csvBtn, count);

  const SORTS = {
    Market: ["market", 1, (r) => r.market || ""],
    Asset: ["asset", 1, (r) => (r.ticker || r.symbol || "").toUpperCase()],
    "Turn began": ["since", -1, (r) => r.since],
    "Days in trend": ["run", -1, (r) => r.run],
    [spanWords.move]: ["move", -1, (r) => r.windowMove],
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
    let shown = built.filter(({ row, extreme, spike }) =>
      (!view.market || (row.market || "") === view.market) &&
      (!view.hidePullback || !row.pullback) &&
      (!view.freshOnly || Boolean(row.since && row.since === latest[row.market || ""])) &&
      (!view.watchedOnly || (typeof isWatched === "function" &&
        (isWatched(row.chartSymbol) || isWatched(row.symbol)))) &&
      (!view.volSpikeOnly || Boolean(spike)) &&
      (!view.extremeOnly || Boolean(extreme)) &&
      (!text || [row.ticker, row.symbol, row.name].some(
        (v) => String(v || "").toLowerCase().includes(text))));
    const spec = Object.values(SORTS).find((s) => s[0] === view.key);
    if (spec) {
      const get = spec[2];
      shown = shown.slice().sort((a, b) => {
        const x = get(a.row), y = get(b.row);
        const xMissing = x === null || x === undefined || Number.isNaN(x);
        const yMissing = y === null || y === undefined || Number.isNaN(y);
        if (xMissing || yMissing) return xMissing - yMissing;   // gaps sort last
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
    reset.hidden = !(view.key || view.market || view.text || view.hidePullback
      || view.freshOnly || view.watchedOnly || view.volSpikeOnly || view.extremeOnly);
    csvBtn.disabled = !shown.length;
  }
  select.addEventListener("change", () => { view.market = select.value; render(); });
  let typing = 0;  // wait for a pause in typing: each render re-sorts every row
  search.addEventListener("input", () => {
    clearTimeout(typing);
    typing = setTimeout(() => { view.text = search.value; render(); }, 150);
  });
  hidePullCheck.addEventListener("change", () => { view.hidePullback = hidePullCheck.checked; render(); });
  freshCheck.addEventListener("change", () => { view.freshOnly = freshCheck.checked; render(); });
  watchedCheck.addEventListener("change", () => { view.watchedOnly = watchedCheck.checked; render(); });
  volCheck.addEventListener("change", () => { view.volSpikeOnly = volCheck.checked; render(); });
  extremeCheck.addEventListener("change", () => { view.extremeOnly = extremeCheck.checked; render(); });
  reset.addEventListener("click", () => {
    view.market = ""; view.text = ""; view.hidePullback = false; view.freshOnly = false;
    view.watchedOnly = false; view.volSpikeOnly = false; view.extremeOnly = false;
    view.key = null; view.dir = 1;
    select.value = ""; search.value = ""; hidePullCheck.checked = false; freshCheck.checked = false;
    watchedCheck.checked = false; volCheck.checked = false; extremeCheck.checked = false;
    render();
  });
  tableViews[viewKey] = view;
  tableRenderers[viewKey] = () => {
    if (select.value !== view.market) select.value = view.market;
    render();
  };
  csvBtn.addEventListener("click", () => {
    const headers = [
      "Market", "Ticker", "Symbol", "Name", "Direction", "Pullback",
      "Turn began", "Days in trend", "Price", "Currency", `${spanWords.move} (%)`, "5-day avg. trading volume (PHP)",
    ];
    const dataRows = lastShown.map(({ row }) => {
      const phrase = rowDirectionPhrase(row);
      const move = row.currency === "%" || !Number.isFinite(row.windowMove)
        ? "" : Number((row.windowMove * 100).toFixed(2));
      return [
        row.market || "",
        row.ticker || row.symbol || "",
        row.symbol || "",
        row.name || "",
        phrase.text || "",
        phrase.pull || "",
        row.since ? rowDate(row.since, row.tz) : "",
        Number.isFinite(row.run) ? row.run : "",
        Number.isFinite(row.price) ? row.price : "",
        row.currency || "",
        move,
        Number.isFinite(row.turnoverPhp) ? Math.round(row.turnoverPhp) : "",
      ];
    });
    const name = listKey === "bearish" ? "recently-bearish.csv"
      : span === "3mo" ? "recently-bullish.csv" : `recently-bullish-${span}.csv`;
    downloadCsv(name, headers, dataRows);
  });
  render();

  const wrap = document.createElement("div");
  wrap.className = "table-wrap";
  wrap.append(table);
  card.append(controls, wrap);
  return card;
}

// The reader's sort and filter on the tables.
const recentView = {
  market: "", text: "", hidePullback: false, freshOnly: false,
  watchedOnly: false, volSpikeOnly: false, extremeOnly: false, key: null, dir: 1,
};
const bearishView = {
  market: "", text: "", hidePullback: false, freshOnly: false,
  watchedOnly: false, volSpikeOnly: false, extremeOnly: false, key: null, dir: 1,
};
const leaningView = { market: "", text: "", watchedOnly: false, key: null, dir: 1 };

/* One chip per market: did it answer, and how fresh are its bars? An outage
 * has to read as an outage, not as a market with nothing bullish in it. */
const STATE_WORDS = {
  live: ["✓", "live"],
  partial: ["◐", "partial"],
  fallback: ["⇄", "Nasdaq closes"],
  offline: ["✕", "offline"],
};
function drawMarketStatus(payload) {
  const box = el.recentStatus;
  box.textContent = "";
  for (const m of payload.markets || []) {
    const [glyph, word] = STATE_WORDS[m.state] || ["?", m.state];
    const chip = document.createElement("span");
    chip.className = "mkt-chip state-" + m.state;
    const bits = [m.market, word];
    if (m.state === "partial" && m.missing) bits[1] = `partial, ${m.missing} did not answer`;
    if (m.state === "fallback" && m.fallback) bits[1] = `${m.via || "Nasdaq closes"} for ${m.fallback}`;
    else if (m.state === "fallback" && m.via) bits[1] = m.via;
    if (m.asOf && m.state !== "offline") {
      bits.push("bars to " + rowDate(m.asOf, m.market === "Philippine bond" ? "Asia/Manila" : undefined));
    }
    chip.textContent = `${glyph} ${bits.join(" · ")}`;
    if (m.detail) chip.title = m.detail;
    box.append(chip);
  }
  box.hidden = !box.children.length;
}


/* Market health: one line per market, the share of every name it judged that
 * reads bullish, bearish or neutral on its own chart right now. It counts the
 * sweep's verdicts, so it describes today's charts and predicts nothing. A
 * market with no count (failed, or an older copy) is left off, never drawn
 * as zero. */
const HEALTH_PARTS = [["bullish", "bullish"], ["bearish", "bearish"], ["neutral", "neutral"]];
function healthText(m) {
  return HEALTH_PARTS.map(([key, word]) => `${m[key]} ${word}`).join(" · ")
    + ` of ${m.judged}`;
}
function drawHealth(payload) {
  const box = el.recentHealth;
  box.textContent = "";
  const list = payload.health || [];
  const historyMap = (payload && payload.healthHistory) || {};
  if (list.length) {
    const title = document.createElement("h3");
    title.className = "health-title";
    title.textContent = "Market health — every name each market judged";
    box.append(title);
  }
  const jumpToMarket = (market, listKey) => {
    const view = listKey === "bearish" ? bearishView : recentView;
    const grid = listKey === "bearish" ? el.bearishGrid : el.recentGrid;
    view.market = view.market === market ? "" : market;
    if (tableRenderers[listKey]) tableRenderers[listKey]();
    if (grid && grid.scrollIntoView) grid.scrollIntoView({ behavior: scrollBehavior(), block: "nearest" });
  };
  for (const m of list) {
    const row = document.createElement("div");
    row.className = "health-row";
    const name = document.createElement("span");
    name.className = "health-market";
    name.textContent = m.market;
    const bar = document.createElement("span");
    bar.className = "health-bar";
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", `${m.market}: ${healthText(m)}`);
    for (const [key] of HEALTH_PARTS) {
      if (!m[key]) continue;
      const seg = document.createElement("span");
      seg.className = "health-seg seg-" + key;
      seg.style.flexGrow = String(m[key]);
      seg.title = `${m[key]} ${key} (${Math.round(100 * m[key] / m.judged)}%)` +
        (key === "bullish" || key === "bearish" ? " — click to filter" : "");
      if (key === "bullish" || key === "bearish") {
        seg.classList.add("is-clickable");
        seg.addEventListener("click", () => jumpToMarket(m.market, key === "bearish" ? "bearish" : "rows"));
      }
      bar.append(seg);
    }
    const hist = Array.isArray(historyMap[m.market]) ? historyMap[m.market] : [];
    const sparkWrap = document.createElement("span");
    sparkWrap.className = "health-spark";
    if (hist.length >= 2 && typeof sparkline === "function") {
      const vals = hist.map((e) => Number(e.bullPct));
      const up = vals[vals.length - 1] >= vals[0];
      const svg = sparkline(vals, up, 48);
      if (svg) {
        sparkWrap.append(svg);
        sparkWrap.title = `${m.market} bullish share: ${vals[0].toFixed(1)}% (${hist[0].day}) → ` +
          `${vals[vals.length - 1].toFixed(1)}% (${hist[hist.length - 1].day}), ${hist.length} days tracked`;
      }
    }
    const text = document.createElement("span");
    text.className = "health-text";
    text.textContent = healthText(m);
    text.setAttribute("aria-hidden", "true");
    row.append(name, bar, sparkWrap, text);
    box.append(row);
  }
  box.hidden = !list.length;
}

function scanCoverageText(payload) {
  if (payload.pending && !payload.checkedAt && !payload.fetchedAt) return "Waiting for the first scan";
  const markets = payload.markets || [];
  const health = payload.health || [];
  const judged = health.reduce((n, m) => n + m.judged, 0);
  const total = markets.reduce((n, m) => n + (m.scanned || 0), 0);
  const complete = markets.length && markets.every(m => m.scanned > 0) && total >= judged;
  // Names read but left out because their prices stopped updating. Without
  // them the count ends short of the total and looks like a stuck scan.
  const old = Object.values(payload.stats || {}).flatMap(s => (s && s.stale) || []);
  const oldNames = [...new Set(old.map(s => s.ticker).filter(Boolean))];
  const silent = markets.reduce((n, m) => n + (m.missing || 0), 0);
  const allRead = complete && old.length > 0 && judged + old.length + silent === total;
  if (!health.length && !(markets.length && markets.every(m => m.state === "offline"))) {
    return "Scan coverage unavailable";
  }
  const listed = (payload.rows || []).length;
  const offline = markets.filter(m => m.state === "offline").length;
  return listed + " bullish listed · " +
    (allRead ? (silent ? (total - silent) + " of " : "all ") + total + " checked · " +
      (silent ? silent + " did not answer · " : "") + old.length + " skipped, prices stopped updating" +
      (oldNames.length ? " (" + oldNames.slice(0, 4).join(", ") + (oldNames.length > 4 ? ", …" : "") + ")" : "")
      : judged + (complete ? " of " + total : "") + " checked") + (offline ? " · " + offline + (offline === 1 ? " market offline" : " markets offline") : "") +
    (payload.cached || payload.staleError ? " · previous scan" : "");
}

function drawRecentNote(payload) {
  const coverage = document.getElementById("scanCoverage");
  if (coverage) {
    coverage.hidden = false;
    document.getElementById("scanCoverageText").textContent = scanCoverageText(payload);
  }
  const parts = [];
  if (payload.pending && !payload.checkedAt && !payload.fetchedAt) {
    // The first sweep has not landed yet. Saying so is the whole reason this
    // note exists: an empty table would read as "nothing anywhere is
    // bullish", which is a far stronger claim than "not measured yet".
    parts.push("Scanning — this table fills in when the first sweep finishes");
  } else if (payload.cached && payload.fetchedAt) {
    // The table is a sweep read off disk, not one this server ran. The rows
    // and their dates are real either way; what changes is that the sweep
    // itself stopped arriving at `fetchedAt`, and the note says so.
    parts.push("Swept " + retrievedAt(payload.fetchedAt) + (payload.pending ? " — saved copy, new scan running" : " — source offline"));
  } else if (payload.checkedAt) {
    parts.push("Swept " + new Date(payload.checkedAt * 1000).toLocaleTimeString());
  }
  // The server's own one-line summary of what was judged and what answered.
  if (payload.note) parts.push(payload.note);
  // A failed refresh leaves the last good sweep on screen, dated, so the
  // failure is reported beside the rows rather than by clearing them.
  if (payload.staleError) parts.push("last refresh failed — " + payload.staleError);
  el.recentNote.textContent = parts.join(" · ");
}
