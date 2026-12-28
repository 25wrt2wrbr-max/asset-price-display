#!/usr/bin/env python3
"""Backtest the 1y Ondo rule on converted share prices and native tokens.

Token history is too short for a 1y range, so the main result uses saved
Yahoo share prices for the current Ondo shelf (a proxy). The rule was picked
on trades closed before 2024; trades opened from 2024 on are the holdout.
Peso figures use BSP's saved daily rate, which starts in 2021.
Writes research/ondo-one-year-backtest.json.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import adaptive_payoff as payoff
import ondo_one_month_backtest as one_month
from ondo_six_month_backtest import summarize

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "research" / "ondo-one-year-backtest.json"
SPAN = "1y"
SPEC = payoff.LABEL_RULES[("ondo", SPAN)]
CUT = int(dt.datetime(2024, 1, 1, tzinfo=dt.timezone.utc).timestamp())


def share_jobs(rates=None):
    """Share prices for the shelf, in dollars and at the BSP peso rate."""
    import diskcache
    import ondo_long_proxy as proxy
    import ondolist
    import phpcoins
    record = diskcache.load(ondolist.CACHE_KEY)
    if record is None:
        raise SystemExit("Cannot run: cached Ondo shelf is missing or expired.")
    bars = proxy.prepare_stocks(record[1], proxy.extended_data(), proxy.shelf_extra())
    rates = phpcoins.bsp_rates() if rates is None else rates
    return convert(bars, rates)


def convert(bars, rates):
    usd, peso = [], []
    cost = payoff.COST["ondo"]
    for symbol, rows in sorted(bars.items()):
        stamps, opens, closes = (list(x) for x in zip(*rows))
        usd.append((symbol, "ondo", opens, closes, stamps, cost, False))
        priced = [(s, o * rate, c * rate) for s, o, c in rows
                  if (rate := one_month.carried_rate(rates, s))]
        if priced:
            stamps, opens, closes = (list(x) for x in zip(*priced))
            peso.append((symbol, "ondophp", opens, closes, stamps, cost, False))
    return usd, peso


def job_rows(job):
    """(net, reason, signal stamp, exit stamp) for every valid trade."""
    _symbol, _market, opens, closes, stamps, cost, _short = job
    return [(t["net_r"], t["reason"], int(stamps[t["signal_index"]]),
             int(stamps[t["exit_index"]]))
            for t in payoff._pse_label_trades(
                closes, opens, stamps, payoff.PLANS[SPAN], cost, spec=SPEC)]


def split(rows):
    """All trades, those closed before the cut, and those opened after it."""
    return {
        "all_trades": summarize([r[:3] for r in rows]),
        "picked_on_closed_before_2024": summarize([r[:3] for r in rows if r[3] < CUT]),
        "holdout_opened_from_2024": summarize([r[:3] for r in rows if r[2] >= CUT]),
    }


def build_report(shares, tokens, mapper=map):
    def run(jobs):
        return [row for rows in mapper(job_rows, jobs) for row in rows]
    usd, peso = shares
    return {
        "built_at": dt.datetime.now(dt.timezone.utc).astimezone().isoformat(),
        "method": {
            "span": SPAN, "spec": SPEC,
            "round_trip_cost": payoff.COST["ondo"],
            "share_basis": "Proxy: saved Yahoo share prices, next-open fill.",
            "token_basis": "Native Ondo marks, next-close fill.",
            "peso_basis": "Same prices x saved BSP daily USD/PHP rate.",
            "selection": "Best of 256 rules on trades closed before 2024.",
            "limits": "Uses today's shelf, so past failures and delistings are "
                      "missing. Dollar and peso trades overlap.",
            "status": "Historical backtest; not a forecast.",
        },
        "sources": {"share_series": len(usd), "share_peso_series": len(peso),
                    "token_series": len(tokens)},
        "share_usd": split(run(usd)),
        "share_php": split(run(peso)),
        "token_usd": split(run(tokens)),
        "token_php": split(run(one_month.php_jobs(tokens))),
    }


def main():
    tokens, _meta = payoff._load_ondo()
    with ProcessPoolExecutor(max_workers=8) as pool:
        report = build_report(share_jobs(), tokens, mapper=pool.map)
    REPORT.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n",
                      encoding="utf-8")
    for basis in ("share_usd", "share_php", "token_usd", "token_php"):
        for part, s in report[basis].items():
            print(basis, part, {k: s.get(k) for k in (
                "trades", "mean_net_pct", "win_rate", "payoff",
                "mean_net_pct_without_best_1pct")})
        print("  years", {y: (v["trades"], round(v["mean_net_pct"], 1))
                          for y, v in report[basis]["all_trades"].get("by_year", {}).items()})


if __name__ == "__main__":
    main()
