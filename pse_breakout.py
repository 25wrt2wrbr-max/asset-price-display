"""Trading signals for the five-year Philippine stock chart."""

from __future__ import annotations

import math
import time
from statistics import median

BREAKOUT_BARS = 200
EXIT_BARS = 100
TIGHT_EXIT_BARS = 50
VOLATILITY_BARS = 63
SHOCK_MULTIPLIER = 4
SHOCK_FLOOR = 0.015
BREAKOUT_MARGIN = 0.55
TRAIL_GAIN = 0.20


def _entry_ok(closes, moves, end):
    """True when this completed close clears the 200-session hurdle."""
    if end < BREAKOUT_BARS or end < VOLATILITY_BARS:
        return False
    typical = median(moves[end - VOLATILITY_BARS:end])
    hurdle = max(closes[end - BREAKOUT_BARS:end]) * math.exp(BREAKOUT_MARGIN * typical)
    if closes[end] <= hurdle:
        return False
    maximum = max(SHOCK_FLOOR, SHOCK_MULTIPLIER * typical)
    return moves[end] <= maximum


def trade_signal(closes, moves, end, holding, entry_open=None, peak=None):
    """Read the completed session at index end."""
    price = closes[end]
    if holding:
        if price < min(closes[end - EXIT_BARS:end]):
            return "sell"
        if (entry_open and peak and peak >= entry_open * (1.0 + TRAIL_GAIN)
                and price < min(closes[end - TIGHT_EXIT_BARS:end])):
            return "sell"
        return "wait"
    if (_entry_ok(closes, moves, end) and _entry_ok(closes, moves, end - 1)
            and _entry_ok(closes, moves, end - 2)):
        return "buy"
    return "wait"


def chart_signal(points, completed_stamp, coverage):
    """Use only completed closes. Position ownership is unknown to the chart."""
    if not coverage or coverage["short"]:
        return {"status": "unavailable", "reason": "Five years of price history are missing"}
    if completed_stamp is None:
        return {"status": "unavailable", "reason": "No completed session price"}
    closes = [p["c"] for p in points if p["t"] <= completed_stamp]
    closes = closes[-(BREAKOUT_BARS + 3):]
    if len(closes) < BREAKOUT_BARS + 3 or any(
            not isinstance(c, (int, float)) or not math.isfinite(c) or c <= 0 for c in closes):
        return {"status": "unavailable", "reason": "Too few usable completed closes"}
    moves = [0.0] + [abs(math.log(c / p)) for p, c in zip(closes, closes[1:])]
    end = len(closes) - 1
    price = closes[end]
    return {
        "status": "available",
        "asOf": time.strftime("%Y-%m-%d", time.gmtime(completed_stamp)),
        "entry": trade_signal(closes, moves, end, False),
        "exit": trade_signal(closes, moves, end, True),
        "tighten": "sell" if price < min(closes[end - TIGHT_EXIT_BARS:end]) else "wait",
    }
