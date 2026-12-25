#!/usr/bin/env python3
"""Test a per-series, volatility-sized, long-only PSE 1R/3R strategy.

Each entry uses trend.classify on the selected chart span. Risk is scaled to
the ticker's own trailing 20-session volatility. Optional entry gating ranks
chart-window path efficiency against only earlier observations of the same
series. Stops and targets are confirmed at a daily close, then filled at next
session open; opening gaps fill at the opening print. PSE bars lack high/low,
so intraday barrier touches cannot be inferred. No short selling is assumed.

The 1.20% round-trip cost comes from lab/probability.py. It is an assumption,
not a complete broker-specific fee/slippage schedule. Split-adjusted closes
are not dividend-adjusted. Current-listing survivorship remains.
"""

from __future__ import annotations

import _paths  # noqa: F401

import datetime as dt
import json
import math
import pathlib
import random

import trend
from pse_strategy import (breakout_transition, entry_allowed, entry_gap_ok,
                          new_bullish_transition, path_efficiency,
                          pullback_reclaim_entry, realized_vol, simulate_trade,
                          simulate_trailing_trade)

ROOT = pathlib.Path(_paths._ROOT)
DATA = ROOT / "research" / "pse-history-extended.json"
REPORT = ROOT / "research" / "pse-strategy-research-v13.json"
SPANS = {"1mo": 21, "3mo": 63, "6mo": 126, "1y": 252,
         "2y": 504, "5y": 1260}
COST = 0.012
# Quarterly checks bound repeated classification cost on the longest window.
SAMPLE_STEPS = {"1mo": 5, "3mo": 5, "6mo": 5,
                "1y": 5, "2y": 63, "5y": 63}
HOLD_CANDIDATES = {
    "1mo": (21, 42, 63),
    "3mo": (63, 126, 189),
    "6mo": (126, 252, 378),
    "1y": (126, 252, 504, 756),
    "2y": (21, 63, 126),
    "5y": (21, 63, 126, 252, 504),
}
STOP_R_CANDIDATES = (0.5, 0.75, 1.0, 1.25, 1.5)
EFF_MIN_HISTORY = 12
TRADE_HOLD_BARS = 21
BOOTSTRAPS = 1000


def clean_window(opens, closes, start, end):
    start = max(start, 0)
    end = min(end, len(closes) - 1)
    for i in range(max(1, start), end + 1):
        prev = closes[i - 1]
        if prev <= 0 or closes[i] <= 0 or opens[i] <= 0:
            return False
        if closes[i] / prev >= 2.0 or prev / closes[i] >= 2.0:
            return False
        if opens[i] / prev >= 2.0 or prev / opens[i] >= 2.0:
            return False
    return True


def cached_trend_label(cache, symbol, span_name, signal_i, closes):
    key = (symbol, span_name, signal_i)
    if key not in cache:
        cache[key] = trend.classify(closes)["label"]
    return cache[key]


