#!/usr/bin/env python3
"""Backtest the improved one-month Ondo rule on native and peso marks.

Reads .cache/ondo:history:* and uses the frozen ONDO_1MO rule in
adaptive_payoff. The peso basis converts each dollar mark at the saved BSP
daily USD/PHP rate. Every valid trade, including open marks, is kept.
Writes research/ondo-one-month-backtest.json when run directly.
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
REPORT = ROOT / "research" / "ondo-one-month-backtest.json"
SPAN = "1mo"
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


DAY = 86400
CARRY_DAYS = 8


def carried_rate(rates, stamp):
    """BSP rate for a UTC day, carried over weekends and holidays."""
    day = int(stamp) - int(stamp) % DAY
    for back in range(CARRY_DAYS):
        rate = rates.get(day - back * DAY)
        if rate:
            return rate
    return None


def php_jobs(jobs, rates=None):
    """Convert native dollar Ondo marks into peso marks at BSP's daily rate."""
    if rates is None:
        import phpcoins
        rates = phpcoins.bsp_rates()
    out = []
    for symbol, _market, opens, closes, stamps, cost, short in jobs:
        rows = []
        for i, stamp in enumerate(stamps):
            rate = carried_rate(rates, stamp)
            if rate and closes[i] > 0:
                rows.append((int(stamp), closes[i] * rate))
        if len(rows) < 40:
            continue
        ss = [r[0] for r in rows]
        cc = [r[1] for r in rows]
        out.append((symbol, "ondophp", cc, cc, ss, cost, short))
    return out


def trade_rows(jobs):
    """Run the frozen rule over a list of jobs, keeping every valid trade."""
    rows = []
    plan = payoff.PLANS[SPAN]
    for _symbol, _market, opens, closes, stamps, cost, _short in jobs:
        for trade in payoff._pse_label_trades(
                closes, opens, stamps, plan, cost, spec=SPEC):
            rows.append((trade["net_r"], trade["reason"],
                         int(stamps[trade["signal_index"]])))
    return rows


def build_report(jobs=None, rates=None):
    if jobs is None:
        jobs, meta = payoff._load_ondo()
    else:
        meta = {"symbols": len(jobs), "source": "injected"}
    rows = trade_rows(jobs)
    peso_jobs = php_jobs(jobs, rates=rates)
    peso_rows = trade_rows(peso_jobs)
    return {
        "built_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "method": {
            "span": SPAN,
            "spec": SPEC,
            "plan": payoff.PLANS[SPAN],
            "round_trip_cost": payoff.COST["ondo"],
            "fill": "Signal close, next close. Open marks pay entry cost only.",
            "native_basis": "cached app.ondo.finance primaryMarketPrice (USD)",
            "ondophp_basis": "native marks x saved BSP daily USD/PHP rate",
            "status": "Historical backtest; not a forecast.",
        },
        "sources": dict(meta, peso_series=len(peso_jobs)),
        "all_trades": summarize(rows),
        "ondophp_trades": summarize(peso_rows),
        "combined_trades": summarize(rows + peso_rows),
    }


def main():
    report = build_report()
    REPORT.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    for name, stats in report.items():
        if name.endswith("_trades"):
            print(f"{name}: trades={stats['trades']} "
                  f"mean={stats.get('mean_net_pct')}% "
                  f"win={stats.get('win_rate')} payoff={stats.get('payoff')} "
                  f"trim1={stats.get('mean_net_pct_without_best_1pct')}%")


if __name__ == "__main__":
    main()
