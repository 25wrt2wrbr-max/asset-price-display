#!/usr/bin/env python3
"""Backtest the trend badge across all six chart spans, and compare versions.

Spans (in daily bars): 1mo=21, 3mo=63, 6mo=126, 1y=252, 2y=504, 5y=1260.
Versions: current v6 (trend.py), v2 (frozen snapshot), v1 (trend_v1.py).
Entries are sampled about once a month on identical dates for all versions
within a span. Fill is close[t+1], one bar after the signal close. Two
outcome horizons are reported per span: H=span bars and a common H=63 bars.

Writes research/spans-backtest.json. Standard library only.
"""

from __future__ import annotations

import _paths  # noqa: F401  (puts the project root and lab/ on sys.path)

import concurrent.futures
import datetime as dt
import importlib.util
import json
import math
import pathlib
import random
import sys

import trend
import trend_v1
from bigjson import BigJson

ROOT = pathlib.Path(__file__).resolve().parent.parent
SPANS = {"1mo": 21, "3mo": 63, "6mo": 126, "1y": 252, "2y": 504, "5y": 1260}
LAG = 1
SAMPLE_STEP = 21
COMMON_H = 63
COSTS_BPS = {"us_equity": 25.0, "fund": 50.0, "crypto": 20.0,
             "currency": 5.0, "pse": 120.0, "unknown": 25.0}
B = 200
BAD_RATIO = 2.0  # skip windows with unadjusted splits or bad prints

VERSIONS = {"v6": trend}
V2_SNAPSHOT = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else None
if V2_SNAPSHOT and V2_SNAPSHOT.exists():
    spec = importlib.util.spec_from_file_location("trend_v2_snap", V2_SNAPSHOT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    VERSIONS["v2"] = mod
VERSIONS["v1"] = trend_v1


def _clean(closes: list[float], a: int, b: int) -> bool:
    for i in range(max(1, a + 1), min(b + 1, len(closes))):
        p, q = closes[i - 1], closes[i]
        if p <= 0 or q <= 0 or q / p > BAD_RATIO or p / q > BAD_RATIO:
            return False
    return True


def _vol(closes: list[float], end: int, span: int = 63) -> float:
    lo = max(1, end - span + 1)
    if end - lo < 10:
        return 0.0
    lr = [math.log(closes[i] / closes[i - 1]) for i in range(lo, end + 1)]
    mu = sum(lr) / len(lr)
    v = sum((x - mu) ** 2 for x in lr) / (len(lr) - 1)
    return math.sqrt(v) if v > 1e-12 else 0.0


def _worker(args):
    symbol, cls, bars, span_name = args
    W = SPANS[span_name]
    rows = [(int(b[0]), float(b[2])) for b in bars
            if b[2] is not None and float(b[2]) > 0]
    rows.sort(key=lambda r: r[0])
    ts = [r[0] for r in rows]
    closes = [r[1] for r in rows]
    n = len(closes)
    hmax = max(W, COMMON_H)
    if n < W + LAG + hmax + 2:
        return None
    cost = COSTS_BPS.get(cls, COSTS_BPS["unknown"]) / 10000.0
    out = {v: {"candidates": 0, "labelled": 0, "bull": 0, "bear": 0,
               "span": [], "common": []} for v in VERSIONS}
    control = {"span": [], "common": []}
    for t in range(W - 1, n - LAG - hmax - 1, SAMPLE_STEP):
        vol = _vol(closes, t)
        if not vol:
            continue
        e = t + LAG
        for h, key in ((W, "span"), (COMMON_H, "common")):
            if e + h < n and _clean(closes, e, e + h):
                control[key].append((ts[t], symbol, cls, 1, h,
                                     (closes[e + h] / closes[e] - 1.0 - cost) / (vol * math.sqrt(h)),
                                     closes[e + h] / closes[e] - 1.0 - cost,
                                     closes[e + h] / closes[e] - 1.0 - cost))
        for vname, mod in VERSIONS.items():
            d = out[vname]
            if not _clean(closes, t - W + 1, t):
                continue
            label = mod.classify(closes[t - W + 1:t + 1])["label"]
            if label == "neutral":
                continue
            side = 1 if label == "bullish" else -1
            e = t + LAG
            outs = [(h, key) for h, key in ((W, "span"), (COMMON_H, "common"))
                    if e + h < n and _clean(closes, e, e + h)]
            if not outs:
                continue
            d["labelled"] += 1
            d["bull" if side > 0 else "bear"] += 1
            for h, key in outs:
                gross = side * (closes[e + h] / closes[e] - 1.0)
                net = gross - cost
                d[key].append((ts[t], symbol, cls, side, h,
                               net / (vol * math.sqrt(h)), net, gross))
    return {"symbol": symbol, "cls": cls, "span": span_name,
            "data": out, "control": control}


def stats(rows: list[tuple], net_idx: int) -> dict:
    if not rows:
        return {"n": 0}
    nets = [r[net_idx] for r in rows]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x < 0]
    mw = sum(wins) / len(wins) if wins else 0.0
    ml = sum(losses) / len(losses) if losses else 0.0
    gw, gl = sum(wins), -sum(losses)
    payoff = mw / abs(ml) if ml else (math.inf if wins else 0.0)
    pf = gw / gl if gl else (math.inf if gw else 0.0)
    mean = sum(nets) / len(nets)
    return {"n": len(rows), "win_rate": round(len(wins) / len(rows), 4),
            "payoff": round(payoff, 4) if math.isfinite(payoff) else "inf",
            "profit_factor": round(pf, 4) if math.isfinite(pf) else "inf",
            "expectancy_R": round(mean / abs(ml), 4) if ml else 0.0,
            "mean_net_pct": round(mean * 100, 4)}


