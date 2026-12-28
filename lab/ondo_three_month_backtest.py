#!/usr/bin/env python3
"""Backtest the improved three-month Ondo rule on cached native marks.

Uses the frozen ONDO_3MO rule in adaptive_payoff on
.cache/ondo:history:*. Every valid trade is kept.
Writes research/ondo-three-month-backtest.json when run directly.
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

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "research" / "ondo-three-month-backtest.json"
SPAN = "3mo"
SPEC = payoff.LABEL_RULES[("ondo", SPAN)]


def summarize(rows):
    """rows: (net_fraction, reason, signal_stamp). Pure and offline."""
    nets = [row[0] for row in rows]
    n = len(nets)
    if n == 0:
        return {"trades": 0}
    wins = [x for x in nets if x > 0]
    losses = [-x for x in nets if x < 0]
    trimmed = sorted(nets)[:-max(1, math.ceil(n * 0.01))]
    top3 = sorted(nets)[:-3] if n > 3 else trimmed
    by_year = defaultdict(list)
    for net, _reason, stamp in rows:
        year = dt.datetime.fromtimestamp(stamp, dt.timezone.utc).year
        by_year[year].append(net)
    reasons = defaultdict(int)
    for _net, reason, _stamp in rows:
        reasons[reason] += 1
    return {
        "trades": n,
        "closed": sum(1 for _net, _r, _s in rows if _r != "mark"),
        "mean_net_pct": round(100 * statistics.mean(nets), 4),
        "win_rate": round(len(wins) / n, 4),
        "payoff": round(statistics.mean(wins) / statistics.mean(losses), 4)
                  if wins and losses else None,
        "profit_factor": round(sum(wins) / sum(losses), 4) if losses else None,
        "mean_net_pct_without_best_1pct": (
            round(100 * statistics.mean(trimmed), 4) if trimmed else None),
        "mean_net_pct_without_top_3": (
            round(100 * statistics.mean(top3), 4) if top3 else None),
        "by_year": {
            str(year): {"trades": len(values),
                        "mean_net_pct": round(100 * statistics.mean(values), 4)}
            for year, values in sorted(by_year.items())},
        "exit_reasons": dict(sorted(reasons.items())),
    }


def build_report(jobs=None):
    if jobs is None:
        jobs, meta = payoff._load_ondo()
    else:
        meta = {"symbols": len(jobs), "source": "injected"}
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
            "round_trip_cost": payoff.COST["ondo"],
            "fill": "Signal close, next close. Open marks pay entry cost only.",
            "status": "Historical backtest on cached native Ondo marks; not a forecast.",
        },
        "sources": meta,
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
