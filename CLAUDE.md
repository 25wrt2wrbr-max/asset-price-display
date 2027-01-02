# asset-price-display

Keep valid trades in headline results. Mark missing Ondo tests "cannot run"; label converted share prices as proxies.

A local web page that charts an asset's last three months and labels the trend —
bullish, bearish or neutral — with a volatility-scaled, rhythm-adaptive signal. Python 3 stdlib on
the server, vanilla JS in the page, **no `pip install`, no `npm install`, no build
step**. The only real dependency is the **Moli** browser (`~/.local/bin/moli`),
because Yahoo's chart API answers plain HTTP clients with a 429.

```sh
python3 server.py        # started from the project folder; http://127.0.0.1:8000/
```

`README.md` is the short guide; `docs/` is the full reference.
Here: notes, invariants, recent builds. `AGENTS.md` is a link to this file, so keep it under 24,000 bytes;
the older dated notes are in `docs/agent-notes-history.md`.


## Classifier version 6 (2026-12-24) — read this first

`trend.classify` adapts its evidence to volatility and return rhythm
measured from the supplied price series. Version 1 remains frozen in
`trend_v1.py` for research models fitted on its old score scale.

- **One decision signal**: `score = tanh(t / sqrt(62))`, on the fixed 62-return
  reference of the validated 63-bar three-month chart. The HAC t already
  carries the series' own volatility; the fixed reference keeps ±0.25 and ±0.15
  meaningful on 1mo, 1yr, 2y and 5y charts. Regression, efficiency and range
  remain diagnostics; fixed feature weights no longer vote.
- **Rhythm correction**: the Bartlett estimate reads signed autocorrelations
  through a sample-size-based cap, even after a weak lag. It cannot lower
  variance below the independent-return estimate.
- **Adaptive response speed**: older returns lose weight according to later
  moves relative to the asset's own mean absolute return. Local efficiency
  speeds up decay in clean trends and slows it in chop. One jump advances
  the decay by at most three typical moves. Every drawn bar still counts.
- **Evidence and hold bands**: entry still needs score ≥ 0.25 and t ≥ 1.96;
  hold needs score ≥ 0.15 and t ≥ 1.0, within 10 bars of an entry. The payload
  says `held: true`. Prefixes come from the same drawn series.
- **Own-volatility regression**: the regression diagnostic is normalized by
  realized volatility instead of a fixed 30% window move.
- **Whole window**: every drawn bar counts. Fewer than 3 returns cannot carry
  a drift test; short samples face a Student-t correction. Version 6 has no
  holdout audit yet.
- **Cache version**: sweep caches end in `:t7`; previous verdicts cannot seed
  the current label.
- **Real time**: Binance keeps the forming day as its newest bar
  (`liveLastBar` → `lastBarBasis: "live"`, never from a disk copy); the page
  re-reads the chart every 60 s while `lastBarBasis` is live/pre/after
  (`CHART_LIVE_TTL`), 15 min otherwise, and at once when the tab returns.
- **Pullback tag (2026-11-16)**: `trend.pullback` → payload/row field
  `pullback`: a labelled window whose close is past the close 10 bars ago the
  wrong way and on the wrong side of its 20-bar mean. The badge and the recent
  row read "Bullish, pulling back" / "Bearish, bouncing". A tag only: it never
  changes a label (21% of labelled windows). See `docs/trend-call.md`.
- New payload fields: `significance` (drift t; ±99 for a series every bar
  of which moved one way), `held`, confidence `holding`.
- **Per-series calibration:** adapt to each price series, not its asset class; same-class names differ (META vs AAPL). PSE target: net win rate ≥40%, average win/loss ≥3:1.
- **`trend_v1.py` is frozen** and used only by the research modules
  (`forecast_validation`, `market_forecasts`, `pse_backtest`,
  `pse_bull_fund_bear_research`, `research_judgment`), whose fitted bins are
  on its score scale. Never use it for a label.
