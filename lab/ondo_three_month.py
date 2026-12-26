#!/usr/bin/env python3
"""Read-only test of long-only, three-month rules on cached Ondo USD marks.

Run from the project: python3 -B lab/ondo_three_month.py
The JSON report goes to stdout. Supply --cache to repeat on a saved cache.
Ondo marks are reference prices, not executable quotes. No underlying share
prices, synthetic opens, same-close fills, or weekend substitutions are used.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left
import hashlib
import json
import math
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import _paths  # noqa: F401
import diskcache
import market_days
import onset
import trend


MIN_WINDOW_SESSIONS = 40
MAX_HOLD = 20
DAY = timedelta(days=1)
EPOCH = date(1970, 1, 1)
KINDS = {"Tokenized stock", "Tokenized ETF"}
COSTS = (0.002, 0.005, 0.01)
BASE_COST = 0.005
MIN_TRADES, MIN_SYMBOLS, MIN_MONTHS = 60, 20, 4


@dataclass(frozen=True)
class Mark:
    day: date
    close: float
    session: int


@dataclass(frozen=True)
class Signal:
    bullish: bool
    window_high: bool
    drift: float
    move5: float
    turn: bool
    risk: float
    shock_rebound: bool


@dataclass(frozen=True)
class Trade:
    symbol: str
    signal: date
    entry: date
    exit: date
    price_ratio: float
    risk: float
    reason: str
    delayed_exit: bool

    def net(self, cost):
        # Half the assumed round-trip drag on each side.
        return self.price_ratio * (1 - cost / 2) / (1 + cost / 2) - 1


def sessions(start, end):
    return [day for i in range((end - start).days + 1)
            if market_days.nyse_open_day(day := start + i * DAY)]


def load(folder, end):
    """Use the latest valid cache record per key; discard off-session UTC days."""
    records = {}
    for path in sorted(folder.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            key, value = record["key"], record["value"]
            fetched = float(record["fetchedAt"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        valid = (isinstance(key, str) and key.startswith("ondo:history:")
                 and isinstance(value, list) and value)
        if not valid and not (key == "ondo:listing:v1" and isinstance(value, dict)):
            continue
        if key not in records or fetched > records[key][0]:
            records[key] = (fetched, value)

    if "ondo:listing:v1" not in records:
        raise ValueError("Ondo listing absent from cache")
    selected = {}
    for ticker, fields in records["ondo:listing:v1"][1].items():
        if not isinstance(fields, list) or len(fields) < 3 or fields[2] not in KINDS:
            continue
        raw = records.get(f"ondo:history:{ticker}", (None, []))[1]
        daily = {}
        for row in raw:
            try:
                day = EPOCH + timedelta(days=int(row[0]) // 86400)
                close = float(row[1])
            except (IndexError, KeyError, TypeError, ValueError, OverflowError):
                continue
            if day <= end and market_days.nyse_open_day(day) and close > 0 and math.isfinite(close):
                daily[day] = close
        if daily:
            selected[ticker] = sorted(daily.items())
    if not selected:
        raise ValueError("No Ondo stock or ETF marks found")
    calendar = sessions(min(rows[0][0] for rows in selected.values()), end)
    indices = {day: i for i, day in enumerate(calendar)}
    return {
        ticker: [Mark(day, price, indices[day]) for day, price in selected[ticker]]
        for ticker in sorted(selected)
    }, calendar


def features(marks):
    """All inputs end at the signal mark; scale moves by each token's risk."""
    closes = [mark.close for mark in marks]
    log_prices = [math.log(close) for close in closes]
    returns = [b - a for a, b in zip(log_prices, log_prices[1:])]
    stamps = [(mark.day - EPOCH).days * onset.DAY for mark in marks]
    for i in range(MIN_WINDOW_SESSIONS, len(marks)):
        cutoff = onset.months_back(stamps[i], 3)
        if stamps[0] > cutoff:
            continue
        first = bisect_left(stamps, cutoff, 0, i)
        intervals = i - first
        if intervals < MIN_WINDOW_SESSIONS or marks[i].session - marks[first].session != intervals:
            continue
        local_vol = statistics.stdev(returns[i - 20:i])
        risk = max(0.02, local_vol * math.sqrt(5))
        if local_vol <= 0:
            continue
        typical_move = max(0.008, statistics.median(
            abs(closes[j] / closes[j - 1] - 1) for j in range(i - 20, i)))
        shock_rebound = (closes[i] > closes[first]
                         and closes[i - 1] / closes[i - 2] - 1 < -4 * typical_move
                         and closes[i] / closes[i - 1] - 1 > typical_move)
        yield i, Signal(
            trend.classify(closes[first:i + 1])["label"] == "bullish",
            closes[i] > max(closes[first:i]),
            (log_prices[i] - log_prices[first]) / (local_vol * math.sqrt(intervals)),
            (log_prices[i] - log_prices[i - 5]) / risk,
            closes[i] > closes[i - 1] > closes[i - 2],
            risk,
            shock_rebound,
        )


