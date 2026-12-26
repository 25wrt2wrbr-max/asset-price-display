"""Test long-only 6mo, 1y, 2y and 5y rules on non-Ondo shelf stock history.

Underlying USD share bars come from the saved Yahoo extended history plus
`research/ondo-shelf-yahoo-history.json.gz` (collected through Moli). Prints
JSON to stdout. No network calls or cache writes. A fixed positive shares-
per-token ratio cancels from returns and scale-free signals.
"""

from __future__ import annotations

import datetime as dt
import gzip
import json
import math
import statistics

import adaptive_payoff as payoff
import diskcache
import ondolist
from bigjson import BigJson
from markets import yahoo_symbol
from onset import months_back, DAY


SPANS = {"6mo": (126, 40, 63), "1y": (252, 60, 126),
         "2y": (504, 80, 252), "5y": (1260, 120, 252)}
MONTHS = {"6mo": 6, "1y": 12, "2y": 24, "5y": 60}
HISTORY = BigJson(payoff.ROOT / "research" / "market-history-extended.json")
SHELF_HISTORY = payoff.ROOT / "research" / "ondo-shelf-yahoo-history.json.gz"
COST = payoff.COST["ondo"]
_DATA = None


def extended_data():
    global _DATA
    if _DATA is None:
        _DATA = json.loads(HISTORY.read_text())
    return _DATA


def shelf_extra():
    if not SHELF_HISTORY.exists():
        return {}
    with gzip.open(SHELF_HISTORY, "rt", encoding="utf-8") as handle:
        return json.load(handle).get("bars") or {}