- **One label, moving points (2026-12-28, `reversal.py`)**: PSE, Ondo, coin,
  `OWN`, USD/PHP charts use `reversal.apply`, not the version 6 label; others keep
  `trend.classify`. Buy on bullish, sell at the first other label. Rules per
  market and range in `RULES`; every label site and `static/reversal.js` share
  one replay. No 2nd signal line. User rule: bullish, the neutral point
  may rise, never fall; bearish, fall, never rise (`reversal.settle`). Test: `lab/reversal_backtest.py`. Cache `:t7`.
- **Never delete `docs/long-term-test.md`** (holdout due after 2026-12-30).
- `export/trend.js` mirrors it; `python3 export/verify_parity.py` → 411
  cases, 0 mismatches.

## Feature notes (full text in `docs/agent-notes-history.md`)

**Peso odds:** `probability.asset_class` maps Ondo
`Tokenized stock` / `Tokenized ETF` (peso share tokens, NYSE-week bars) to
`token_stock` (0.20% swap cost, weekday calendar), `Intelligent portfolio` to
`token` (calendar days), and source `PSE Edge` to `pse` (1.20%). WENPHP, PGPHP,
DISPHP, NEARPHP, MAG7XPHP, EDGE:GLO and EDGE:DDPR now carry `profitProbability`;
short series answer null.

**Ondo peso scan (2026-12-23):** the recent-assets table scans every Ondo
shelf asset on its PHP chart (`PGPHP`, `MAG7XPHP`, `USDYPHP`, `OUSGPHP`, ...),
not only the two yield funds. USDY is listed bare under `usdy`; never infer it
is absent from the app from a literal source search. `ondopeso.scan_ttl` keeps
a ticker-spread history lease (1–3 h) for the sweep and warmer while charts
keep their ten-minute TTL; a 429 is remembered until its reset, scans keep a
25-call reserve for charts, and an outage prints one line.

User rules first; keep them: **never draw an old chart** (invariant 6);
**every price line and alarm is told apart** (own colour, own margin tag,
solid = line, dashed + bell = alarm; `static/pricelines.js`); **every click
shows feedback** (`#chartNotice`).

- Ondo overnight price: `ondo_quote.py` (US overnight only, never a bar).
- No-USD crosses: TradingView `FX_IDC`, `fx_charts.py`; hedged socket reads, don't add tries.
- Peso pairs: `wise.py` first, then TradingView / Yahoo; CNY weekend via Coins.
- Close-only alarms: `static/alarms.js` + `notify.py`; sync `pullServerFirings`.
- PSE: `pse_edge.py` (preferred / class B), `pse_live.py` (live price),
  `pse_dividends.py` (ex-dividend "D" ticks).
- Rates strip / against cash / theme / desk mode: `phrates.py`, `static/rates.js`.
- Page extras: `static/glance.js`, `deskextras.js`, `desksuggest.js`, `deskpack.js`.
- Five extras (2026-12-11): `flip.py` (flip price: where the newest close
  would change the badge, dotted grey line, `out["flip"]`), `static/together.js`
  (holdings "move together" tiles), staying-power pills in `static/labelstrip.js`,
  `holdout.py` + `static/holdout.js` (`/api/holdout` countdown pill),
  `static/install.js` + `static/sw.js` (install button; the worker stores nothing).
- Five more (2026-12-11): stop price in the buy planner (`pseStopLoss`,
  `stopPillParts`), flip-price alarm bells (`flipBellSpecs`, close-only),
  `static/sharecard.js` (chart PNG, drops price lines and alarms),
  `static/wika.js` (Filipino words, wraps phrase functions, English default),
  `static/movers.js` (top five 1D moves as bars).
- Three label points: `flip.levels`, `reversal.ahead` (`docs/trend-call.md`).
- None of these touch `trend.classify`.
- **Save all (CSV)** (2026-12-13): `static/exportall.js`, one file with the
  watchlist, move-together pairs and price alarms.

## Layout (2026-11-16) — read this before looking for a file

- `server.py` was split. It is still the core (caches, Yahoo proxy, chart building,
  the Philippine and recent sweeps) and **re-exports** the moved names, so
  `server.<name>` and `mock.patch.object(server, ...)` still work. Moved out:
  `moli_client.py`, `warm.py`, `netwatch.py`, `watchlist.py`, `http_handler.py`
  (handler + `main`). The moved modules reach back through `import server as S`;
  run as a script, `server.py` registers itself as `server` so there is one copy.
  A name a moved module *rebinds* (`_watch_online`, `_watch_union`, `_row_thread`)
  is **not** re-exported; read it from its own module (`netwatch._watch_online`).
