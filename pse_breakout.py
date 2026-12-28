"""Trading signals for the five-year Philippine stock chart."""

from __future__ import annotations

import math
import time
from statistics import median

BREAKOUT_BARS = 200
EXIT_BARS = 100
VOLATILITY_BARS = 63
SHOCK_MULTIPLIER = 4
SHOCK_FLOOR = 0.015
BREAKOUT_MARGIN = 0.55
ENTRY_CONFIRM = 4
STOP_PCT = 0.10
TARGET_PCT = 0.45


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


def trade_signal(closes, moves, end, holding, entry_open=None):
    """Read the completed session at index end.

    A buy needs four consecutive closes above the volatility-adjusted
    200-session hurdle, with no single-day shock. A held position exits on a
    close through the 10 percent stop, a close through the 45 percent target,
    or a close under the 100-session low. The caller fills the next open.
    """
    price = closes[end]
    if holding:
        if entry_open is not None and entry_open > 0:
            if price <= entry_open * (1.0 - STOP_PCT):
                return "sell"
            if price >= entry_open * (1.0 + TARGET_PCT):
                return "sell"
        if price < min(closes[end - EXIT_BARS:end]):
            return "sell"
        return "wait"
    if all(_entry_ok(closes, moves, end - back)
           for back in range(ENTRY_CONFIRM)):
        return "buy"
    return "wait"


def chart_signal(points, completed_stamp, coverage):
    """Use only completed closes. Position ownership is unknown to the chart."""
    if not coverage or coverage["short"]:
        return {"status": "unavailable", "reason": "Five years of price history are missing"}
    if completed_stamp is None:
        return {"status": "unavailable", "reason": "No completed session price"}
    closes = [p["c"] for p in points if p["t"] <= completed_stamp]
    closes = closes[-(BREAKOUT_BARS + ENTRY_CONFIRM + 3):]
    if len(closes) < BREAKOUT_BARS + ENTRY_CONFIRM + 3 or any(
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
        "tighten": "sell" if price < min(closes[end - EXIT_BARS:end]) else "wait",
    }
