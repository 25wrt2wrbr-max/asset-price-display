#!/usr/bin/env python3
"""Backtest the improved 3mo crypto volatility-stop rule on Binance daily bars.

Uses the frozen CRYPTO_3MO rule in adaptive_payoff on the 52 CoinGecko
top-100 coins with Binance daily bars from the Dec 27 report universe.
Every valid trade is kept. Writes research/crypto-three-month-backtest.json.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path

import adaptive_payoff as payoff
import crypto

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "research" / "crypto-three-month-backtest.json"
SPAN = "3mo"
SPEC = payoff.LABEL_RULES[("crypto", SPAN)]
COVERAGE = ROOT / "research" / "adaptive-payoff-pse-ondo-crypto.json"


def summarize(rows):
    """rows: (net_fraction, reason, signal_stamp). Pure and offline."""
    nets = [row[0] for row in rows]
    n = len(nets)
    if n == 0:
        return {"trades": 0}
    wins = [x for x in nets if x > 0]
    losses = [-x for x in nets if x < 0]
    trimmed = sorted(nets)[:-max(1, math.ceil(n * 0.01))]
    by_year = defaultdict(list)
    for net, _reason, stamp in rows:
        year = dt.datetime.fromtimestamp(stamp, dt.timezone.utc).year
        by_year[year].append(net)
    reasons = defaultdict(int)
    for _net, reason, _stamp in rows:
        reasons[reason] += 1
    return {
        "trades": n,
        "mean_net_pct": round(100 * statistics.mean(nets), 4),
        "win_rate": round(len(wins) / n, 4),
        "payoff": round(statistics.mean(wins) / statistics.mean(losses), 4)
                  if wins and losses else None,
        "profit_factor": round(sum(wins) / sum(losses), 4) if losses else None,
        "mean_net_pct_without_best_1pct": (
            round(100 * statistics.mean(trimmed), 4) if trimmed else None),
        "by_year": {
            str(year): {"trades": len(values),
                        "mean_net_pct": round(100 * statistics.mean(values), 4)}
            for year, values in sorted(by_year.items())},
        "exit_reasons": dict(sorted(reasons.items())),
    }


def load_jobs():
    covered = json.loads(COVERAGE.read_text())["coverage"]["crypto"]
    kept = set(covered["missing_or_short"]) | set(covered["pegged_left_out"])
    idx = crypto.identity_index()
    pairs = crypto.binance_pairs()
    seen = set()
    jobs = []
    for row in idx.get("ordered") or []:
        symbol = str(row.get("symbol") or "").upper()
        rank = row.get("rank")
        if symbol in seen or symbol in payoff.STALLS or symbol in kept:
            continue
        if not isinstance(rank, int) or rank > 100 or rank < 1:
            continue
        seen.add(symbol)
        ticker = symbol + "USDT"
        if ticker not in pairs:
            continue
        try:
            raw = crypto._binance_bars(ticker, "1d", 2000)
        except Exception as exc:
            payoff.faults.note("crypto_three_month_backtest", exc)
            raw = None
        bars = payoff._bars_from(raw, 1000.0)
        if len(bars) < 40:
            continue
        stamps = [r[0] for r in bars]
        opens = [r[1] for r in bars]
        closes = [r[2] for r in bars]
        jobs.append((symbol, "crypto", opens, closes, stamps,
                     payoff.COST["crypto"], False))
    return jobs


def build_report(jobs=None):
    if jobs is None:
        jobs = load_jobs()
    rows = []
    traded = set()
    plan = payoff.PLANS[SPAN]
    for symbol, _market, opens, closes, stamps, cost, _short in jobs:
        for trade in payoff._pse_label_trades(
                closes, opens, stamps, plan, cost, spec=SPEC):
            traded.add(symbol)
            rows.append((trade["net_r"], trade["reason"],
                         int(stamps[trade["signal_index"]])))
    return {
        "built_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "method": {
            "span": SPAN,
            "spec": SPEC,
            "round_trip_cost": payoff.COST["crypto"],
            "fill": "Signal close, next session open; open marks pay entry cost only.",
            "status": "Historical backtest on CoinGecko top-100 Binance daily bars; not a forecast.",
        },
        "sources": {"symbols": len(jobs), "source": "Binance daily bars"},
        "traded_symbols": len(traded),
        "all_trades": summarize(rows),
    }


def main():
    report = build_report()
    REPORT.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    stats = report["all_trades"]
    print(f"trades={stats['trades']} mean={stats.get('mean_net_pct')}% "
          f"win={stats.get('win_rate')} payoff={stats.get('payoff')} "
          f"trim1={stats.get('mean_net_pct_without_best_1pct')}%")


if __name__ == "__main__":
    main()
