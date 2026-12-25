#!/usr/bin/env python3
"""Backtest the app's version-6 trend badge as a trading signal.

Question: does the badge behave like a 40% win / 3:1 payoff system (expectancy
+0.6R, profit factor 2.0), and does it beat a 60% win / 0.5:1 system
(expectancy -0.10R, profit factor 0.75)?

Signal: trend.classify on the 63-bar window ending at bar t, entered at the
next close (t+1). No future bar enters a signal. Three exit rules are reported:
fixed horizons, label-driven exit, and a close-based 1R stop / 3R target
bracket. Controls compare the same entry dates with an unconditional long and
with all bars in the history.

Writes research/payoff-backtest.json. Standard library only.
"""

from __future__ import annotations

import _paths  # noqa: F401  (puts the project root and lab/ on sys.path)

import concurrent.futures
import datetime as dt
import json
import math
import pathlib
import sys

import trend
from bigjson import BigJson

ROOT = pathlib.Path(__file__).resolve().parent.parent
WINDOW = 63
LAG = 1  # enter at close[t+LAG], one bar after the signal close
HORIZONS = (5, 10, 21, 63, 126)
MAX_HOLD = 126
BRACKET_HOLD = 63
STOP_R = 1.0
TARGET_R = 3.0
# Round-trip costs in basis points, taken from lab/probability.CLASSES.
COSTS_BPS = {"us_equity": 25.0, "fund": 50.0, "crypto": 20.0,
             "currency": 5.0, "pse": 120.0, "unknown": 25.0}
B = 1000  # month-block bootstrap resamples
# Skip signal or outcome windows containing a daily close jump >= 2x or <= 0.5x.
# Those jumps are unadjusted splits or bad prints in the saved Yahoo history.
BAD_RATIO = 2.0

# Tuple layouts
# fixed: 0 ts, 1 symbol, 2 cls, 3 side, 4 score, 5 sig, 6 r_unit, 7 is_entry,
#        8 horizon, 9 gross_dec, 10 net_dec, 11 net_R
# sim:   0..7 same, 8 bars_held, 9 gross_measure, 10 net_measure, 11 net_dec
# base:  0 ts, 1 symbol, 2 cls, 3 horizon, 4 fwd_dec, 5 fwd_R


def _read(name: str) -> dict:
    if name == "pse":
        return json.loads((ROOT / "research" / "pse-history.json").read_text())
    return json.loads(BigJson(ROOT / "research" / "market-history-extended.json").read_text())


def _clean(closes: list[float], a: int, b: int) -> bool:
    for i in range(max(1, a + 1), min(b + 1, len(closes))):
        p, q = closes[i - 1], closes[i]
        if p <= 0 or q <= 0 or q / p > BAD_RATIO or p / q > BAD_RATIO:
            return False
    return True


def _vol(closes: list[float], end: int, span: int = WINDOW) -> float | None:
    """Std dev of log returns over the trailing `span` bars, decimal."""
    lo = max(1, end - span + 1)
    if end - lo < 10:
        return None
    lr = [math.log(closes[i] / closes[i - 1]) for i in range(lo, end + 1)]
    mu = sum(lr) / len(lr)
    v = sum((x - mu) ** 2 for x in lr) / (len(lr) - 1)
    return math.sqrt(v) if v > 1e-12 else None