- **Second pass, same day.** Out of `server.py`: `sweeps.py` (both background
  sweeps and their state), `yahoo_chart.py` (bars, sessions, live print,
  `yahoo_is_wrong`), `fx_charts.py`, `search_rank.py`. Out of `recent.py`:
  `recent_rows.py` (one function per market) and `recent_note.py`, through
  `import recent as R`. In these six, every function body reads the old module's
  names as `S.x` / `R.x` and rebinds state as `S._bullish_thread = ...`, so all
  their names **are** re-exported and `patch.object(server, ...)` reaches them.
  `server.py` keeps the caches and the warm-up.
- **Third pass, 2026-11-18**, same `S.x` / `P.x` pattern, all re-exported:
  `chart_route.py` (`chart_key`, `chart_data`) out of `server.py`; `pse_bars.py`
  (socket scripts, `history_many`, chart builders) out of `pse.py`, which keeps
  the universe, search, constants and runners.
- **2026-11-20**: `memo.py` (`cached`, `_stamp_copy`, `is_transient`) out of
  `server.py`, same `S.x` pattern; the memo's state stays in `server.py`.
  `sourcestats.py` tallies every source call (wrap new fetches in
  `sourcestats.timed(url)`); `/api/sources` + `status.html`. See `docs/source-status.md`.
- `faults.note(where, exc)` goes in any `except` that carries on past a failure:
  one console line per kind of failure per ten minutes. No bare `pass`.
- `research/market-history*.json` are kept gzipped; `lab/bigjson.BigJson` reads
  and writes them (first read ~13 s, once per server run).
- **2026-12-11**: `static/tables.js`, `watchlist.js` and `desk.js` each have a
  second half (`tables-leaning.js`, `watchlist-order.js`, `desk-watch.js`)
  loaded right after them; tests read both halves. `research/` files are live
  inputs (the research-judgment route reads them), so do not trim them.
- `index.html` is markup only. Code is in `static/*.js` (plain scripts, order
  matters, see the tags) and `static/app.css`. The handler serves only the page
  and `static/`.
- Research code is in `lab/`, all tests in `tests/`, data in `research/`.
  `labpath.py` / `lab/_paths.py` / `tests/__init__.py` put the folders on
  `sys.path`. **Run tests with `python3 run_tests.py`** (full suite + parity).
