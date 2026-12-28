#!/usr/bin/env python3
"""Backtest 3mo, 2y and 5y Ondo rules on two separate price bases.

The native basis uses cached app.ondo.finance primaryMarketPrice marks.
The proxy basis uses underlying USD share bars at the current
shares-per-token rate, held constant; those results are labelled
"converted share-price proxy".

Both bases use the frozen trade rules in adaptive_payoff. No classifier is
copied here, no network call is made, and no existing research file is
overwritten. Running this file writes research/ondo-spans-backtest.json.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
import math
import os
import statistics
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import adaptive_payoff as payoff
import diskcache
import ondo_long_proxy as proxy_src
import ondolist

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "research" / "ondo-spans-backtest.json"
SPANS = ("3mo", "2y", "5y")
MIN_TRADES = 30
COST = payoff.COST["ondo"]
DAY = 86400
NATIVE_BASIS = "native Ondo token prices"
PROXY_BASIS = "converted share-price proxy"


def span_needs(span):
    """Bar count a series needs before a span can place a trade."""
    plan = payoff.PLANS[span]
    return plan["span"] + plan["hold"] + 5


def has_enough_bars(span, count):
    """Check the same length rule the frozen trade loop uses."""
    return count >= span_needs(span)


def trade_net_pct(entry, exit_px, cost=COST):
    """Net return fraction of one long trade after the round-trip cost."""
    if entry <= 0 or not math.isfinite(entry) or not math.isfinite(exit_px):
        return None
    return exit_px / entry - 1.0 - cost


def summarize_trades(rows, eligible_assets=0, traded_assets=0,
                     basis=NATIVE_BASIS, min_trades=MIN_TRADES,
                     short_reason=None):
    """Pure summary of (net_r, net_pct) trade pairs.

    A span under the trade floor is marked "cannot run", with the real
    trade statistics kept in `valid_trades`. Missing values are null,
    never a dash.
    """
    pairs = [(row[0], row[1]) for row in rows]
    nets_r = [r for r, _p in pairs]
    nets_pct = [p for _r, p in pairs]
    count = len(pairs)
    core = payoff.summarize(nets_r)
    mean_net_pct = (round(100.0 * statistics.fmean(nets_pct), 4)
                    if pairs else None)
    status = "tested" if count >= min_trades else "cannot run"
    if status == "cannot run":
        reason = short_reason or (
            f"fewer than {min_trades} completed trades on {basis} "
            f"({count} valid trades from {eligible_assets} eligible assets)")
    else:
        reason = None
    result = {
        "basis": basis,
        "converted_share_price_proxy": basis == PROXY_BASIS,
        "status": status,
        "reason": reason,
        "eligible_assets": eligible_assets,
        "traded_assets": traded_assets,
        "trade_count": count,
        "win_rate": core.get("win_rate"),
        "payoff": core.get("payoff"),
        "profit_factor": core.get("profit_factor"),
        "mean_net_pct": mean_net_pct,
        "expectancy_R": core.get("expectancy_R"),
    }
    valid = dict(core)
    valid["trade_count"] = count
    valid["mean_net_pct"] = mean_net_pct
    valid["eligible_assets"] = eligible_assets
    valid["traded_assets"] = traded_assets
    result["valid_trades"] = valid
    return result


def load_native(cache_dir=None):
    """Read cached Ondo daily marks. Keeps the newest record per symbol."""
    folder = Path(cache_dir) if cache_dir is not None else Path(diskcache.dir())
    records = {}
    if folder.exists():
        for path in sorted(folder.glob("*.json")):
            try:
                obj = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            key = obj.get("key") if isinstance(obj, dict) else None
            if not isinstance(key, str) or not key.startswith("ondo:history:"):
                continue
            symbol = key.split(":", 2)[2]
            fetched = float(obj.get("fetchedAt") or 0.0)
            if symbol not in records or fetched > records[symbol][0]:
                records[symbol] = (fetched, obj.get("value") or [])
    series = []
    lengths = []
    for symbol in sorted(records):
        daily = {}
        for bar in records[symbol][1]:
            if not isinstance(bar, (list, tuple)) or len(bar) < 2:
                continue
            try:
                stamp, close = int(bar[0]), float(bar[1])
            except (TypeError, ValueError, OverflowError):
                continue
            if close > 0 and math.isfinite(close):
                daily[stamp - stamp % DAY] = close
        ordered = sorted(daily.items())
        lengths.append(len(ordered))
        if len(ordered) < 40:
            continue
        closes = [c for _s, c in ordered]
        stamps = [s for s, _c in ordered]
        series.append((symbol, "native", closes, closes, stamps))
    lengths.sort()
    meta = {
        "source": "cached app.ondo.finance primaryMarketPrice",
        "cached_series": len(lengths),
        "series_long_enough": len(series),
        "median_bars": lengths[len(lengths) // 2] if lengths else 0,
        "max_bars": lengths[-1] if lengths else 0,
    }
    return series, meta


def load_proxy():
    """Map cached USD share bars onto every current Ondo shelf ticker."""
    shelf_record = diskcache.load(ondolist.CACHE_KEY)
    if shelf_record is None:
        raise SystemExit("Cannot run: cached Ondo shelf is missing or expired.")
    shelf_stamp, shelf = shelf_record
    data = proxy_src.extended_data()
    extra = proxy_src.shelf_extra()
    by_symbol = proxy_src.prepare_stocks(shelf, data, extra)
    series = []
    for symbol in sorted(by_symbol):
        bars = by_symbol[symbol]
        stamps = [row[0] for row in bars]
        opens = [row[1] for row in bars]
        closes = [row[2] for row in bars]
        series.append((symbol, "proxy", opens, closes, stamps))
    meta = {
        "source": "Yahoo USD share bars at the current shares-per-token rate",
        "extended_yahoo": data.get("source"),
        "extended_collected_at": data.get("collected_at"),
        "shelf_yahoo_file": proxy_src.SHELF_HISTORY.name,
        "shelf_fetched_utc": dt.datetime.fromtimestamp(
            shelf_stamp, dt.timezone.utc).isoformat(),
        "matched_shelf_assets": len(by_symbol),
        "series_long_enough": sum(1 for row in series
                                  if has_enough_bars("3mo", len(row[3]))),
    }
    return series, meta


def _series_trades(symbol, kind, opens, closes, stamps):
    """Run the frozen trade books for the three requested spans."""
    lr, ps, pq = payoff._prefix(closes)
    pref = payoff._flags(lr)
    out = {}
    for span in SPANS:
        plan = payoff.PLANS[span]
        if len(closes) < span_needs(span):
            out[span] = []
            continue
        spec = payoff.LABEL_RULES.get(("ondo", span))
        if spec is not None:
            raw = payoff._pse_label_trades(
                closes, opens, stamps, plan, COST, spec=spec)
            out[span] = [(row["net_r"], row["net_r"], row["stamp"])
                         for row in raw]
            continue
        raw = payoff._trades_for("regime", closes, opens, stamps,
                                 lr, ps, pq, pref, plan, COST, False, 21)
        rows = []
        for trade in raw:
            entry_i, exit_i = trade["entry_index"], trade["exit_index"]
            exit_px = (opens if trade["reason"].endswith("-gap")
                       else closes)[exit_i]
            net_pct = trade_net_pct(opens[entry_i], exit_px, COST)
            if net_pct is not None:
                rows.append((trade["net_r"], net_pct, trade["stamp"]))
        out[span] = rows
    return symbol, kind, len(closes), out


def _series_trades_job(job):
    """Unpack one job tuple inside a worker process."""
    return _series_trades(*job)


def _collect_rows(symbol, length, spans, eligible, traded, collected):
    """Add one series' span trades to the running pool."""
    for span in SPANS:
        if has_enough_bars(span, length):
            eligible[span] += 1
        rows = spans[span]
        if rows:
            traded[span].add(symbol)
            collected[span].extend(rows)