def _asset_worker(args):
    symbol, cls, bars = args
    rows = [(int(b[0]), float(b[2])) for b in bars
            if b[2] is not None and float(b[2]) > 0]
    rows.sort(key=lambda r: r[0])
    ts = [r[0] for r in rows]
    closes = [r[1] for r in rows]
    n = len(closes)
    if n < WINDOW + LAG + 3:
        return None
    cost = COSTS_BPS.get(cls, COSTS_BPS["unknown"]) / 10000.0

    labels = [0] * n
    scores = [0.0] * n
    sigs = [0.0] * n
    for t in range(WINDOW - 1, n):
        out = trend.classify(closes[t - WINDOW + 1:t + 1])
        labels[t] = 1 if out["label"] == "bullish" else -1 if out["label"] == "bearish" else 0
        scores[t] = out["score"]
        sigs[t] = out["significance"] or 0.0

    vols = [0.0] * n
    for t in range(WINDOW - 1, n):
        v = _vol(closes, t)
        vols[t] = v if v else 0.0

    labelled = []
    fixed = {h: {"all": [], "entry": [], "long_control": []} for h in HORIZONS}
    base = {h: [] for h in HORIZONS}
    sim = {"exit": [], "bracket": []}

    for h in HORIZONS:
        for t in range(WINDOW - 1, n - LAG - h):
            if not _clean(closes, t + LAG, t + LAG + h):
                continue
            r_unit = vols[t] * math.sqrt(h)
            fwd = closes[t + LAG + h] / closes[t + LAG] - 1.0
            base[h].append((ts[t], symbol, cls, h, fwd,
                            fwd / r_unit if r_unit else 0.0))

    for t in range(WINDOW - 1, n - LAG - 1):
        side = labels[t]
        if not side or not _clean(closes, t - WINDOW + 1, t):
            continue
        e = t + LAG
        is_entry = labels[t - 1] != side if t > 0 else True
        item = (ts[t], symbol, cls, side, scores[t], sigs[t], vols[t], is_entry)
        labelled.append((*item, e))

        for h in HORIZONS:
            if e + h >= n or not _clean(closes, e, e + h):
                continue
            r_unit = vols[t] * math.sqrt(h)
            gross = side * (closes[e + h] / closes[e] - 1.0)
            net = gross - cost
            row = (*item, h, gross, net, net / r_unit if r_unit else 0.0,
                   closes[e + h] / closes[e] - 1.0 - cost)
            fixed[h]["all"].append(row)
            if is_entry:
                fixed[h]["entry"].append(row)
                fixed[h]["long_control"].append(row)

        if is_entry:
            # Label-driven exit: leave on the close after the first bar whose
            # label differs from the entry side (no same-bar look-ahead).
            exit_i = None
            for u in range(t + 1, min(t + MAX_HOLD, n - 2) + 1):
                if labels[u] != side:
                    exit_i = min(u + 1, n - 1)
                    break
            if exit_i is None:
                exit_i = min(e + MAX_HOLD, n - 1)
            if exit_i > e and _clean(closes, e, exit_i):
                gross = side * (closes[exit_i] / closes[e] - 1.0)
                net = gross - cost
                sim["exit"].append((*item, exit_i - e, gross, net, net))

            # 1R stop / 3R target on closes with a 63-bar time exit.
            # 1R is the signal bar's 63-bar log-return volatility. The barrier
            # only triggers the exit; the fill is the close of the exit bar, so gap
            # losses past -1R and gap gains past +3R are both kept.
            if vols[t]:
                vol = vols[t]
                stop_r = -STOP_R
                target_r = TARGET_R
                end_i = min(e + BRACKET_HOLD, n - 1)
                for u in range(e + 1, end_i + 1):
                    move = side * math.log(closes[u] / closes[e]) / vol
                    if move <= stop_r or move >= target_r:
                        end_i = u
                        break
                if _clean(closes, e, end_i):
                    gross_r = side * math.log(closes[end_i] / closes[e]) / vol
                    r_mult = gross_r - cost / vol
                    net_dec = side * (closes[end_i] / closes[e] - 1.0) - cost
                    sim["bracket"].append((*item, end_i - e,
                                           gross_r, r_mult, net_dec))

    return {"symbol": symbol, "cls": cls, "bars": n, "labels": labels,
            "labelled": labelled, "fixed": fixed, "sim": sim, "base": base}


def stats(rows: list[tuple], net_idx: int, gross_idx: int) -> dict:
    """Win rate, payoff ratio, profit factor and expectancy in R."""
    if not rows:
        return {"n": 0}
    nets = [r[net_idx] for r in rows]
    wins = [x for x in nets if x > 0]
    losses = [x for x in nets if x < 0]
    ties = len(nets) - len(wins) - len(losses)
    mean_win = sum(wins) / len(wins) if wins else 0.0
    mean_loss = sum(losses) / len(losses) if losses else 0.0
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    payoff = mean_win / abs(mean_loss) if losses and mean_loss else (math.inf if wins else 0.0)
    pf = gross_win / gross_loss if gross_loss else (math.inf if gross_win else 0.0)
    mean_net = sum(nets) / len(nets)
    mean_gross = sum(r[gross_idx] for r in rows) / len(rows)
    r_unit = abs(mean_loss) if losses else 0.0
    return {
        "n": len(rows),
        "win_rate": round(len(wins) / len(rows), 4),
        "ties": ties,
        "mean_win": round(mean_win, 6),
        "mean_loss": round(mean_loss, 6),
        "payoff": round(payoff, 4) if math.isfinite(payoff) else "inf",
        "profit_factor": round(pf, 4) if math.isfinite(pf) else "inf",
        "expectancy_R": round(mean_net / r_unit, 4) if r_unit else 0.0,
        "mean_net": round(mean_net, 6),
        "mean_gross": round(mean_gross, 6),
        "mean_gross_bps": round(mean_gross * 10000, 2),
    }