- Do not run a `lab/` script: it rewrites its report in `research/`.
- `quality.py` flags bad bars on rows and charts (informational only). `nasdaq_bars.py`
  is the US fallback when Yahoo/Moli gives no answer at all (never for Yahoo's 404);
  such rows carry `source: "Nasdaq"`. `payload["markets"]` is the per-market status
  (live / partial / fallback / offline). `diskcache` is capped by files and bytes.
- `check_publish.py` scans for the account name without containing it.
- Port 8000 may already be held by the user's own server (a copy under Documents).
  Do not kill it; test on another port, `python3 server.py 8123`, and kill by
  `pkill -f "server.py 8123"`.

## Start the server only to check something, and stop it afterwards

`python3 server.py` is a verification tool, not a service. **Every time you start
it — to curl an API route, to read the rendered page through Moli, to take a
screenshot — shut it down again before you report back.** The user runs the page
in their own browser when they want it; a stray process on port 8000 also keeps a
background sweeper hitting upstream on its own.

```sh
pkill -f "server.py"          # argv is ".../Python server.py", not "python3 server.py"
sleep 2
curl -s -m 2 -o /dev/null -w "%{http_code}\n" http://127.0.0.1:8000/ \
  || echo "port closed"       # 000 / "port closed" means it is really down
```

Kill by `server.py` — patterning on `python3 server.py` matches nothing and the
server keeps running. Check the *port*, not only `pgrep`: a process mid-shutdown
can still be listed and still answer. If the user explicitly asks for it to stay
up ("leave it running so I can look"), that instruction wins — but then say which
port it is on.

## Files

| File | Role |
|---|---|
| `server.py` | Core: caches, Yahoo proxy, warm-up (`chart_data` is in `chart_route.py`; see Layout above for what moved out). `http_handler.py` has the routes: `/api/chart`, `/api/search`, `/api/top`, `/api/bullish`, `/api/cryptobull`, `/api/recent`, `/api/health`, `POST /api/watch`. |
| `trend.py` | The classifier. `classify(closes, volumes)` → bullish/bearish/neutral + score. Version 2: enter score ≥ 0.25 and t ≥ 1.96, hold ≥ 0.15 / t ≥ 1.0 for 10 bars, whole window, ramp-weighted. `trend_v1.py` is the frozen research copy. |
| `onset.py` | **The shared "since when" walk.** One window, one label, one answer to *when did this turn?* |
| `recent.py` | **The combined "recently bullish assets" table** — US stocks, Philippine stocks, crypto, US Treasury futures, Philippine bond yields, Philippine funds, each dated. |
| `rates.py` | **The US Treasury futures curve** — the contracts, their search rows and synonyms, the bare-ticker chart alias, and the quote precision. |
| `phfunds.py` | **The 47 Philippine funds** — daily NAVPU from TOAP's UITF register, PIFA's NAV history and BPI Wealth's own fund pages — and the chart a fund row opens. |
| `tv.py` | The Philippine government bond yields — which TradingView symbols they are, and their daily bars. |
| `bullish.py` | The Philippine sweep: every PSE name that is bullish now, dated to the bar its run began on. |
| `pse.py` | PSE universe (TradingView scanner) and bars (TradingView chart socket, browser-backed) — `history_many` is the socket `tv.py` borrows. |
| `markets.py` | The two most-traded tables and the PSE board-lot table; `us_universe()` is the US universe for the recent table. |
| `crypto.py` / `cryptobull.py` | Coin identity (CoinGecko) and bars (Binance); the 24-hour most-traded crypto table. |
| `ecb.py` | ECB reference rates (via Frankfurter) for currency crosses Yahoo fabricates. |
| `coinsph.py` | Coins.ph USDC/PHP daily bars: the peso pair's Saturdays and Sundays. |
| `phpcoins.py` | `BTC-PHP` and other peso coins: dollar close x the day's rate (BSP, then Wise, Coins.ph at weekends). `research/bsp-usdphp.json` is a saved copy (read 2026-12-13); BSP lists on date D the previous banking day's figure. `export_php_coins.py` writes the CSV. |
| `ondopeso.py` | Ondo assets in pesos (`MCDPHP`, no dash): `primaryMarketPrice` from app.ondo.finance `/api/v2/` (asset list 6 h, one history per chart, 500 calls/hour with a spread scan lease and 429 backoff) x the peso rate. |
| `ondo.py` / `ondolist.py` | The Ondo token Yahoo cannot spell (OUSG) and its `ONDO:` chart; which assets app.ondo.finance lists, the shelf both tables scan. |
| `us_bars.py` | The stored year of US daily bars: the month-over-year merge and the closed-market check. |
| `faults.py` | `note(where, exc)`: quiet failures said once on the console. |
| `market_days.py` | NYSE and PSE holidays; only the sweep paces read them. |
| `diskcache.py` | Durable on-disk copy of every upstream answer under `.cache/`. |
| `index.html` + `static/` | The frontend: markup, then `app.css` and the plain scripts. |

## Invariants — do not break these

1. **One definition of "bullish".** `reversal.py` for those four, else `trend.classify`, on the window the chart
   draws (90 days / ~63 daily bars). There is no second classifier. A table row
   and the chart its click opens must be the same series, range and verdict.
   Each range has its own bullish list (`ranges.py`); a row click sets its range.
   The chart's newest bar carries the extended-hours price where the source has
   one, patched in `yahoo_bars` so the badge and the row both score it. The chart
   also re-reads itself every 15 minutes (`CHART_TTL` in `index.html`).
2. **One definition of "since when".** It is `onset.py`. `bullish.py` and
   `recent.py` both ask it there. Two copies of the walk are two answers that
   disagree at the edges — that is exactly why `onset.py` was extracted.
3. **A missing fetch is not a negative verdict.** A ticker that did not answer is
   counted as missing and left out; treating an outage as "not bullish" would put
   an outage in the table as a fact about the stock.
4. **A run that reaches past the fetched history is `censored`** — "bullish for at
   least this long" — never dated to the oldest bar fetched.
5. **A run is measured in bars, not days.**
6. **Never draw an old chart** (user rule 2026-12-03). Hide it until the latest
   data is confirmed; no saved copy, even with a date on it.
7. **Never report git state.** Say which files are on disk and what the user must
   do; commits are not part of the conversation.

## Recently bullish assets (built 2026-10-29)

**One table across six markets** — US stocks, Philippine stocks, crypto, the US
Treasury futures, the Philippine government bond yields and the Philippine funds —
every row dated to the day its current run began, sorted **newest-turn first**.

- `recent.py` builds it, `server.py` sweeps it, `/api/recent` serves it,
  `index.html` draws it in `<section class="leaders recent">`.
- **One list per range (2027-01-01)**: 3mo is the main scan; `ranges.py` builds
  1mo, 6mo, 1y, 2y, 5y after it on its own thread (`/api/recent?range=1y`,
  `static/tables-ranges.js`), same builders with `span=`. Old US bars:
  `deepbars.py`, once a day. Histories shorter than the range are left out and
  counted. Alarms, desk and digest read the 3mo list only.
- **Scan speed**: peso rows read the chart of their own range. Never read the
  `1y` one for the 3mo list: it costs one web page per share (108 s vs 17 s).
- Columns: **Market · Asset · Direction · Since · Run · Price**.
- `spark` (2026-11-23): `onset` ships the window's closes; rows carry them and
  the 3-month cell draws them (`sparkline` in `static/watchlist.js`); the
  leaning table (`onset.leaning`) draws its line in the price cell. A disk
  copy from before has none, and the row then draws no line.

### How each market's bars are obtained

| Market | Source | Note |
|---|---|---|
| US stocks | Yahoo daily bars **through Moli** | `server.fetch_us_bars()`, `RECENT_BATCH = 20` per browser run, the Ondo shelf (474 names, 24 runs, ~22–28 s), judged on one year of bars. The year is stored (`us_bars.py`); see below. Plain HTTP clients get a 429 — never replace Moli with `curl`/`urllib` here. |
| Philippine stocks | the existing bullish sweep's rows | Reused from the sweep `server.py` already keeps warm (`bullish_state().get("rows")`). **No second sweep** — re-sweeping would make this table fresher than the sweep it is built from. |
| Crypto | Binance daily bars | `crypto.try_chart`, `CRYPTO_LIMIT = 25`, `CRYPTO_WORKERS = 8`. Plain HTTPS to Binance works. |
| Philippine bonds | TradingView chart socket | `TVC:PH02Y`, `TVC:PH05Y`, `TVC:PH10Y` via `tv.py` → `pse.history_many`. |
| US Treasury futures | Yahoo daily bars, same Moli path | `rates.CONTRACTS` — the seven contracts (ZT…UB), a fixed list rather than a ranking. A second `fetch_us_bars` call for 7 symbols. |
| Philippine funds | `phfunds.py`, plain HTTPS | 47 funds with no ticker: TOAP `uitf.com.ph` (`bank_id=3`), PIFA's NAV history, BPI Wealth's graph model for the four PERA funds. **No browser.** |

`recent.scan` takes `fetch_us_bars` as an **injected callable** (the browser lives
in `server.py`, which imports `recent.py`) — that keeps the module testable
without a browser. Legs run in lanes (browser legs share one): ~17 s.

### Stored US year, and the closed-market pace (2026-11-16)

- `us_bars.py` keeps each name's year of bars (one disk record,
  `recent:usbars:v1`, ~3.4 MB). A sweep asks Yahoo for `1mo` and
  `us_bars.merge` lays it over the stored year **by exchange day**; the full
  `1y` is asked once a day, or at once when the overlap's closes differ, a day
  is missing, or fewer than 3 stored bars are confirmed. Bars are stored, never
  rows: the walk re-runs every sweep.