# Small fixed search family. Time stops are in NYSE sessions.
# Entry thresholds are in units of each token's own recent volatility.
CANDIDATES = {
    "window_high": (lambda f: f.window_high, 20),
    "window_high_without_spike": (lambda f: f.window_high and f.move5 <= 1.5, 20),
    "positive_drift": (lambda f: f.drift >= 1 and 0 < f.move5 <= 1.5, 20),
    "uptrend_pullback": (lambda f: f.drift >= 0.5 and f.move5 <= -0.5 and f.turn, 20),
    "uptrend_pullback_fast": (lambda f: f.drift >= 0.5 and f.move5 <= -0.5 and f.turn, 10),
    "oversold_rebound": (lambda f: f.drift >= -1 and f.move5 <= -1 and f.turn, 10),
    "bullish_confirmation": (lambda f: f.bullish and 0 < f.move5 <= 1.5, 20),
    "bullish_pullback": (lambda f: f.bullish and f.move5 < 0 and f.turn, 20),
}


def simulate(name, ticker, marks, signals, start, end_session):
    is_label = name == "bullish_turn"
    is_passive = name == "monthly_long"
    is_rebound = name == "five_session_shock_rebound"
    predicate, hold = CANDIDATES.get(name, (None, 5 if is_rebound else MAX_HOLD))
    use_brackets = not (is_label or is_passive or is_rebound)
    previous_condition = False
    previous_index = -2
    last_month = None
    available_at = 0
    open_count, missing_entries = 0, 0
    ledger = []
    for i, f in signals.items():
        mark = marks[i]
        if mark.session >= end_session:
            break
        if is_passive:
            month = (mark.day.year, mark.day.month)
            entered = month != last_month
            last_month = month
        else:
            if is_label:
                condition = f.bullish
            elif is_rebound:
                condition = f.shock_rebound
            else:
                condition = predicate(f)
            entered = condition and (not previous_condition or previous_index != i - 1)
            previous_condition = condition
            previous_index = i
        if not entered or mark.day < start or i < available_at:
            continue
        if i + 1 == len(marks) or marks[i + 1].session != mark.session + 1:
            missing_entries += 1
            continue

        entry = marks[i + 1]
        closing_reason = None
        for j in range(i + 2, len(marks)):
            observed = marks[j]
            if observed.session > end_session:
                break
            if closing_reason:
                ledger.append(Trade(
                    ticker, mark.day, entry.day, observed.day,
                    observed.close / entry.close, f.risk, closing_reason,
                    observed.session > marks[j - 1].session + 1,
                ))
                available_at = j
                break
            elapsed = observed.session - entry.session
            move = observed.close / entry.close - 1
            if use_brackets and move <= -f.risk:
                closing_reason = "stop"
            elif use_brackets and move >= 3 * f.risk:
                closing_reason = "target"
            elif is_label and j in signals and not signals[j].bullish:
                closing_reason = "label"
            elif elapsed >= hold - 1:
                closing_reason = "time"
        if available_at <= i:
            open_count += 1
            break
    return ledger, open_count, missing_entries


def measure(trades, cost):
    if not trades:
        return {"trades": 0, "status": "cannot run: no completed trades"}
    net = [t.net(cost) for t in trades]
    scaled = [r / t.risk for r, t in zip(net, trades)]
    wins = [r for r in net if r > 0]
    losses = [-r for r in net if r < 0]
    months = defaultdict(list)
    for t, value in zip(trades, net):
        months[t.entry.isoformat()[:7]].append(value)
    monthly_net = {month: statistics.fmean(returns) for month, returns in sorted(months.items())}
    return {
        "trades": len(trades),
        "symbols": len({t.symbol for t in trades}),
        "win_rate": len(wins) / len(net),
        "win_loss_ratio": statistics.fmean(wins) / statistics.fmean(losses) if wins and losses else None,
        "mean_net": statistics.fmean(net),
        "median_net": statistics.median(net),
        "mean_net_without_best": (math.fsum(net) - max(net)) / (len(net) - 1)
        if len(net) > 1 else None,
        "mean_r": statistics.fmean(scaled),
        "equal_month_mean_net": statistics.fmean(monthly_net.values()),
        "entry_month_mean_net": monthly_net,
        "best_net": max(net),
        "worst_net": min(net),
        "exit_reasons": dict(Counter(t.reason for t in trades)),
        "delayed_exits": sum(t.delayed_exit for t in trades),
    }