def bootstrap_ci(rows: list[tuple], net_idx: int) -> dict:
    """Month-block bootstrap of expectancy in R and profit factor."""
    if len(rows) < 50:
        return {}
    by_month = {}
    for r in rows:
        month = dt.datetime.fromtimestamp(r[0], dt.timezone.utc).strftime("%Y-%m")
        by_month.setdefault(month, []).append(r)
    months = list(by_month.values())
    exps, pfs = [], []
    for _ in range(B):
        sample = []
        for _ in range(len(months)):
            sample.extend(months[int(__import__("random").random() * len(months))])
        s = stats(sample, net_idx, net_idx)
        if s.get("expectancy_R") is not None:
            exps.append(s["expectancy_R"])
        pf = s.get("profit_factor")
        if isinstance(pf, (int, float)) and math.isfinite(pf):
            pfs.append(pf)
    def band(xs):
        if not xs:
            return None
        xs.sort()
        return [round(xs[int(0.05 * (len(xs) - 1))], 4),
                round(xs[int(0.95 * (len(xs) - 1))], 4)]
    return {"blocks": len(months), "expectancy_R_90": band(exps),
            "profit_factor_90": band(pfs)}


def collect_dataset(name: str) -> dict:
    data = _read(name)
    if name == "pse":
        pairs = [(sym, "pse", bars) for sym, bars in data["bars"].items()]
    else:
        uni = data["universe"]
        pairs = [(sym, uni.get(sym, "unknown"), bars)
                 for sym, bars in data["bars"].items()]
    with concurrent.futures.ProcessPoolExecutor(max_workers=8) as pool:
        parts = [p for p in pool.map(_asset_worker, pairs, chunksize=2) if p]
    return {"name": name, "collected_at": data.get("collected_at"), "parts": parts}