def basis_section(series, basis, prefix):
    """Score one basis and build the span summary table."""
    jobs = list(series)
    collected = {span: [] for span in SPANS}
    eligible = {span: 0 for span in SPANS}
    traded = {span: set() for span in SPANS}
    if jobs:
        workers = min(8, max(1, os.cpu_count() or 1), len(jobs))
        if workers == 1:
            done = (_series_trades(*job) for job in jobs)
            for symbol, _kind, length, spans in done:
                _collect_rows(symbol, length, spans, eligible,
                              traded, collected)
        else:
            with ProcessPoolExecutor(max_workers=workers) as pool:
                for symbol, _kind, length, spans in pool.map(
                        _series_trades_job, jobs, chunksize=4):
                    _collect_rows(symbol, length, spans, eligible,
                                  traded, collected)
    spans_out = {}
    for span in SPANS:
        short = None
        if eligible[span] == 0:
            short = (f"cannot run: no {prefix} series has "
                     f"{span_needs(span)} bars for the {span} window")
        spans_out[span] = summarize_trades(
            collected[span], eligible_assets=eligible[span],
            traded_assets=len(traded[span]), basis=basis,
            short_reason=short)
    return {"label": basis, "converted_share_price_proxy": basis == PROXY_BASIS,
            "spans": spans_out}


def build_report(native_series=None, proxy_series=None, native_meta=None,
                 proxy_meta=None):
    """Build the full two-basis report from disk data or injected series."""
    if native_series is None or native_meta is None:
        native_series, native_meta = load_native()
    if proxy_series is None or proxy_meta is None:
        proxy_series, proxy_meta = load_proxy()
    return {
        "built_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "method": {
            "spans": list(SPANS),
            "plans": {span: payoff.PLANS[span] for span in SPANS},
            "round_trip_cost": COST,
            "trade_logic": (
                "Frozen regime book from adaptive_payoff: bullish label "
                "entries and exits where LABEL_RULES apply, otherwise the "
                "regime variant with drift_look 21. No new classifier."),
            "fill": "Signal bar close, next bar open; Ondo marks have no open, so next close is the fill.",
            "min_trades": MIN_TRADES,
            "status_rule": (
                "A span with fewer than 30 completed trades reads 'cannot run' "
                "with a reason; valid trade statistics stay in valid_trades."),
            "native_basis": NATIVE_BASIS,
            "proxy_basis": (
                "Converted share-price proxy: underlying USD share price times "
                "the current shares-per-token ratio, held constant. The fixed "
                "positive ratio cancels in returns and scale-free signals. "
                "Excludes historical ratio changes, reinvested dividends, token "
                "spreads, fills and liquidity."),
            "limits": [
                "Present-day shelf only; no historical listing or delisting filter.",
                "Ondo marks are reference prices, not executable quotes.",
                "Proxy results are not native token trades.",
                "Shared market days make trade outcomes dependent.",
            ],
        },
        "sources": {"native": native_meta, "proxy": proxy_meta},
        "bases": {
            "native": basis_section(native_series, NATIVE_BASIS, "native"),
            "converted_share_price_proxy": basis_section(
                proxy_series, PROXY_BASIS, "share-price proxy"),
        },
    }


def main():
    report = build_report()
    REPORT.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    for basis_name, section in report["bases"].items():
        for span, stats in section["spans"].items():
            print(f"{basis_name} {span}: {stats['status']} "
                  f"trades={stats['trade_count']} "
                  f"eligible={stats['eligible_assets']} "
                  f"expectancy_R={stats['expectancy_R']}")


if __name__ == "__main__":
    main()
