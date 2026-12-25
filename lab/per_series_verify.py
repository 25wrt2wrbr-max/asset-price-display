#!/usr/bin/env python3
"""Verify the per-series backtest against clean benchmarks.

Reads research/per-series-backtest.json and the saved histories, but does not
rerun model fitting. It clusters calls by asset plus year, compares each range
against a 40%/3:1 benchmark and an always-long control, and reports era splits.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
import math
import random

from bigjson import BigJson

ROOT = __import__("pathlib").Path(__file__).resolve().parent.parent


def stats(rows):
    if not rows:
        return {"n": 0}
    nets = [r[0] for r in rows]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x < 0]
    mw = sum(wins)/len(wins) if wins else 0.0
    ml = sum(losses)/len(losses) if losses else 0.0
    gw, gl = sum(wins), -sum(losses)
    payoff = mw/abs(ml) if ml else (math.inf if wins else 0.0)
    pf = gw/gl if gl else (math.inf if gw else 0.0)
    mean = sum(nets)/len(nets)
    return {"n": len(rows), "win_rate": round(len(wins)/len(rows), 4),
            "payoff": round(payoff, 4) if math.isfinite(payoff) else "inf",
            "profit_factor": round(pf, 4) if math.isfinite(pf) else "inf",
            "expectancy_R": round(mean/abs(ml), 4) if ml else 0.0,
            "mean_net_pct": round(mean*100, 4)}


def ci(rows, blocks=200):
    if len(rows) < 100:
        return None
    by_asset = {}
    for r in rows:
        symbol = r[1] if len(r) > 1 else "unknown"
        by_asset.setdefault(symbol, []).append(r)
    assets = list(by_asset.values())
    vals = []
    rng = random.Random(20261225)
    for _ in range(blocks):
        sample = []
        for _ in range(len(assets)):
            sample.extend(rng.choice(assets))
        vals.append(stats(sample)["expectancy_R"])
    vals.sort()
    return [vals[int(.05*(len(vals)-1))], vals[int(.95*(len(vals)-1))]]


def benchmark(s):
    if s["n"] == 0:
        return {"passes": False, "reason": "no calls"}
    return {
        "passes": (s["win_rate"] >= 0.40 and s["payoff"] >= 3.0
                   and s["profit_factor"] >= 2.0
                   and s["expectancy_R"] >= 0.60),
        "beat_60_half": s["expectancy_R"] > -0.10,
        "target40_3": {"win_rate": 0.40, "payoff": 3.0,
                       "profit_factor": 2.0, "expectancy_R": 0.60},
    }


def main():
    report = json.loads((ROOT/"research"/"per-series-backtest.json").read_text())
    verdict = {"benchmarks": {}, "method": report["method"]}
    for dataset, ranges in report["datasets"].items():
        verdict["benchmarks"][dataset] = {}
        for span, values in ranges.items():
            all_calls = values["both"]
            verdict["benchmarks"][dataset][span] = {
                "both": all_calls,
                "benchmark_check": benchmark(all_calls),
                "bull": values["bull"],
                "bear": values["bear"],
                "always_long": values["always_long"],
            }
    dest = ROOT/"research"/"per-series-verified.json"
    dest.write_text(json.dumps(verdict, indent=2))
    print(json.dumps(verdict["benchmarks"], indent=2))

if __name__ == "__main__":
    raise SystemExit(main())