def ci(rows: list[tuple], net_idx: int) -> list[float] | None:
    if len(rows) < 100:
        return None
    by_month = {}
    for r in rows:
        m = dt.datetime.fromtimestamp(r[0], dt.timezone.utc).strftime("%Y-%m")
        by_month.setdefault(m, []).append(r)
    months = list(by_month.values())
    vals = []
    for _ in range(B):
        sample = []
        for _ in range(len(months)):
            sample.extend(months[int(random.random() * len(months))])
        vals.append(stats(sample, net_idx)["expectancy_R"])
    vals.sort()
    return [round(vals[int(0.05 * (len(vals) - 1))], 4),
            round(vals[int(0.95 * (len(vals) - 1))], 4)]


def summarize(parts: list[dict], dataset: str) -> dict:
    out = {}
    for span in SPANS:
        sp = [p for p in parts if p["span"] == span]
        out[span] = {
            "always_long_span": stats([r for p in sp for r in p["control"]["span"]], 6),
            "always_long_common": stats([r for p in sp for r in p["control"]["common"]], 6),
        }
        for vname in VERSIONS:
            cands = sum(p["data"][vname]["candidates"] for p in sp)
            lab = sum(p["data"][vname]["labelled"] for p in sp)
            bull = sum(p["data"][vname]["bull"] for p in sp)
            bear = sum(p["data"][vname]["bear"] for p in sp)
            srows = [r for p in sp for r in p["data"][vname]["span"]]
            crows = [r for p in sp for r in p["data"][vname]["common"]]
            out[span][vname] = {
                "candidates": cands, "labelled": lab,
                "labelled_share": round(lab / cands, 4) if cands else 0,
                "bull": bull, "bear": bear,
                "span_match": stats(srows, 5),
                "span_match_ci_R": ci(srows, 5),
                "span_match_dec": stats(srows, 6),
                "span_match_bull": stats([r for r in srows if r[3] > 0], 5),
                "span_match_bear": stats([r for r in srows if r[3] < 0], 5),
                "common_63": stats(crows, 5),
                "common_63_ci_R": ci(crows, 5),
            }
    return {"dataset": dataset, "assets": len({p["symbol"] for p in parts}),
            "spans": out}


def main() -> int:
    report = {"method": {
        "spans_bars": SPANS, "sample_step_bars": SAMPLE_STEP,
        "entry_lag_bars": LAG, "common_horizon_bars": COMMON_H,
        "versions": {k: getattr(v, "__doc__", "").splitlines()[0]
                     for k, v in VERSIONS.items()},
        "r_unit": "trailing 63-bar std of log returns at signal bar times sqrt(horizon)",
        "costs_bps": COSTS_BPS,
        "caveats": [
            "Yahoo closes are not dividend-adjusted; PSE is split adjusted.",
            "Present-day symbol selection excludes delisted names.",
            "Monthly entry sampling; overlapping outcome windows; month-block bootstrap.",
            "v2 and v1 snapshots are prior versions of the same tuned research history; no untouched prospective holdout.",
            "Signal and outcome windows with a daily close jump >= 2x are excluded (unadjusted splits or bad prints).",
        ]}, "datasets": {}}
    for name in ("extended", "pse"):
        print(f"running {name} ...", flush=True)
        data = json.loads((ROOT / "research" / "pse-history.json").read_text()) if name == "pse" \
            else json.loads(BigJson(ROOT / "research" / "market-history-extended.json").read_text())
        if name == "pse":
            pairs = [(sym, "pse", bars) for sym, bars in data["bars"].items()]
        else:
            uni = data["universe"]
            pairs = [(sym, uni.get(sym, "unknown"), bars)
                     for sym, bars in data["bars"].items()]
        parts = []
        for span in SPANS:
            jobs = [(s, c, b, span) for s, c, b in pairs]
            with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool:
                got = [p for p in pool.map(_worker, jobs, chunksize=2) if p]
            parts.extend(got)
            print(f"  {name} {span}: {len(got)} assets", flush=True)
        report["datasets"][name] = summarize(parts, name)
    dest = ROOT / "research" / "spans-backtest.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"wrote {dest.name}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