- This saves **download (~7x), not time**: a browser run costs ~1 s whatever
  the span. A failed month is still an outage (Nasdaq fallback or missing) —
  stored bars are never served in place of an answer that did not come.
- While New York is closed (outside 04:00–20:00 weekdays), a name read 15 min
  or more after the close is re-read **hourly**, not every sweep
  (`us_bars.settled`). Futures (`=F`) are always read.
- The Philippine sweep waits `bullish_pause()`: `BULL_TTL` from the bell to 20
  min past the close, else hourly (never past the next 9:30).
- Holidays (`market_days.py`, 2026-11-18) only slow these two paces. NYSE by
  fixed rules (tested against nyse.com 2026–28); PSE from TradingView's
  `session_holidays`, saved from any PSE socket read. An unlisted day reads open.
- `diskcache.prune` deletes `<hash> 2.json` duplicates (Finder/sync copies).
- `run_tests.py` points `APD_CACHE_DIR` at a temp folder; tests that call
  `fetch_us_bars` start with `us_bars.reset()`.

### Bond yields read the other way, and say so

The classifier reads the yield, but direction and score are inverted to reflect
the usual price movement of an existing fixed-rate bond:

- A **rising** yield → `Bearish (yield rising)`.
- A **falling** yield → `Bullish (yield falling)`.
- A neutral yield → `Neutral (yield flat)`.
- The date and run track the underlying yield trend. The price direction is
  inferred from yield, not measured from a bond-price chart.
