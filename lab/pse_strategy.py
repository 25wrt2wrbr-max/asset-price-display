"""Per-series PSE trade mechanics for the experimental 1R/3R strategy."""

from __future__ import annotations

import math


def realized_vol(closes, end, lookback=20):
    """Sample standard deviation of trailing log returns, annualization-free."""
    start = max(1, end - lookback + 1)
    returns = [math.log(closes[i] / closes[i - 1])
               for i in range(start, end + 1)]
    if len(returns) < 10:
        return None
    mean = sum(returns) / len(returns)
    variance = sum((x - mean) ** 2 for x in returns) / (len(returns) - 1)
    return math.sqrt(variance) if variance > 1e-12 else None


def path_efficiency(closes):
    """Absolute net log move divided by total absolute log travel, in [0, 1]."""
    if len(closes) < 2 or any(x <= 0 for x in closes):
        return 0.0
    moves = [math.log(closes[i] / closes[i - 1])
             for i in range(1, len(closes))]
    path = sum(abs(x) for x in moves)
    return abs(sum(moves)) / path if path else 0.0


def percentile(values, q):
    """Nearest-rank empirical percentile, with no interpolation."""
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, math.ceil(q * len(ordered)) - 1))
    return ordered[index]


def simulate_trade(opens, closes, entry_index, max_hold, sigma, cost=0.012,
                   stop_r=1.0, target_r=3.0):
    """Long trade: enter at next-session open; close-confirm barriers fill next open.

    Daily high/low are absent in the saved PSE history, so a barrier is confirmed
    only when a daily close crosses it. Exit fills at the next available open.
    A time exit uses the close on the last allowed bar. A gap through a barrier
    fills at the actual open, preserving losses beyond the nominal stop.
    Net R denominator includes initial price risk plus round-trip cost.
    """
    if entry_index < 0 or entry_index >= len(opens):
        return None
    if (sigma is None or sigma <= 0 or max_hold < 1
            or not math.isfinite(stop_r) or stop_r <= 0
            or not math.isfinite(target_r) or target_r <= 0):
        return None
    entry = opens[entry_index]
    if not math.isfinite(entry) or entry <= 0:
        return None
    risk_log = sigma * math.sqrt(20.0) * stop_r
    price_risk = 1.0 - math.exp(-risk_log)
    risk_fraction = price_risk + cost
    stop = entry * math.exp(-risk_log)
    target = entry * (1.0 + target_r * risk_fraction + cost)
    last = min(len(closes) - 1, entry_index + max_hold)
    if last <= entry_index:
        return None

    exit_index = last
    exit_price = closes[last]
    reason = "time"
    for i in range(entry_index, last + 1):
        opening, c = opens[i], closes[i]
        if opening <= stop:
            exit_index, exit_price, reason = i, opening, "stop-gap"
            break
        if opening >= target:
            exit_index, exit_price, reason = i, opening, "target-gap"
            break
        if c <= stop:
            if i + 1 < len(opens):
                exit_index, exit_price, reason = i + 1, opens[i + 1], "stop"
            else:
                exit_index, exit_price, reason = i, c, "stop-close"
            break
        if c >= target:
            if i + 1 < len(opens):
                exit_index, exit_price, reason = i + 1, opens[i + 1], "target"
            else:
                exit_index, exit_price, reason = i, c, "target-close"
            break
    gross = exit_price / entry - 1.0
    net = gross - cost
    net_r = net / risk_fraction
    return {"entry_index": entry_index, "exit_index": exit_index,
            "entry": entry, "exit": exit_price, "reason": reason,
            "gross_return": gross, "net_return": net,
            "risk_fraction": risk_fraction, "net_r": net_r}