def run_series(symbol, bars, span_name, mode, efficiency_q=0.60,
               exit_mode="bracket", max_entry_gap_sigma=None,
               signal_source="trend", target_r=3.0, label_cache=None,
               stop_r=1.0, holding_bars=None):
    window = SPANS[span_name]
    sample_step = SAMPLE_STEPS[span_name]
    eff_lookback = math.ceil(36 * 21 / sample_step)
    if label_cache is None:
        label_cache = {}
    valid = []
    for row in bars:
        if len(row) < 3:
            continue
        stamp, opening, close = int(row[0]), float(row[1]), float(row[2])
        if (math.isfinite(opening) and math.isfinite(close)
                and opening > 0 and close > 0):
            valid.append((stamp, opening, close))
    valid.sort(key=lambda x: x[0])
    stamps = [r[0] for r in valid]
    opens = [r[1] for r in valid]
    closes = [r[2] for r in valid]
    n = len(closes)
    max_hold = (TRADE_HOLD_BARS if holding_bars is None
                else int(holding_bars))
    if n < window + max_hold + 2:
        return {"symbol": symbol, "trades": [], "eligible": 0,
                "abstained": "insufficient complete chart and outcome history"}

    trades = []
    past_eff = []
    next_free = -1
    eligible = 0
    previous_label = None
    previous_pullback_signal = False
    for signal_i in range(window - 1, n - max_hold - 1, sample_step):
        if not clean_window(opens, closes, signal_i - window + 1,
                            signal_i):
            previous_label = "unknown"
            previous_pullback_signal = None
            continue
        window_closes = closes[signal_i - window + 1:signal_i + 1]
        eff = path_efficiency(window_closes)
        eligible += 1
        if signal_source == "trend":
            label = cached_trend_label(label_cache, symbol, span_name,
                                       signal_i, window_closes)
            new_bull = new_bullish_transition(label, previous_label)
            previous_label = label
        elif signal_source == "breakout":
            lookback = max(5, min(63, window // 4))
            previous_i = signal_i - sample_step
            new_bull = breakout_transition(closes, signal_i, lookback,
                                            previous_i)
        elif signal_source == "pullback_reclaim":
            label = cached_trend_label(label_cache, symbol, span_name,
                                       signal_i, window_closes)
            trend_lookback = max(20, min(63, window // 4))
            pullback_lookback = max(5, min(10, window // 25))
            reclaim = pullback_reclaim_entry(
                closes, signal_i, trend_lookback, pullback_lookback, 2)
            active = label == "bullish" and reclaim
            new_bull = active and previous_pullback_signal is False
            previous_pullback_signal = active
        else:
            raise ValueError("unknown signal source")
        signal_label = "bullish" if new_bull else "neutral"
        allowed = entry_allowed(signal_label, eff,
                                 past_eff[-eff_lookback:], mode,
                                 threshold_q=efficiency_q,
                                 min_history=EFF_MIN_HISTORY)
        past_eff.append(eff)
        if not allowed or signal_i <= next_free:
            continue
        sigma = realized_vol(closes, signal_i, 20)
        if sigma is None or sigma <= 0:
            continue
        entry_i = signal_i + 1
        if not entry_gap_ok(closes[signal_i], opens[entry_i], sigma,
                            max_entry_gap_sigma):
            continue
        if exit_mode == "bracket":
            result = simulate_trade(opens, closes, entry_i, max_hold, sigma,
                                     COST, stop_r=stop_r, target_r=target_r)
        elif exit_mode == "trailing":
            result = simulate_trailing_trade(opens, closes, entry_i,
                                            max_hold, sigma, COST)
        else:
            raise ValueError("unknown exit mode")
        if result is None:
            continue
        next_free = result["exit_index"]
        signal_date = dt.datetime.fromtimestamp(
            stamps[signal_i], dt.timezone.utc).date()
        control_exit_i = min(entry_i + max_hold, n - 1)
        fixed_horizon_long = closes[control_exit_i] / opens[entry_i] - 1.0 - COST
        trades.append({
            "symbol": symbol, "signal_date": signal_date.isoformat(),
            "year": signal_date.year, "entry_i": entry_i,
            "exit_i": result["exit_index"], "reason": result["reason"],
            "win": result["net_return"] > 0,
            "net_return": result["net_return"], "net_r": result["net_r"],
            "risk_fraction": result["risk_fraction"],
            "fixed_horizon_long": fixed_horizon_long,
        })
    return {"symbol": symbol, "trades": trades, "eligible": eligible,
            "abstained": None}


def metrics(trades, key="net_r"):
    values = [float(t[key]) for t in trades]
    if not values:
        return {"n": 0}
    wins = [x for x in values if x > 0]
    losses = [x for x in values if x < 0]
    ties = len(values) - len(wins) - len(losses)
    avg_win = sum(wins) / len(wins) if wins else 0.0
    avg_loss = sum(losses) / len(losses) if losses else 0.0
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    payoff = avg_win / abs(avg_loss) if avg_loss else (math.inf if wins else 0.0)
    pf = gross_win / gross_loss if gross_loss else (math.inf if gross_win else 0.0)
    mean = sum(values) / len(values)
    return {
        "n": len(values), "wins": len(wins), "losses": len(losses), "ties": ties,
        "win_rate": round(len(wins) / len(values), 4),
        "avg_win_R": round(avg_win, 4), "avg_loss_R": round(avg_loss, 4),
        "payoff": round(payoff, 4) if math.isfinite(payoff) else "inf",
        "profit_factor": round(pf, 4) if math.isfinite(pf) else "inf",
        "expectancy_R": round(mean, 4),
        "mean_net_pct": round(100 * sum(float(t["net_return"]) for t in trades)
                               / len(trades), 4),
        "fixed_horizon_long_net_pct": round(
            100 * sum(float(t["fixed_horizon_long"]) for t in trades)
            / len(trades), 4),
    }


def cluster_ci(trades, key="net_r", draws=BOOTSTRAPS, seed=20261225):
    """Resample ticker clusters; not a confidence guarantee for future regimes."""
    symbols = {}
    for trade in trades:
        symbols.setdefault(trade["symbol"], []).append(trade)
    names = list(symbols)
    if len(names) < 10:
        return {"symbols": len(names), "expectancy_R_90": None,
                "profit_factor_90": None}
    rng = random.Random(seed)
    exp_values, pf_values = [], []
    for _ in range(draws):
        sample = []
        for _ in names:
            sample.extend(rng.choice([symbols[name] for name in names]))
        m = metrics(sample, key)
        exp_values.append(m["expectancy_R"])
        pf = m["profit_factor"]
        if isinstance(pf, (int, float)) and math.isfinite(pf):
            pf_values.append(pf)
    exp_values.sort()
    pf_values.sort()
    def band(values):
        if not values:
            return None
        return [round(values[int(.05 * (len(values)-1))], 4),
                round(values[int(.95 * (len(values)-1))], 4)]
    return {"symbols": len(names), "expectancy_R_90": band(exp_values),
            "profit_factor_90": band(pf_values)}


def criterion(m):
    return bool(m.get("n", 0) and m["win_rate"] >= 0.40
                and m["payoff"] != "inf" and m["payoff"] >= 3.0
                and m["profit_factor"] != "inf" and m["profit_factor"] >= 2.0
                and m["expectancy_R"] >= 0.60)


def summarize(results):
    trades = [t for result in results for t in result["trades"]]
    by_year = {}
    for trade in trades:
        by_year.setdefault(str(trade["year"]), []).append(trade)
    return {
        "eligible_series": sum(bool(r["trades"]) or r["abstained"] is None
                                for r in results),
        "trading_series": len({t["symbol"] for t in trades}),
        "all": metrics(trades),
        "all_ci_by_symbol": cluster_ci(trades),
        "criterion_passes_point_estimate": criterion(metrics(trades)),
        "bullish_only": True,
        "years": {year: metrics(rows) for year, rows in sorted(by_year.items())},
        "per_symbol": {r["symbol"]: metrics(r["trades"])
                       for r in results if r["trades"]},
    }


def save_report(report):
    temporary = REPORT.with_suffix(".tmp")
    temporary.write_text(json.dumps(report, indent=2), encoding="utf-8")
    temporary.replace(REPORT)


def main():
    data = json.loads(DATA.read_text(encoding="utf-8"))
    report = {
        "complete": False,
        "completed_ranges": [],
        "collected_at": data.get("collected_at"),
        "source": data.get("source"),
        "requested_bars": data.get("requested_bars"),
        "symbols_fetched": data.get("symbols_fetched"),
        "symbol_count": len(data.get("bars", {})),
        "method": {
            "chart_spans_bars": SPANS,
            "hold_candidates_bars_by_range": HOLD_CANDIDATES,
            "stop_r_candidates": STOP_R_CANDIDATES,
            "sample_step_bars_by_range": SAMPLE_STEPS,
            "entry": "bullish chart-window trend transition; next session open; sampling step widens on longer chart ranges",
            "risk_unit": "per-series trailing 20-session realized volatility, scaled by stop_r",
            "exit": "cost-adjusted stop_r volatility stop / 3.2R net target; one-year trailing-stop q75 reference",
            "exit_execution": "close-confirmed barriers; next-open fill; time exit at the close after each candidate hold",
            "entry_filters": ["own-series path-efficiency q90 after at least 12 prior readings; no percentile gate on 5y because the sampled window has too few prior observations", "entry gap cap of one own-series daily volatility", "one-year trailing reference uses own-series q75 and no gap cap"],
            "round_trip_cost": COST,
            "overlap": "one open trade per symbol per strategy",
            "benchmark": {"required_win_rate": 0.40, "required_payoff": 3.0,
                          "required_profit_factor": 2.0, "required_expectancy_R": 0.60,
                          "comparison": "60% wins at 0.5R average win and 1R average loss has -0.10R expectancy and 0.75 profit factor"},
            "limits": [
                "No intraday high/low in saved bars; barrier hits are close-confirmed only.",
                "PSE data contains open, close and volume; no dividends, bid/ask or slippage.",
                "Current-listing universe has survivorship bias.",
                "History and prior experiments have already been inspected; results are exploratory, not untouched holdout evidence.",
            ],
        },
        "ranges": {},
    }
    completed = set()
    if REPORT.exists():
        saved = json.loads(REPORT.read_text(encoding="utf-8"))
        if saved.get("complete"):
            raise SystemExit("report is complete; choose a new report version")
        if saved.get("collected_at") != report["collected_at"]:
            raise SystemExit("saved report uses a different history snapshot")
        report = saved
        report["method"]["sample_step_bars_by_range"] = SAMPLE_STEPS
        report["method"]["hold_candidates_bars_by_range"] = HOLD_CANDIDATES
        completed = set(report.get("completed_ranges", []))
        save_report(report)
    for span in SPANS:
        if span in completed:
            continue
        print("running", span, flush=True)
        results = []
        label_cache = {}
        mode, q, gap_sigma = (
            ("bull", 0.90, 1.0) if span == "5y"
            else ("own_efficiency", 0.90, 1.0))
        gate_name = "trend_ungated_gap1" if span == "5y" else "trend_q90_gap1"
        for hold_bars in HOLD_CANDIDATES[span]:
            for stop_r in STOP_R_CANDIDATES:
                name = (f"{gate_name}_hold{hold_bars}_"
                        f"stop{stop_r:g}_target3.2")
                mode_results = [run_series(
                    symbol, bars, span, mode, q, "bracket", gap_sigma,
                    signal_source="trend", target_r=3.2,
                    label_cache=label_cache, stop_r=stop_r,
                    holding_bars=hold_bars)
                    for symbol, bars in sorted(data["bars"].items())]
                results.append((name, mode_results))
        if span == "1y":
            mode_results = [run_series(
                symbol, bars, span, "own_efficiency", 0.75, "trailing", None,
                signal_source="trend", label_cache=label_cache,
                holding_bars=756)
                for symbol, bars in sorted(data["bars"].items())]
            results.append(("trailing_q75_gap0_hold756", mode_results))
        report["ranges"][span] = {
            mode: summarize(mode_results) for mode, mode_results in results
        }
        for mode, mode_results in results:
            m = report["ranges"][span][mode]["all"]
            print(span, mode, "calls", m.get("n", 0), "win", m.get("win_rate"),
                  "payoff", m.get("payoff"), "PF", m.get("profit_factor"),
                  "E[R]", m.get("expectancy_R"), flush=True)
        report["completed_ranges"].append(span)
        save_report(report)
    report["complete"] = True
    save_report(report)
    print("wrote", REPORT.name, flush=True)


if __name__ == "__main__":
    main()
