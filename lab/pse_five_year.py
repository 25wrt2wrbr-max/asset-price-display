"""Replay a long-only breakout rule for the PSE five-year view.

This is exploratory: the periods were inspected during rule selection.
Reported marks are kept separate from trades with executable exit assumptions.
"""

from __future__ import annotations

import _paths  # noqa: F401

import calendar
from collections import defaultdict
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
from statistics import mean, median

from pse_breakout import ENTRY_CONFIRM, trade_signal


HISTORY = Path(__file__).resolve().parent.parent / "research" / "pse-history-extended-3000.json"
FIVE_YEAR_BARS = 1260
PERIOD_STARTS = (date.min, date(2020, 1, 1), date(2023, 1, 1))
PERIOD_NAMES = ("through 2019", "2020–2022", "2023 onward")
COST = 0.012


def five_year_cutoff(day):
    year = day.year - 5
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def replay(rows):
    """Start flat each period. Keep end-of-period marks; never drop a trade."""
    bars = sorted((int(stamp), float(opening), float(close))
                  for stamp, opening, close, *_ in rows
                  if all(math.isfinite(v) and v > 0 for v in (opening, close)))
    if len(bars) <= FIVE_YEAR_BARS + ENTRY_CONFIRM + 1:
        return []
    stamps, opens, closes = zip(*bars)
    days = [datetime.fromtimestamp(t, timezone.utc).date() for t in stamps]
    moves = [0.0] + [abs(math.log(c / p)) for p, c in zip(closes, closes[1:])]
    outcomes = []
    period = None
    entry = None
    start = FIVE_YEAR_BARS
    for i in range(start, len(bars) - 1):
        day = days[i]
        if days[0] > five_year_cutoff(day):
            continue
        next_period = next(s for s in reversed(PERIOD_STARTS) if s <= day)
        if next_period != period:
            if entry is not None:
                outcomes.append((period, closes[i - 1] / opens[entry] - 1, False))
            period, entry = next_period, None
        signal = trade_signal(
            closes, moves, i, entry is not None,
            None if entry is None else opens[entry])
        if signal == "buy":
            entry = i + 1
        elif signal == "sell":
            outcomes.append((period, opens[i + 1] / opens[entry] - 1, True))
            entry = None
    if entry is not None:
        outcomes.append((period, closes[-1] / opens[entry] - 1, False))
    return outcomes


def stats(gross, marks=None):
    if not gross:
        return {"trades": 0}
    marks = marks or [False] * len(gross)
    net = [value - (COST if closed else COST / 2)
           for value, closed in zip(gross, marks)]
    gains = [value for value in net if value > 0]
    losses = [-value for value in net if value < 0]
    without_best = sorted(net)[:-max(1, math.ceil(len(net) * 0.01))]
    return {
        "trades": len(net),
        "net_mean_pct": round(100 * mean(net), 4),
        "net_median_pct": round(100 * median(net), 4),
        "win_rate": round(len(gains) / len(net), 4),
        "payoff": round(mean(gains) / mean(losses), 4) if gains and losses else None,
        "profit_factor": round(sum(gains) / sum(losses), 4) if losses else None,
        "net_mean_pct_at_1_7pct_cost": round(100 * (mean(gross) - 0.017), 4),
        "net_mean_pct_without_best_1pct": (
            round(100 * mean(without_best), 4) if without_best else None
        ),
    }


def main():
    data = json.loads(HISTORY.read_text())
    by_period = defaultdict(list)
    for symbol, rows in data["bars"].items():
        for period, gross, closed in replay(rows):
            by_period[period].append((symbol, gross, closed))
    report = {
        "symbols_loaded": len(data["bars"]),
        "snapshot_at": data.get("collected_at"),
        "round_trip_cost": COST,
        "all_closed": stats([gross for trades in by_period.values()
                             for _, gross, closed in trades if closed]),
        "periods": {},
    }
    for period, name in zip(PERIOD_STARTS, PERIOD_NAMES):
        trades = by_period[period]
        report["periods"][name] = {
            "symbols": len({symbol for symbol, _, _ in trades}),
            "closed": stats([gross for _, gross, closed in trades if closed]),
            "including_open_marks": stats(
                [gross for _, gross, _ in trades],
                [closed for _, _, closed in trades]),
        }
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