def summarize(ds: dict) -> dict:
    parts = ds["parts"]
    labelled = [x for p in parts for x in p["labelled"]]
    total_bars = sum(p["bars"] for p in parts)
    out = {
        "name": ds["name"], "collected_at": ds["collected_at"],
        "assets": len(parts), "bars": total_bars,
        "labelled_bars": len(labelled),
        "labelled_share": round(len(labelled) / total_bars, 4),
        "entries": sum(1 for x in labelled if x[7]),
        "bullish": sum(1 for x in labelled if x[3] > 0),
        "bearish": sum(1 for x in labelled if x[3] < 0),
        "costs_bps": COSTS_BPS,
        "fixed": {}, "sim": {}, "by_class": {}, "by_era": {},
    }
    for h in HORIZONS:
        all_rows = [r for p in parts for r in p["fixed"][h]["all"]]
        entry_rows = [r for p in parts for r in p["fixed"][h]["entry"]]
        long_rows = [r for p in parts for r in p["fixed"][h]["long_control"]]
        base_rows = [r for p in parts for r in p["base"][h]]
        out["fixed"][str(h)] = {
            "all_dec": stats(all_rows, 10, 9),
            "all_R": stats(all_rows, 11, 11),
            "entry_dec": stats(entry_rows, 10, 9),
            "entry_R": stats(entry_rows, 11, 11),
            "entry_ci_R": bootstrap_ci(entry_rows, 11),
            "long_control_dec": stats([(r[0], r[1], r[2], r[3], r[4], r[5],
                                        r[6], r[7], r[8], r[12], r[12], r[12])
                                       for r in long_rows], 10, 9),
            "base_all_bars_dec": stats(base_rows, 4, 4),
            "entry_bull_dec": stats([r for r in entry_rows if r[3] > 0], 10, 9),
            "entry_bear_dec": stats([r for r in entry_rows if r[3] < 0], 10, 9),
        }
    for kind in ("exit", "bracket"):
        rows = [r for p in parts for r in p["sim"][kind]]
        out["sim"][kind] = {
            "measure": "R_multiple" if kind == "bracket" else "decimal_return",
            "stats": stats(rows, 10, 9),
            "ci": bootstrap_ci(rows, 10),
            "bull": stats([r for r in rows if r[3] > 0], 10, 9),
            "bear": stats([r for r in rows if r[3] < 0], 10, 9),
            "mean_bars": round(sum(r[8] for r in rows) / len(rows), 2) if rows else 0,
        }
        if kind == "bracket":
            out["sim"][kind]["decimal"] = stats(rows, 11, 11)
            out["sim"][kind]["triggered_target"] = (round(sum(1 for r in rows if r[9] >= TARGET_R - 1e-9) / len(rows), 4) if rows else None)
            out["sim"][kind]["triggered_stop"] = (round(sum(1 for r in rows if r[9] <= -STOP_R + 1e-9) / len(rows), 4) if rows else None)

    for cls in sorted({p["cls"] for p in parts}):
        rows = [r for p in parts if p["cls"] == cls for r in p["fixed"][21]["entry"]]
        br = [r for p in parts if p["cls"] == cls for r in p["sim"]["bracket"]]
        out["by_class"][cls] = {"h21_entry_R": stats(rows, 11, 11),
                                "h21_entry_dec": stats(rows, 10, 9),
                                "bracket_R": stats(br, 10, 9),
                                "bracket_ci": bootstrap_ci(br, 10)}
    cut = int(dt.datetime(2018, 1, 1, tzinfo=dt.timezone.utc).timestamp())
    for label, pred in (("before_2018", lambda t: t < cut), ("2018_plus", lambda t: t >= cut)):
        rows = [r for p in parts for r in p["fixed"][21]["entry"] if pred(r[0])]
        br = [r for p in parts for r in p["sim"]["bracket"] if pred(r[0])]
        out["by_era"][label] = {"h21_entry_R": stats(rows, 11, 11),
                                "bracket_R": stats(br, 10, 9)}
    return out


def main() -> int:
    report = {
        "method": {
            "classifier": "trend.classify (v6)", "window_bars": WINDOW,
            "entry_lag_bars": LAG,
            "horizons": list(HORIZONS),
            "r_unit": "trailing 63-bar std of log returns at the signal bar, times sqrt(horizon)",
            "bracket": {"stop_R": STOP_R, "target_R": TARGET_R,
                        "risk": "trailing 63-bar std of log returns at signal bar",
                        "fill": "daily close; stop first on dual touch; 63-bar time exit"},
            "benchmarks": {
                "40pct_3to1": {"win_rate": 0.40, "payoff": 3.0,
                               "expectancy_R": 0.60, "profit_factor": 2.0},
                "60pct_half": {"win_rate": 0.60, "payoff": 0.5,
                               "expectancy_R": -0.10, "profit_factor": 0.75},
            },
            "caveats": [
                "Yahoo closes in the saved histories are not dividend-adjusted; PSE is split adjusted.",
                "Present-day symbol selection excludes delisted names (survivorship bias).",
                "Windows and holding periods overlap; month-block bootstrap intervals are approximate.",
                "Thresholds were tuned on history through 2026-10-30; no untouched prospective holdout is included.",
                "Short legs assume shortability and ignore borrow cost; funds and PSE shorts are often impractical.",
                "Signal and outcome windows with a daily close jump >= 2x are excluded (unadjusted splits or bad prints).",
            ],
        }, "datasets": {},
    }
    for name in ("extended", "pse"):
        print(f"running {name} ...", flush=True)
        ds = collect_dataset(name)
        report["datasets"][name] = summarize(ds)
        s = report["datasets"][name]
        print(f"  assets={s['assets']} labelled={s['labelled_bars']} "
              f"entries={s['entries']}", flush=True)
    dest = ROOT / "research" / "payoff-backtest.json"
    dest.write_text(json.dumps(report, indent=2))
    print(f"wrote {dest.name}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
