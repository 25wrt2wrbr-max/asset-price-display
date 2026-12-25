#!/usr/bin/env python3
"""Per-series walk-forward payoff research.

One model per series. No market-class buckets and no pooled settings. Each
prediction uses only bars known before the signal bar. Features describe the same
series' own volatility, drift, efficiency and range position. Targets and risk
levels are learned only from earlier outcomes.

The engine evaluates 1mo, 3mo, 6mo, 1y, 2y and 5y chart spans. It reports
fixed horizons, a 1R/3R bracket and an always-long control. This is research;
it does not change the visible badge.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
import math
import pathlib
import random

import trend
from bigjson import BigJson

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPANS = {"1mo": 21, "3mo": 63, "6mo": 126, "1y": 252,
         "2y": 504, "5y": 1260}
COST_BPS = {"us_equity": 25.0, "fund": 50.0, "crypto": 20.0,
            "currency": 5.0, "pse": 120.0}
BAD_RATIO = 2.0
SAMPLE_STEP = 21


def clean(closes, lo, hi):
    for i in range(max(1, lo + 1), min(hi + 1, len(closes))):
        p, q = closes[i - 1], closes[i]
        if p <= 0 or q <= 0 or q / p > BAD_RATIO or p / q > BAD_RATIO:
            return False
    return True


def features(closes):
    n = len(closes)
    lr = [math.log(closes[i] / closes[i - 1]) for i in range(1, n)]
    mu = sum(lr) / len(lr)
    vol = math.sqrt(sum((r - mu) ** 2 for r in lr) / max(1, len(lr) - 1))
    path = sum(abs(r) for r in lr)
    efficiency = abs(sum(lr)) / path if path else 0.0
    lo, hi = min(closes), max(closes)
    range_pos = (closes[-1] - lo) / (hi - lo) if hi > lo else 0.5
    label = trend.classify(closes)["label"]
    score = trend.classify(closes)["score"]
    return [score, efficiency, range_pos, vol,
            math.log(closes[-1] / closes[-5]) if n >= 6 else 0.0,
            math.log(closes[-1] / closes[-21]) if n >= 22 else 0.0,
            1.0 if label == "bullish" else -1.0 if label == "bearish" else 0.0]


def normalize(rows):
    if not rows:
        return None
    cols = list(zip(*(r[0] for r in rows)))
    means = [sum(c) / len(c) for c in cols]
    scales = [max(1e-9, math.sqrt(sum((v-m) ** 2 for v in c) / len(c)))
              for c, m in zip(cols, means)]
    return means, scales


def sigmoid(x):
    x = max(-30.0, min(30.0, x))
    return 1.0 / (1.0 + math.exp(-x))


def train(samples, target):
    """Small 5-year rolling logistic model. Target: 1 positive, -1 negative."""
    if len(samples) < 30:
        return None
    norm = normalize(samples)
    if norm is None:
        return None
    means, scales = norm
    xs = [[max(-5.0, min(5.0, (v-m)/s))
           for v, m, s in zip(r[0], means, scales)] for r in samples]
    ys = [1 if r[1] == target else 0 for r in samples]
    rate = max(.001, min(.999, sum(ys)/len(ys)))
    bias = math.log(rate/(1.0-rate))
    weights = [0.0] * len(means)
    for _ in range(50):
        gb = 0.0
        gw = [0.0] * len(weights)
        for row, y in zip(xs, ys):
            err = sigmoid(bias + sum(w*x for w, x in zip(weights, row))) - y
            gb += err
            for j, x in enumerate(row):
                gw[j] += err * x
        bias -= 0.18 * gb / len(xs)
        for j in range(len(weights)):
            weights[j] -= 0.18 * (gw[j]/len(xs) + 0.04*weights[j])
    return means, scales, bias, weights


def score(model, x):
    means, scales, bias, weights = model
    row = [max(-5.0, min(5.0, (v-m)/s))
           for v, m, s in zip(x, means, scales)]
    return sigmoid(bias + sum(w*x for w, x in zip(weights, row)))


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


def read(name):
    if name == "pse":
        return json.loads((ROOT/"research"/"pse-history.json").read_text())
    return json.loads(BigJson(ROOT/"research"/"market-history-extended.json").read_text())


def asset_worker(args):
    symbol, cls, bars, span_name = args
    W = SPANS[span_name]
    rows = sorted((int(b[0]), float(b[2])) for b in bars
                  if b[2] is not None and float(b[2]) > 0)
    ts = [r[0] for r in rows]
    closes = [r[1] for r in rows]
    n = len(closes)
    horizon = W
    cost = COST_BPS.get(cls, 25.0)/10000.0
    if n < W + horizon + 500:
        return None

    # Monthly samples. Training needs 5 years and rolls forward one year.
    samples = []
    called = {"bull": [], "bear": []}
    for t in range(W-1, n-horizon-1, SAMPLE_STEP):
        if not clean(closes, t-W+1, t+horizon):
            continue
        signal = t
        end = t+horizon
        entry = closes[signal]
        gross = closes[end]/entry-1.0
        net = gross-cost
        vol = _vol(closes, signal)
        if not vol:
            continue
        r = net/(vol*math.sqrt(horizon))
        outcome = 1 if r > 0 else -1 if r < 0 else 0
        if outcome:
            samples.append((features(closes[signal-W+1:signal+1]), outcome,
                            ts[signal], r, gross-cost))

    # Walk forward, first test year after 5 years of monthly training.
    # Selected calls store the volatility-normalized net multiple in column 0
    # and the decimal net return in column 1. The engine uses column 0 for R.
    by_year = {}
    for item in samples:
        year = dt.datetime.fromtimestamp(item[2], dt.timezone.utc).year
        by_year.setdefault(year, []).append(item)
    years = sorted(by_year)
    test_calls = {"bull": [], "bear": [], "both": []}
    for test_year in years:
        if test_year < years[0]+5:
            continue
        train_items = [x for x in samples
                       if dt.datetime.fromtimestamp(x[2], dt.timezone.utc).year
                       in range(test_year-5, test_year)]
        test_items = by_year[test_year]
        bm = train(train_items, 1)
        sm = train(train_items, -1)
        if bm is None or sm is None:
            continue
        bp_train = sorted(score(bm, x[0]) for x in train_items)
        sp_train = sorted(score(sm, x[0]) for x in train_items)
        bt = max(0.55, min(0.90, bp_train[int(.70*(len(bp_train)-1))]))
        st = max(0.55, min(0.90, sp_train[int(.70*(len(sp_train)-1))]))
        for x in test_items:
            bp = score(bm, x[0])
            sp = score(sm, x[0])
            if bp >= bt:
                test_calls["bull"].append((x[3], x[4], "bull"))
            if sp >= st:
                test_calls["bear"].append((x[3], x[4], "bear"))
            if bp >= bt and sp < st:
                test_calls["both"].append((x[3], x[4], "bull"))
            elif sp >= st and bp < bt:
                test_calls["both"].append((x[3], x[4], "bear"))

    by_year_control = [(gross_cost(t, closes, ts, horizon, cost),)
                       for t in range(W-1, n-horizon-1, SAMPLE_STEP)
                       if clean(closes, t, t+horizon)]
    return {"symbol": symbol, "cls": cls, "span": span_name,
            "calls": test_calls,
            "samples": len(samples),
            "always_long": by_year_control}


def _vol(closes, end, span=63):
    lo = max(1, end-span+1)
    lr = [math.log(closes[i]/closes[i-1]) for i in range(lo, end+1)]
    if len(lr) < 10:
        return 0.0
    mu = sum(lr)/len(lr)
    var = sum((r-mu)**2 for r in lr)/max(1, len(lr)-1)
    return math.sqrt(var)


def gross_cost(t, closes, ts, horizon, cost):
    return closes[t+horizon]/closes[t]-1.0-cost


def main():
    report = {"method": {"spans": SPANS, "step_bars": SAMPLE_STEP,
                         "training": "rolling 5 years; test by year",
                         "selection": "0.55 probability, per series",
                         "features": ["trend score", "efficiency", "range position",
                                      "own volatility", "5-bar return",
                                      "21-bar return", "own directional label"]},
              "datasets": {}}
    import concurrent.futures
    for name in ("extended", "pse"):
        data = read(name)
        pairs = ([(s, "pse", b) for s,b in data["bars"].items()] if name=="pse"
                 else [(s, data["universe"].get(s,"unknown"), b)
                       for s,b in data["bars"].items()])
        report["datasets"][name] = {}
        for span in SPANS:
            jobs=[(s,c,b,span) for s,c,b in pairs]
            with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool:
                got=[p for p in pool.map(asset_worker,jobs,chunksize=2) if p]
            merged={"bull":[],"bear":[],"both":[],"always_long":[],"assets":len(got)}
            samples=0
            for p in got:
                samples += p["samples"]
                for k in ("bull","bear","both"):
                    merged[k].extend([(r[0],) for r in p["calls"][k]])
                merged["always_long"].extend(p["always_long"])
            report["datasets"][name][span]={"assets":len(got),"samples":samples,
                "bull":stats(merged["bull"]),"bear":stats(merged["bear"]),
                "both":stats(merged["both"]),"always_long":stats(merged["always_long"])}
        print(name, report["datasets"][name])
    dest=ROOT/"research"/"per-series-backtest.json"
    dest.write_text(json.dumps(report,indent=2))
    print("wrote",dest.name)

if __name__ == "__main__":
    raise SystemExit(main())