- Bond rows follow the same rule as every other market: only a falling yield is
  a row (changed 2026-10-31 — a rising yield is a falling bond price, and a flat
  one has no run to date).
- Bond rows open a chart (since 2026-10-31): `tv.chart` draws the same yield
  series the row was judged on, with the badge reversed to the bond price.


### The sweep is a background job, not a route

- `RECENT_KEY = "recent:scan"` on disk, `RECENT_TTL = 900` s.
- `recent_loop()` runs on the refresh thread; `recent_state()` never blocks and the
  payload is **replaced wholesale**, never mutated, so a reader cannot see it change
  mid-render.
- The row warmer (`warm_rows_loop`) reads the recent table too, through
  `due_rows(..., recent=...)`, so a row it lists stays retrievable offline like any
  other table's row. Bond charts are warmed too (`_warm_batch_bonds`).
- **The sweeps keep running with no page open, on purpose** (user rule
  2026-11-16: "there is a reason that's there"). Do not pause, slow or gate
  them on page activity, and do not propose it.
- `seed_recent()` hydrates from disk at startup, so an offline start still has rows
  (the note then reads "— source offline").
- A failed refresh leaves the previous rows on screen with the failure in the note;
  it never clears the table. Same contract as the Philippine sweep.

## Data-source gotchas (hard-won — re-read before changing any fetch)

- **Yahoo** → Moli only. `curl`/`urllib` → HTTP 429. `server.moli_get` /
  `moli_batch_get` keep the true status code by calling the API from inside a
  Yahoo-origin page.
- **TradingView bond symbols need the zero padding**: `TVC:PH02Y`, `TVC:PH05Y`,
  `TVC:PH10Y`. `TVC:PH5Y` is not the instrument.
- **Binance** → plain HTTPS is fine (`data-api.binance.vision` mirror).
- **ECB** → Frankfurter API, no key.
- **Philippine listings** are not on Yahoo at all — they come from the TradingView
  scanner and the chart socket.
- **Philippine funds** are on neither — three plain-HTTPS registries
  (`phfunds.py`), and their raw series is calendar-padded. PIFA also closes the
  connection when several of its ~2 MB pages are read at once.

## Verifying a change

```sh
# 1. restart the server, then:
curl -s http://127.0.0.1:8000/api/recent | python3 -m json.tool | head -40
# expect 45 rows, errors {}, and the three bond tenors with stale=0

# 2. front end: syntax check and a live DOM read
node --check <extracted js>
export PATH="$HOME/.local/bin:$PATH"
moli fetch --eval-file /tmp/eval-recent.js --wait domstable "http://127.0.0.1:8000/"
```