def prepare_stocks(shelf, data, extra):
    """Map Yahoo USD share bars onto every shelf stock and ETF ticker."""
    reverse = {}
    for symbol in ondolist.tickers(shelf) + ondolist.portfolios(shelf):
        yahoo = yahoo_symbol(symbol)
        if yahoo:
            reverse[yahoo] = symbol
    merged = {}
    for yahoo, symbol in reverse.items():
        bars = {}
        if data["universe"].get(yahoo) in ("us_equity", "fund"):
            for row in data["bars"].get(yahoo) or ():
                if len(row) < 3:
                    continue
                stamp, opening, close = int(row[0]), row[1], row[2]
                if (opening is not None and close is not None
                        and math.isfinite(opening) and math.isfinite(close)
                        and opening > 0 and close > 0):
                    bars[stamp // DAY * DAY] = (opening, close)
        for row in extra.get(yahoo) or ():
            if len(row) < 3:
                continue
            stamp, opening, close = int(row[0]), row[1], row[2]
            if all(isinstance(v, (int, float)) and math.isfinite(v) and v > 0
                   for v in (opening, close)):
                bars.setdefault(stamp // DAY * DAY, (opening, close))
        if bars:
            merged[symbol] = [(stamp, *bars[stamp]) for stamp in sorted(bars)]
    return merged


def summarize(trades):
    stats = payoff.summarize([trade[0] for trade in trades])
    stats["status"] = "tested" if trades else "cannot run"
    stats["expectancy_R_90"] = payoff._bootstrap(
        [(result, stamp) for result, _, stamp in trades])
    stats["mean_net_pct"] = (
        round(100 * statistics.mean(net for _, net, _ in trades), 4) if trades else None
    )
    wins = [net for _, net, _ in trades if net > 0]
    losses = [-net for _, net, _ in trades if net < 0]
    stats["payoff"] = (round(statistics.mean(wins) / statistics.mean(losses), 4)
                       if wins and losses else None)
    return stats


def test_stock(job):
    symbol, bars = job
    stamps, opens, closes = zip(*bars)
    _lr, _ps, pq = payoff._prefix(closes)
    result = {}
    for span, (window, hold, lookback) in SPANS.items():
        if len(closes) < window + hold + 5:
            continue
        # Independent long-only regime for a converted share-price series:
        # a completed window at a new `lookback`-session high, held up to
        # `hold` sessions with a 3R bracket from trailing volatility.
        trades = []
        t = window
        while t < len(closes) - 2:
            if closes[t] <= max(closes[t - lookback:t]):
                t += 1
                continue
            entry = t + 1
            sigma = payoff._sigma(_ps, pq, t, 20)
            if sigma is not None and sigma * math.sqrt(hold) >= 4 * COST:
                trade = payoff.simulate(opens, closes, entry, hold, sigma, COST, 1.0, 3.0, 1)
                if trade is not None:
                    trade["stamp"] = stamps[t]
                    trades.append(trade)
                    t = trade["exit_index"] + 1
                    continue
            t += 1
        metrics = []
        for trade in trades:
            exit_index = trade["exit_index"]
            exit_price = (opens if trade["reason"].endswith("-gap") else closes)[exit_index]
            net = exit_price / opens[trade["entry_index"]] - 1 - COST
            metrics.append((trade["net_r"], net, trade["stamp"]))
        result[span] = metrics
    return symbol, result


def main():
    shelf_record = diskcache.load(ondolist.CACHE_KEY)
    if shelf_record is None:
        raise SystemExit("Cannot run: cached Ondo shelf is missing or expired.")
    shelf_stamp, shelf = shelf_record
    data = extended_data()
    extra = shelf_extra()
    by_symbol = prepare_stocks(shelf, data, extra)
    native_jobs, _ = payoff._load_ondo()
    stocks = dict(test_stock(job) for job in sorted(by_symbol.items()) if job[1])

    output = {
        "sources": {
            "extended_yahoo": data.get("source"),
            "extended_collected_at": data.get("collected_at"),
            "shelf_yahoo_file": SHELF_HISTORY.name,
            "shelf_yahoo_symbols": len(extra),
            "shelf_fetched_utc": dt.datetime.fromtimestamp(
                shelf_stamp, dt.timezone.utc).isoformat(),
            "matched_shelf_assets": len(by_symbol),
        },
        "round_trip_cost": COST,
        "strategy": (
            "Long only: enter the next open after a 63/126/252-session high "
            "(6mo/1y/2y-5y), bracket 1R stop / 3R target from trailing 20-session "
            "volatility, time stop 40/60/80/120 sessions, including transaction cost."
        ),
        "proxy_basis": (
            "Underlying USD share price times the current shares-per-token ratio, held "
            "constant. Any fixed positive ratio cancels in returns and scale-free "
            "signals, so no ratio values are assumed. Trades use underlying opens and "
            "closes with stock-session windows. They exclude historical ratio changes, "
            "reinvested dividends, actual token fills, spreads and liquidity. "
            "Selection uses the cached current shelf, with no historical listing filter."
        ),
        "spans": {},
    }
    for span, (window, hold, lookback) in SPANS.items():
        months = MONTHS[span]
        native_eligible = [symbol for symbol, _, _, _, stamps, _, _ in native_jobs
                           if stamps[0] <= months_back(stamps[-1], months)]
        cutoff = months_back(int(dt.datetime.now(dt.timezone.utc).timestamp()), months)
        full_history = [symbol for symbol, bars in by_symbol.items()
                        if bars[0][0] <= cutoff + 4 * DAY]
        eligible = {symbol: trades[span] for symbol, trades in stocks.items()
                    if span in trades and trades[span]}
        stats = summarize([trade for rows in eligible.values() for trade in rows])
        stats["traded_assets"] = len(eligible)
        stats["eligible_assets"] = len(stocks) - sum(
            1 for symbol, trades in stocks.items() if span not in trades)
        stats["full_calendar_history_assets"] = len(full_history)
        stats["native_assets_with_full_calendar_history"] = sorted(native_eligible)
        stats["native_stock_and_etf_status"] = (
            "see eligible assets"
            if any(symbol not in payoff.STALLS and symbol in stocks
                   for symbol in native_eligible) else "cannot run"
        )
        output["spans"][span] = stats
    print(json.dumps(output, indent=2))


if __name__ == "__main__":
    main()