def simulate_trailing_trade(opens, closes, entry_index, max_hold, sigma,
                            cost=0.012, activate_r=1.0, trail_r=1.0):
    """Long trade with a volatility stop, break-even activation and close trail.

    Move the stop to entry after a +1R net close. After a +2R net close, trail
    one initial price-risk unit below the highest close. Close-confirmed exits
    fill at next open; opening gaps fill at the opening print. No profit cap.
    """
    if entry_index < 0 or entry_index >= len(opens) or sigma is None or sigma <= 0:
        return None
    entry = opens[entry_index]
    if not math.isfinite(entry) or entry <= 0 or max_hold < 1:
        return None
    risk_log = sigma * math.sqrt(20.0)
    price_risk = 1.0 - math.exp(-risk_log)
    risk_fraction = price_risk + cost
    stop = entry * math.exp(-risk_log)
    peak = entry
    last = min(len(closes) - 1, entry_index + max_hold)
    if last <= entry_index:
        return None
    exit_index, exit_price, reason = last, closes[last], "time"
    for i in range(entry_index, last + 1):
        opening, close = opens[i], closes[i]
        if opening <= stop:
            exit_index, exit_price, reason = i, opening, "stop-gap"
            break
        if close <= stop:
            if i + 1 < len(opens):
                exit_index, exit_price, reason = i + 1, opens[i + 1], "trail-stop"
            else:
                exit_index, exit_price, reason = i, close, "trail-stop-close"
            break
        peak = max(peak, close)
        net_close = close / entry - 1.0 - cost
        if net_close >= activate_r * risk_fraction:
            stop = max(stop, entry)
        if net_close >= (activate_r + trail_r) * risk_fraction:
            stop = max(stop, peak - entry * price_risk)
    net_return = exit_price / entry - 1.0 - cost
    return {"entry_index": entry_index, "exit_index": exit_index,
            "entry": entry, "exit": exit_price, "reason": reason,
            "gross_return": exit_price / entry - 1.0,
            "net_return": net_return, "risk_fraction": risk_fraction,
            "net_r": net_return / risk_fraction, "trailing_stop": stop}


def breakout_transition(closes, index, lookback, previous_index=None):
    """True when the close makes a fresh breakout of its own prior close range."""
    if lookback < 1 or index < lookback or index >= len(closes):
        return False
    current_break = closes[index] > max(closes[index - lookback:index])
    if not current_break:
        return False
    if previous_index is None or previous_index < lookback:
        return True
    if previous_index >= index or previous_index >= len(closes):
        return False
    previous_break = closes[previous_index] > max(
        closes[previous_index - lookback:previous_index])
    return not previous_break


def pullback_reclaim_entry(closes, index, trend_lookback=20,
                           pullback_lookback=5, reclaim_lookback=2):
    """Return whether this close reclaims a recent range in its own uptrend.

    The trend window ends before the pullback window. The signal close must
    finish above the prior reclaim window, after a close-to-close retreat
    during the pullback window. Only closes through ``index`` are read.
    """
    if (index < 0 or index >= len(closes) or trend_lookback < 2
            or pullback_lookback < 2 or pullback_lookback > trend_lookback
            or reclaim_lookback < 1 or reclaim_lookback > pullback_lookback
            or index < trend_lookback):
        return False
    start = index - trend_lookback
    history = closes[start:index + 1]
    if any(not math.isfinite(close) or close <= 0 for close in history):
        return False

    trend_end = index - pullback_lookback
    trend = closes[start:trend_end]
    pullback = closes[trend_end:index]
    reclaim = closes[index - reclaim_lookback:index]
    if len(trend) < 2 or len(pullback) < 2:
        return False
    if trend[-1] <= trend[0]:
        return False
    if not any(pullback[i] < max(pullback[:i])
               for i in range(1, len(pullback))):
        return False
    return closes[index] > max(reclaim)


def new_bullish_transition(label, previous_label):
    """Require a prior known non-bull state before calling a fresh transition."""
    return (label == "bullish" and previous_label != "bullish"
            and previous_label != "unknown")


def entry_gap_ok(signal_close, entry_open, daily_sigma, max_sigma=None):
    """Reject a long fill after an overnight gap too large for this series."""
    if max_sigma is None:
        return True
    if (signal_close <= 0 or entry_open <= 0 or daily_sigma is None
            or daily_sigma <= 0 or max_sigma < 0):
        return False
    return abs(math.log(entry_open / signal_close)) <= max_sigma * daily_sigma


def entry_allowed(label, efficiency, past_efficiencies, mode="bull",
                  threshold_q=0.60, min_history=12):
    """Entry rule. Efficiency gate uses only this series' past observations."""
    if mode not in ("bull", "own_efficiency"):
        raise ValueError("unknown entry mode")
    if label != "bullish":
        return False
    if mode == "bull":
        return True
    if len(past_efficiencies) < min_history:
        return False
    threshold = percentile(past_efficiencies, threshold_q)
    return threshold is not None and efficiency >= threshold