def evaluate(name, histories, start, end_session, costs):
    trades, open_count, missing_entries = [], 0, 0
    for ticker, (marks, signals) in histories.items():
        ledger, pending, missed = simulate(name, ticker, marks, signals, start, end_session)
        trades.extend(ledger)
        open_count += pending
        missing_entries += missed
    return {
        "open_at_end": open_count,
        "missing_next_mark": missing_entries,
        "cost_sensitivity": {str(cost): measure(trades, cost) for cost in costs},
    }


def enough(stats):
    return (stats["trades"] >= MIN_TRADES and stats["symbols"] >= MIN_SYMBOLS
            and len(stats["entry_month_mean_net"]) >= MIN_MONTHS)


def run(folder, train_end, validation_end, end):
    marks, calendar = load(folder, end)
    if train_end < calendar[0]:
        raise ValueError("Training cut-off is earlier than the first cached session")
    histories = {ticker: (rows, dict(features(rows))) for ticker, rows in marks.items()}
    train_start = calendar[0]
    splits = {
        "train": (train_start, train_end),
        "validation": (train_end + DAY, validation_end),
        "holdout": (validation_end + DAY, end),
    }
    last_sessions = {
        split: max(i for i, day in enumerate(calendar) if day <= stop)
        for split, (_, stop) in splits.items()
    }
    controls = ("bullish_turn", "monthly_long")
    exploratory = ("five_session_shock_rebound",)
    trained = {
        name: evaluate(name, histories, train_start, last_sessions["train"], (BASE_COST,))
        for name in (*CANDIDATES, *controls, *exploratory)
    }
    train_stats = {name: result["cost_sensitivity"][str(BASE_COST)]
                   for name, result in trained.items()}
    ranked = [name for name in CANDIDATES if enough(train_stats[name])]
    ranked.sort(key=lambda name: train_stats[name]["mean_net"], reverse=True)
    selected = ranked[0] if ranked else None
    evaluated = (*controls, *exploratory)
    if selected:
        evaluated += (selected,)
    checks = {
        split: {
            name: evaluate(name, histories, start, last_sessions[split], COSTS)
            for name in evaluated
        }
        for split, (start, _) in splits.items() if split != "train"
    }
    digest = hashlib.sha256()
    for ticker, rows in marks.items():
        digest.update(json.dumps([ticker, [(m.day.isoformat(), m.close) for m in rows]]).encode())
    return {
        "source": "Ondo cached primaryMarketPrice in USD",
        "source_sha256": digest.hexdigest(),
        "symbols": len(marks),
        "symbols_with_signal_history": sum(bool(signals) for _, signals in histories.values()),
        "splits_inclusive": {name: [a.isoformat(), b.isoformat()] for name, (a, b) in splits.items()},
        "base_round_trip_cost": BASE_COST,
        "selected": selected,
        "selection": "Training only: highest average net return among rules meeting the sample floor.",
        "exploratory": exploratory,
        "training": trained,
        **checks,
        "limits": [
            "Cached current shelf; no point-in-time delisting coverage or expired listings.",
            "Marks are fill proxies. Historical spreads, order size, gas, FX and taxes are unverified.",
            "Long-only; one trade per ticker at once. Results are per trade, not portfolio returns.",
            "Only completed trades enter the average. Open trades at each split end are counted separately.",
            "Stop and target are next-mark exits after a close crosses a level; a stop can lose more than 1R.",
            "R uses ex-ante token-specific risk; payoff ratio instead compares average net wins and losses in percentage terms.",
            "Shared assets and market dates make trade outcomes dependent; holdout is retrospective.",
            "The five-session shock rebound was added after reviewing the splits and needs fresh data.",
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=Path(diskcache.dir()))
    parser.add_argument("--train-end", type=date.fromisoformat, default=date(2026, 6, 30))
    parser.add_argument("--validation-end", type=date.fromisoformat, default=date(2026, 9, 30))
    parser.add_argument("--end", type=date.fromisoformat, default=date(2026, 12, 24))
    args = parser.parse_args()
    if not args.train_end < args.validation_end < args.end:
        parser.error("dates must be in training, validation, holdout order")
    try:
        report = run(args.cache, args.train_end, args.validation_end, args.end)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
